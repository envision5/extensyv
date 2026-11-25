"""Action item reminders, run by the scheduler: items due within 24 hours and overdue items get one reminder per
item per day: an e-mail to the item's owner (or the Meenoe owner when unassigned), the `action_item_due` webhook
event and a live `action_item_due` event to that person. Proposed (not yet accepted) items are skipped."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from ...db import session_scope
from ...events import hub
from ...models import ActionItem, ActionItemReminder, Meenoe, User
from ...util import iso, to_utc, utcnow
from .. import notify

WINDOW = timedelta(hours=24)


def run(now: datetime | None = None) -> int:
    """Send today's reminders. Returns how many were sent. Safe on several workers (unique key per item and day)."""
    from .. import webhooks
    now = to_utc(now or utcnow())
    day = now.date().isoformat()
    with session_scope() as s:
        due = s.exec(select(ActionItem).where(ActionItem.status.in_(["open", "in_progress"]),
                                              ActionItem.due_date.is_not(None),
                                              ActionItem.due_date <= now + WINDOW)).all()
        candidates = [(i.id, i.org_id, i.meenoe_id, i.title, i.owner_id, i.due_date) for i in due
                      if not i.meta.get("proposed")]
    sent = 0
    for item_id, org_id, meenoe_id, title, owner_id, due_date in candidates:
        kind = "overdue" if to_utc(due_date) < now else "due_soon"
        with session_scope() as s:
            try:
                s.add(ActionItemReminder(org_id=org_id, meenoe_id=meenoe_id, action_item_id=item_id, day=day,
                                         kind=kind))
                s.commit()
            except IntegrityError:
                s.rollback()
                continue  # already reminded today
            meenoe = s.get(Meenoe, meenoe_id)
            recipient = owner_id or (meenoe.owner_id if meenoe else None)
            user = s.get(User, recipient) if recipient else None
            email = user.email if user and user.status == "active" else None
            meenoe_title = meenoe.title if meenoe else ""
        when = "is overdue" if kind == "overdue" else "is due within 24 hours"
        path = f"/meenoes/{meenoe_id}"
        notify.enqueue(email, f"Action item {when}: {title}",
                       f"\"{title}\" (from \"{meenoe_title}\") {when} (due {iso(due_date)}).\n{notify._link(path)}\n",
                       org_id)
        webhooks.emit(org_id, "action_item_due", f"Action item {when}", title, path,
                      {"action_item_id": item_id, "kind": kind, "due_date": iso(due_date), "owner_id": recipient})
        if recipient:
            hub.publish({"type": "action_item_due", "action_item_id": item_id, "kind": kind}, meenoe_id, {recipient})
        sent += 1
    return sent
