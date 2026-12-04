"""When the orchestrator runs another deliberation pass instead of posting a split card.

The rule is deliberately narrow: a room that has settled into a stable disagreement must NOT keep iterating, because
the next pass would repeat it. Only a room that is both split and still moving earns another pass.
"""
from __future__ import annotations

from types import SimpleNamespace

from app.agents.schemas import ConvergenceOutput
from app.config import Settings
from app.orchestrator.runner import Orchestrator


def conv(*, converged: bool, score: float = 0.80, top: dict[str, str]) -> ConvergenceOutput:
    return ConvergenceOutput(converged=converged, score=score, reason="", leading_option_id=None,
                             top_choices=top, blockers=[], factions=[])


def check(iteration: int, top: dict[str, str]) -> SimpleNamespace:
    return SimpleNamespace(kind="convergence", iteration=iteration, meta={"convergence": {"top_choices": top}})


class Fake(Orchestrator):
    """Just the two things `_should_redeliberate` reads: settings and the decision's transcript."""

    def __init__(self, settings: Settings, messages: list) -> None:
        self.rt = SimpleNamespace(settings=settings)
        self.messages = messages
        self.iteration = 1

    def _ctx(self, _decision_id: str):  # noqa: ANN202
        return SimpleNamespace(messages=self.messages, iteration=self.iteration)


def settings(**kw) -> Settings:
    return Settings(db_url="sqlite://", llm_provider="mock", bus="local", _env_file=None, **kw)


def test_default_iteration_ceiling_is_above_five():
    assert Settings(_env_file=None).max_iterations > 5


def test_another_pass_when_split_and_still_moving():
    f = Fake(settings(), [check(1, {"alice": "a", "bob": "a"}), check(1, {"alice": "a", "bob": "a"})])
    c = conv(converged=False, top={"alice": "a", "bob": "b"})
    assert f._should_redeliberate("d", c, 1) is True


def test_no_another_pass_when_nobody_moved():
    """The room has settled into a disagreement. Repeating the pass would produce the same split card later."""
    f = Fake(settings(), [check(1, {"alice": "a", "bob": "b"}), check(1, {"alice": "a", "bob": "b"})])
    c = conv(converged=False, top={"alice": "a", "bob": "b"})
    assert f._should_redeliberate("d", c, 1) is False


def test_no_another_pass_when_converged():
    f = Fake(settings(), [check(1, {"alice": "a"}), check(1, {"alice": "a"})])
    assert f._should_redeliberate("d", conv(converged=True, top={"alice": "a"}), 1) is False


def test_no_another_pass_at_the_ceiling():
    f = Fake(settings(max_iterations=3), [check(1, {"alice": "a", "bob": "a"}), check(1, {"alice": "a", "bob": "a"})])
    assert f._should_redeliberate("d", conv(converged=False, top={"alice": "a", "bob": "b"}), 3) is False


def test_no_another_pass_when_the_setting_is_off():
    f = Fake(settings(auto_redeliberate=False), [check(1, {"alice": "a"}), check(1, {"alice": "a"})])
    assert f._should_redeliberate("d", conv(converged=False, top={"alice": "b"}), 1) is False


def test_no_another_pass_without_an_earlier_check_in_this_pass():
    """The incident format checks once and then goes straight to the card; there is nothing to compare against."""
    f = Fake(settings(), [check(1, {"alice": "a"})])
    assert f._should_redeliberate("d", conv(converged=False, top={"alice": "b"}), 1) is False


def test_a_previous_iterations_check_is_not_used_for_comparison():
    """Only checks from the current iteration count: last pass's rankings say nothing about this one."""
    f = Fake(settings(), [check(0, {"alice": "a", "bob": "a"}), check(1, {"alice": "a", "bob": "a"})])
    c = conv(converged=False, top={"alice": "a", "bob": "b"})
    assert f._should_redeliberate("d", c, 2) is False


# ----------------------------------------------------------------------------------- the advocate's instructions
def test_every_advocate_station_carries_the_shared_discipline():
    """The mandate-as-lens and no-false-consensus rules live in one file, prepended to every station.

    When they lived in each station's own prompt the three drifted: evidence and objection quietly lost them, and
    the rounds turned into restatements of whatever the room already thought.
    """
    from app.agents.base import advocate_prompt

    for station in ("proposal", "evidence", "objection"):
        p = advocate_prompt(station)
        assert "The mandate is the lens, not a costume" in p, station
        assert "Agreement is not the goal" in p, station
        assert "Your job in this round" in p, station
        # the discipline comes first, the station's own job second
        assert p.index("The mandate is the lens") < p.index("Your job in this round"), station


def test_the_proposal_prompt_forbids_a_generic_position():
    """The single line that stops an agent writing something that would fit any principal in the room."""
    from app.agents.base import advocate_prompt

    p = advocate_prompt("proposal")
    assert "pasted into another agent's message unchanged" in p
    assert "would change your ranking" in p
