"""Full agent harnesses for advocate agents: one forked DeepSeek Harness runtime (profile `extensyv`) per participant.

Each runtime is a child process speaking the SDK's JSON-RPC over stdio. It has its own DSH_HOME (persisted sessions,
so the agent remembers earlier rounds), a persona naming its principal, Extensyv's MCP tools (scoped by a token to that
principal), SearXNG web search, web fetch, subagents and planning. The shell is disabled and the permission mode is
read-only (see deepseek-harness/packages/bundle/extensyv-agent).
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import Settings

log = logging.getLogger("extensyv.harness")
BACKEND_DIR = Path(__file__).resolve().parents[2]
TRACE_TEXT_LIMIT = 600


class HarnessUnavailable(RuntimeError):
    """The harness runtime cannot be started (not built, no Node, bad configuration)."""


@dataclass
class AskResult:
    text: str
    finish_reason: str | None
    steps: list[dict] = field(default_factory=list)


def _short(value: Any, limit: int = TRACE_TEXT_LIMIT) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= limit else text[:limit] + "…"


# ----------------------------------------------------------------------------------------------- event -> step
# Coordination tools the harness uses to manage its own subagents; shown, but marked as housekeeping.
HOUSEKEEPING = {"job_list", "list_agents", "wait_agent", "send_message", "list_jobs", "job_output"}


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


class TraceBuilder:
    """Reduces runtime notifications (DeepSeek Harness session events) to trace steps the Room can show.

    Observed event data (dsh 0.2.3): `tool/call {callId, name, arguments}`, `tool/result {message: {toolCallId,
    content, isError}}`, `subagent/descriptor {label}`, `assistant/message {message: {content: [...]}}`,
    `llm/retry {retry, maxRetries, failure}`, `turn/end {reason: {kind, error}}`. Events of subagents arrive with
    the child's sessionId; `root` tells them apart.
    """

    def __init__(self, root: str):
        self.root = root
        self.calls: dict[str, str] = {}
        self.subagents: dict[str, str] = {}

    def step(self, method: str, payload: dict) -> dict | None:
        if method != "session.event":
            return None
        event = payload.get("event") or {}
        etype, data = event.get("type", ""), event.get("data") or {}
        session = payload.get("sessionId", "")
        actor = "agent" if session == self.root else f"subagent:{self.subagents.get(session, session[:8])}"
        if etype == "tool/call":
            name = data.get("name") or "tool"
            self.calls[data.get("callId", "")] = name
            return {"kind": "tool_call", "tool": name, "input": _short(data.get("arguments") or {}, 300),
                    "actor": actor, "housekeeping": name in HOUSEKEEPING, "id": data.get("callId")}
        if etype == "tool/result":
            message = data.get("message") or {}
            call = message.get("toolCallId", "")
            name = self.calls.get(call, "tool")
            return {"kind": "tool_result", "tool": name, "output": _short(_text(message.get("content")), 400),
                    "error": bool(message.get("isError")), "actor": actor, "housekeeping": name in HOUSEKEEPING,
                    "id": call}
        if etype == "subagent/descriptor":
            label = data.get("label") or "subagent"
            self.subagents[session] = label
            return {"kind": "subagent", "label": label, "actor": actor}
        if etype == "assistant/message":
            content = (data.get("message") or {}).get("content") or []
            reasoning = "".join(b.get("text") or b.get("thinking") or "" for b in content
                                if isinstance(b, dict) and b.get("type") in ("reasoning", "thinking")).strip()
            text = _text(content).strip()
            if text:
                return {"kind": "message", "text": _short(text), "actor": actor}
            if reasoning:
                return {"kind": "thinking", "text": _short(reasoning), "actor": actor}
            return None
        if etype == "llm/retry":
            failure = (data.get("failure") or {}).get("message", "")
            return {"kind": "retry", "attempt": data.get("retry"), "of": data.get("maxRetries"),
                    "reason": _short(failure, 160), "actor": actor}
        if etype == "turn/end" and (data.get("reason") or {}).get("kind") == "error":
            err = (data.get("reason") or {}).get("error") or {}
            return {"kind": "error", "code": err.get("code"), "message": _short(err.get("message", ""), 300),
                    "actor": actor}
        return None


def turn_error(steps: list[dict]) -> dict | None:
    """The root agent's turn-ending error, if its last turn failed."""
    return next((s for s in reversed(steps) if s["kind"] == "error" and s["actor"] == "agent"), None)


# ----------------------------------------------------------------------------------------------- runtime
class AgentRuntime:
    """One live harness process. Thread-safe for sequential asks; Extensyv asks one thing at a time per agent."""

    def __init__(self, harness: Any, home: Path, on_raw: Callable[[str, dict], None] | None = None):
        self.harness = harness
        self.home = home
        self.on_raw = on_raw
        self._lock = threading.Lock()
        self._sessions: set[str] = set()

    def ask(self, prompt: str, *, session_id: str, on_step: Callable[[dict], None] | None = None,
            timeout: float = 240.0) -> AskResult:
        """Run one prompt to completion on the named session (created, or resumed from DSH_HOME)."""
        steps: list[dict] = []
        trace = TraceBuilder(session_id)

        def observe(n: Any) -> None:  # noqa: ANN401 - SDK Notification
            if self.on_raw:
                self.on_raw(n.method, n.payload)
            step = trace.step(n.method, n.payload)
            if step is not None:
                steps.append(step)
                if on_step:
                    try:
                        on_step(step)
                    except Exception:  # noqa: BLE001 - observers never break the run
                        log.exception("step observer failed")

        outcome: dict[str, Any] = {}

        def run() -> None:
            try:
                with self._lock:
                    if session_id in self._sessions:
                        session = self.harness.start_session(session_id)
                    else:
                        try:
                            session = self.harness.resume_session(session_id)
                        except Exception:  # noqa: BLE001 - no persisted history yet: a fresh session
                            session = self.harness.start_session(session_id)
                        self._sessions.add(session_id)
                    outcome["result"] = session.run(prompt, on_notification=observe)
            except BaseException as e:  # noqa: BLE001 - reported to the caller below
                outcome["error"] = e

        worker = threading.Thread(target=run, name=f"harness-{session_id[:16]}", daemon=True)
        worker.start()
        worker.join(timeout)
        if worker.is_alive():
            self.close()  # the only way to stop a turn: end the process
            raise TimeoutError(f"agent did not finish within {int(timeout)}s")
        if "error" in outcome:
            raise outcome["error"]
        r = outcome["result"]
        return AskResult(text=r.final_response or "", finish_reason=r.finish_reason, steps=steps)

    def close(self) -> None:
        try:
            self.harness.close()
        except Exception:  # noqa: BLE001 - the process may already be gone
            log.debug("harness close failed", exc_info=True)


