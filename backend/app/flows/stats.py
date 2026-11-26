"""Flow numbers for Insights: how many flows finish, how long they take, which steps run late."""
from __future__ import annotations
from collections import Counter, defaultdict
from statistics import median
from typing import Any
from sqlmodel import Session, select
from ..models import Flow, FlowStep
from ..util import to_utc, utcnow
def _late(st: FlowStep, now) -> bool:  # noqa: ANN001
    if st.due_at is None:
        return False
    end = to_utc(st.finished_at) if st.finished_at and st.status in ("done", "skipped") else now
    return end > to_utc(st.due_at) and st.status not in ("cancelled",)
def compute(s: Session, org_id: str) -> dict[str, Any]:
    now = utcnow()
    flows = [f for f in s.exec(select(Flow).where(Flow.org_id == org_id)).all() if f.status not in ("proposing",)]
    by_template: dict[str, list[Flow]] = defaultdict(list)
    for f in flows:
        by_template[f.template_key or "unknown"].append(f)
    templates = []
    for key, items in sorted(by_template.items()):
        started = [f for f in items if f.status not in ("proposed", "rejected")]
        done = [f for f in started if f.status == "done"]
        hours = [(to_utc(f.completed_at) - to_utc(f.created_at)).total_seconds() / 3600 for f in done if f.completed_at]
        templates.append({"key": key, "name": next((f.title for f in items if f.title), key), "flows": len(items),
                          "started": len(started), "done": len(done),
                          "completion_rate": round(len(done) / len(started), 3) if started else None,
                          "median_hours_to_done": round(median(hours), 2) if hours else None})
    flow_ids = {f.id for f in flows}
    steps = [x for x in s.exec(select(FlowStep).where(FlowStep.org_id == org_id)).all() if x.flow_id in flow_ids]
    late = [x for x in steps if _late(x, now)]
    worst = Counter((x.kind, x.key) for x in late).most_common(5)
    return {"flows": {"total": len(flows), "by_status": dict(Counter(f.status for f in flows))},
            "templates": templates,
            "steps": {"total": len(steps), "late": len(late),
                      "most_late": [{"kind": k, "key": key, "late": n} for (k, key), n in worst]}}
