"""Placeholders in step titles and parameters: `{{decision.title}}`, `{{decision.option.amount}}`, `{{extensyv.title}}`,
`{{steps.summary.body}}`. `decision.*` and `extensyv.*` are filled when the flow is proposed, `steps.*` when the step runs."""
from __future__ import annotations
import re
from typing import Any
PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][\w.]*)\s*\}\}")
class Unresolved(ValueError):
    def __init__(self, path: str):
        super().__init__(f"Cannot fill in {{{{{path}}}}}")
        self.path = path
def lookup(path: str, scope: dict[str, Any]) -> Any:
    cur: Any = scope
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            raise Unresolved(path)
    return cur
def _text(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)
def render(value: Any, scope: dict[str, Any], *, only: tuple[str, ...] | None = None) -> Any:
    """Fill placeholders in strings, lists and dicts. With `only`, other roots are left as they are for later. A string
    that is exactly one placeholder keeps the value's type (a number stays a number)."""
    if isinstance(value, str):
        def covered(path: str) -> bool:
            return only is None or path.split(".")[0] in only
        whole = PLACEHOLDER.fullmatch(value.strip())
        if whole and covered(whole.group(1)):
            return lookup(whole.group(1), scope)
        return PLACEHOLDER.sub(lambda m: _text(lookup(m.group(1), scope)) if covered(m.group(1)) else m.group(0), value)
    if isinstance(value, list):
        return [render(v, scope, only=only) for v in value]
    if isinstance(value, dict):
        return {k: render(v, scope, only=only) for k, v in value.items()}
    return value
def placeholders(value: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(value, str):
        out |= {m.group(1) for m in PLACEHOLDER.finditer(value)}
    elif isinstance(value, list):
        for v in value:
            out |= placeholders(v)
    elif isinstance(value, dict):
        for v in value.values():
            out |= placeholders(v)
    return out