class HarnessEngine:
    """Starts advocate runtimes from the forked harness build."""

    def __init__(self, settings: Settings):
        self.settings = settings

    # ---- configuration
    def entry(self) -> Path:
        raw = self.settings.harness_entry or str(BACKEND_DIR.parent / "deepseek-harness" / "apps" / "cli" / "lib" /
                                                 "bin.js")
        path = Path(raw)
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    def node(self) -> str | None:
        return shutil.which(self.settings.harness_node) or (self.settings.harness_node
                                                            if Path(self.settings.harness_node).exists() else None)

    def problem(self) -> str | None:
        """Why runtimes cannot start, or None when they can."""
        if self.node() is None:
            return f"Node.js not found ({self.settings.harness_node})"
        if not self.entry().exists():
            return f"harness build not found at {self.entry()} (run `pnpm run build` in deepseek-harness)"
        if self.settings.llm_provider not in ("openai", "ollama"):
            return "the harness needs a real model provider (LLM_PROVIDER=openai or ollama)"
        return None

    def available(self) -> bool:
        return self.problem() is None

    def _provider_patch(self, base_url: str, model: str) -> str:
        """Profile patch registering the model endpoint as an OpenAI-compatible pi-ai provider named `extensyv`."""
        return (
            "- id: llm-pi-ai\n"
            "  config:\n"
            "    providers:\n"
            "      extensyv:\n"
            "        apiKeyEnv: EXTENSYV_LLM_API_KEY\n"
            "        api: openai-completions\n"
            f"        baseURL: {json.dumps(base_url)}\n"
            "        retryPolicy:\n"
            "          mode: normal\n"
            f"          maxRetries: {int(self.settings.harness_llm_retries)}\n"
            "          retryableCodes: [EMPTY_RESPONSE, RATE_LIMIT, SERVER, TIMEOUT, TRANSPORT]\n"
            "          backoff:\n"
            "            initialDelayMs: 2000\n"
            "            maxDelayMs: 45000\n"
            "            jitterRatio: 0.2\n"
            "        models:\n"
            f"          - id: {json.dumps(model)}\n"
            "            contextWindow: 128000\n"
            f"            maxTokens: {int(self.settings.harness_max_tokens)}\n"
        )

    def open(self, *, home: Path, persona: str, mcp_url: str | None, mcp_token: str | None,
             base_url: str | None = None, model: str | None = None, api_key: str | None = None,
             on_raw: Callable[[str, dict], None] | None = None) -> AgentRuntime:
        problem = self.problem()
        if problem:
            raise HarnessUnavailable(problem)
        from deepseek_harness import DeepSeekHarness

        st = self.settings
        if st.llm_provider == "ollama":
            base_url = base_url or st.ollama_host.rstrip("/") + "/v1"
            model = model or st.ollama_model
        base_url = base_url or st.llm_base_url
        model = model or (st.llm_model_proposal or st.llm_model)
        home.mkdir(parents=True, exist_ok=True)
        patch = home / "extensyv-provider.patch.yml"
        patch.write_text(self._provider_patch(base_url, model), encoding="utf-8")
        env = {
            "DSH_HOME": str(home),
            "DSH_PERMISSION_MODE": "read-only",
            "DSH_TELEMETRY_MODE": "DISABLED",
            "EXTENSYV_AGENT_PERSONA": persona,
            "EXTENSYV_LLM_API_KEY": api_key if api_key is not None else (st.llm_api_key or "none"),
            "SEARXNG_URL": st.searxng_url,
            "NO_COLOR": "1",
        }
        if mcp_url and mcp_token:
            env.update(EXTENSYV_MCP_URL=mcp_url, EXTENSYV_MCP_TOKEN=mcp_token)
        workspace = home / "workspace"
        workspace.mkdir(exist_ok=True)
        args = (self.node(), str(self.entry()), "--profile", "extensyv", "--patch", str(patch))
        harness = DeepSeekHarness(
            _launch_args=args, provider="extensyv", model=model, cwd=str(workspace), dsh_home=str(home),
            env={**{k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "APPDATA",
                                                                 "LOCALAPPDATA", "USERPROFILE", "HOME")}, **env},
            max_tokens=st.harness_max_tokens, initialize_timeout_seconds=60, shutdown_timeout_seconds=3,
            approval_requests=False)
        try:
            harness.start()
        except Exception as e:
            try:
                harness.close()
            finally:
                tail = getattr(harness.client, "_stderr_lines", [])
                detail = "\n".join(list(tail)[-15:])
            raise HarnessUnavailable(f"harness runtime failed to start: {e}\n{detail}") from e
        return AgentRuntime(harness, home, on_raw)
