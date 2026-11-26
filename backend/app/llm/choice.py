"""Which model argues for a person. An advocate station runs inside `agent(...)`, and the routing client (services/llm_config)
reads the choice when it picks where the call goes. A contextvar, so the station code and the stations' signatures do not change
and parallel agents each keep their own."""
from __future__ import annotations
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
agent_model: ContextVar[str | None] = ContextVar("agent_model", default=None)
@contextmanager
def agent(model_row_id: str | None) -> Iterator[None]:
    token = agent_model.set(model_row_id)
    try:
        yield
    finally:
        agent_model.reset(token)
class AgentLLM:
    """The deliberation's client, answering for one person's agent: calls go to the model that person chose."""
    def __init__(self, llm, model_row_id: str | None):  # noqa: ANN001
        self.llm, self.model_row_id = llm, model_row_id
        self.provider = getattr(llm, "provider", "mock")
    async def structured(self, **kw):  # noqa: ANN003, ANN201
        with agent(self.model_row_id):
            return await self.llm.structured(**kw)