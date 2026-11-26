"""Pings: reaching the person when something truly needs them, on the channels they chose, in the order they chose.
Importing this package subscribes it to the domain events (see `hooks.py`). `engine.advance` runs in the scheduler."""
from __future__ import annotations
from . import channels, engine, hooks, ladder, prefs
hooks.subscribe()
__all__ = ["channels", "engine", "hooks", "ladder", "prefs"]
