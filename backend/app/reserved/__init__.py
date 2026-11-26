"""Reserved actions: the list of things software never does without a person, and the gate that enforces it.
See `.kiro/specs/meeting-replacement` (workstream D) and `registry.py` for the three tiers.
"""
from . import capabilities, gate, registry
from .errors import UndeclaredCapability
from .gate import ALLOWED, DENIED, HELD, GateResult, check
__all__ = ["ALLOWED", "DENIED", "HELD", "GateResult", "UndeclaredCapability", "capabilities", "check", "gate", "registry"]
