"""Every capability that can change the world declares which action classes it touches. No declaration, no run.
`register("flow.step.send_message", ["send_external_message"])` names a capability and its classes (at least one).
`register_readonly("mcp.my_mandate")` says that a capability reads and changes nothing. `classes_of(name)` returns
the classes, and raises `UndeclaredCapability` for a name nobody registered. A test walks the step and tool tables and
fails on any entry that is not here (`tests/test_reserved.py`).
"""
from __future__ import annotations
from collections.abc import Sequence
from .errors import UndeclaredCapability
from .registry import REGISTRY
_declared: dict[str, tuple[str, ...]] = {}
_readonly: set[str] = set()
_unreserved: set[str] = set()
def register(name: str, classes: Sequence[str]) -> None:
    classes = tuple(dict.fromkeys(classes))
    if not classes:
        raise ValueError(f"{name}: declare at least one action class, or use register_readonly()")
    unknown = [c for c in classes if c not in REGISTRY]
    if unknown:
        raise ValueError(f"{name}: unknown action class {unknown[0]}")
    if name in _readonly or name in _unreserved or (name in _declared and _declared[name] != classes):
        raise ValueError(f"{name}: already declared differently")
    _declared[name] = classes
def register_readonly(name: str) -> None:
    if name in _declared:
        raise ValueError(f"{name}: already declared with action classes")
    _readonly.add(name)
def register_unreserved(name: str) -> None:
    """The capability changes something but touches no reserved class (for example, creating a task for a person).
    It is a deliberate statement, listed in `all_declared()`, so a review can see every one of them."""
    if name in _declared:
        raise ValueError(f"{name}: already declared with action classes")
    _unreserved.add(name)
def is_declared(name: str) -> bool:
    return name in _declared or name in _readonly or name in _unreserved
def is_readonly(name: str) -> bool:
    return name in _readonly
def classes_of(name: str) -> tuple[str, ...]:
    if name in _readonly or name in _unreserved:
        return ()
    try:
        return _declared[name]
    except KeyError:
        raise UndeclaredCapability(f"capability {name!r} did not declare its action classes") from None
def all_declared() -> dict[str, tuple[str, ...]]:
    return {**{n: () for n in _readonly | _unreserved}, **_declared}
def unreserved() -> frozenset[str]:
    return frozenset(_unreserved)
