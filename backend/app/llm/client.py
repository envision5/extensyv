"""LLM adapters. Stations call `structured(...)` and get a validated pydantic object back.

Providers:
  mock    deterministic, offline: runs the station's own heuristic (no network, no key)
  openai  any OpenAI-compatible /chat/completions endpoint (OpenAI, Azure, vLLM, LM Studio, gateways, ...)
  ollama  a local Ollama server (/api/chat with a JSON schema)
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ..config import Settings, get_settings

log = logging.getLogger("extensyv.llm")
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """The model could not produce a valid structured answer."""


def extract_json(text: str) -> dict:
    """Pull a JSON object out of a model reply (handles code fences and chatter around the object)."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError("no JSON object found in model reply")


def _add_usage(usage: dict, prompt_key: str, completion_key: str) -> None:
    """Report token counts to the metering wrapper (llm/metering.py), when one is active."""
    from .metering import usage_acc
    acc = usage_acc.get()
    if acc is not None:
        acc["prompt_tokens"] += int(usage.get(prompt_key) or 0)
        acc["completion_tokens"] += int(usage.get(completion_key) or 0)


class LLMClient(ABC):
    provider: str = "unknown"

    @abstractmethod
    async def structured(self, *, station: str, system: str, user: str, schema: type[T],
                         offline: Callable[[], T]) -> T: ...

    def describe(self) -> dict:
        return {"provider": self.provider}


class MockClient(LLMClient):
    """Runs the station's heuristic. Makes the whole loop demoable and testable without a model."""

    provider = "mock"

    async def structured(self, *, station, system, user, schema, offline):  # noqa: ANN001
        await asyncio.sleep(0)
        return offline()


class _ChatClient(LLMClient):
    """Shared prompt, validation and retry loop for chat-style providers."""

    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        self.settings = settings
        self._http = http
        self._gate = asyncio.Semaphore(max(1, settings.llm_max_concurrency))

    @abstractmethod
    async def _chat(self, http: httpx.AsyncClient, model: str, messages: list[dict], schema: type[BaseModel]) -> str: ...

    async def structured(self, *, station, system, user, schema, offline):  # noqa: ANN001
        model = self.settings.model_for(station)
        schema_json = json.dumps(schema.model_json_schema())
        messages = [
            {"role": "system", "content": f"{system}\n\nReply with ONE JSON object and nothing else. It must "
                                          f"validate against this JSON Schema:\n{schema_json}\n\n"
                                          "Write every human-readable value in the language the meeting is "
                                          "conducted in. Keep each string under 900 characters so the object "
                                          "closes inside the token budget."},
            {"role": "user", "content": user},
        ]
        last_error = "unknown error"
        client = self._http or httpx.AsyncClient(timeout=self.settings.llm_timeout)
        invalid = transport = 0
        try:
            while True:
                raw = ""
                try:
                    async with self._gate:  # cap simultaneous provider requests; waiting here is not a failure
                        raw = await self._chat(client, model, messages, schema)
                    return schema.model_validate(extract_json(raw))
                except (ValidationError, ValueError) as e:
                    invalid += 1
                    last_error = f"invalid structured output: {e}"
                    if invalid >= max(1, self.settings.llm_max_attempts):
                        break
                    # A reply that stops mid-object was cut off by the token budget: telling the model to
                    # "correct" it just makes it try again at the same length. Ask for a shorter answer.
                    cut_off = raw.strip() and not raw.strip().endswith("}")
                    if cut_off:
                        nudge = ("That reply was cut off before the JSON closed. Reply again with the same "
                                 "object, but keep every string much shorter so it fits.")
                    else:
                        nudge = f"That was not valid ({str(e)[:400]}). Reply again with only the corrected JSON object."
                    messages = messages + [
                        {"role": "assistant", "content": raw},
                        {"role": "user", "content": nudge},
                    ]
                except httpx.HTTPError as e:  # 429, 5xx, timeouts, connection errors
                    transport += 1
                    last_error = f"{type(e).__name__}: {e}"
                    if transport > self.settings.llm_http_retries:
                        break
                    await asyncio.sleep(self._backoff(e, transport))
            raise LLMError(f"{station} station failed after retries: {last_error}")
        finally:
            if self._http is None:
                await client.aclose()

    def _backoff(self, error: httpx.HTTPError, n: int) -> float:
        """Honour Retry-After when the provider sends one, else exponential, capped at 30 s."""
        resp = getattr(error, "response", None)
        hint = resp.headers.get("retry-after") if resp is not None else None
        try:
            if hint is not None:
                return min(float(hint), 60.0)
        except ValueError:
            pass
        return min(self.settings.llm_retry_base_seconds * 2 ** (n - 1), 30.0)


class OpenAICompatClient(_ChatClient):
    provider = "openai"

    def describe(self) -> dict:
        return {"provider": self.provider, "base_url": self.settings.llm_base_url, "model": self.settings.llm_model}

    async def _chat(self, http, model, messages, schema):  # noqa: ANN001
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        body = {"model": model, "messages": messages, "temperature": self.settings.llm_temperature,
                "max_tokens": self.settings.llm_max_tokens,
                "response_format": {"type": "json_object"}}
        r = await http.post(url, json=body, headers=headers)
        if r.status_code == 400 and "response_format" in r.text:  # endpoint without JSON mode: ask in prose only
            body.pop("response_format")
            r = await http.post(url, json=body, headers=headers)
        if r.status_code >= 500 or r.status_code == 429:
            r.raise_for_status()
        if r.status_code >= 400:
            raise LLMError(f"LLM endpoint returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        _add_usage(data.get("usage") or {}, "prompt_tokens", "completion_tokens")
        return data["choices"][0]["message"]["content"] or ""


class OllamaClient(_ChatClient):
    provider = "ollama"

    def describe(self) -> dict:
        return {"provider": self.provider, "base_url": self.settings.ollama_host, "model": self.settings.ollama_model}

    async def _chat(self, http, model, messages, schema):  # noqa: ANN001
        r = await http.post(
            self.settings.ollama_host.rstrip("/") + "/api/chat",
            json={"model": model, "messages": messages, "stream": False, "format": schema.model_json_schema(),
                  "options": {"temperature": self.settings.llm_temperature,
                              "num_predict": self.settings.llm_max_tokens}},
        )
        if r.status_code >= 400:
            raise LLMError(f"Ollama returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        _add_usage(data, "prompt_eval_count", "eval_count")
        return data["message"]["content"]


def build_client(settings: Settings | None = None, http: httpx.AsyncClient | None = None) -> LLMClient:
    settings = settings or get_settings()
    if settings.llm_provider == "openai":
        return OpenAICompatClient(settings, http)
    if settings.llm_provider == "ollama":
        return OllamaClient(settings, http)
    return MockClient()
