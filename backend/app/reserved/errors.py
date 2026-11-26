"""Errors of the reserved-actions package. They derive from the service errors so the API maps them to HTTP codes."""
from __future__ import annotations
from ..services.errors import Conflict, Forbidden, Invalid
class UndeclaredCapability(RuntimeError):
    """Code tried to run a capability that never declared which action classes it touches. This is a programming
    error and it is never recoverable at run time: there is no default-allow."""
class UnknownClass(Invalid):
    def __init__(self, class_id: str):
        super().__init__(f"Unknown action class: {class_id}")
class FloorEntry(Conflict):
    """A floor class cannot be removed, relaxed or switched off by anyone."""
    def __init__(self, class_id: str):
        super().__init__(f"{class_id} is always reserved for people and cannot be changed")
class NotYours(Forbidden):
    pass
