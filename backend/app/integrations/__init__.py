"""Integrations: Jira, Linear, Asana, Google Workspace, Microsoft 365, Slack and Microsoft Teams.

Importing this package subscribes the domain-event handlers (services/hooks.py). Handlers only queue
`integration_jobs`; `app.integrations.jobs.deliver_pending()` (run by the scheduler) talks to the providers.
"""
from __future__ import annotations

from ..services import hooks
from . import booking, chat, sync

hooks.subscribe("action_item_changed", sync.on_action_item_changed)
hooks.subscribe("card_created", chat.on_card_created)
hooks.subscribe("checkin_created", chat.on_checkin_created)
hooks.subscribe("live_meeting_requested", booking.on_live_meeting_requested)

from .jobs import deliver_pending  # noqa: E402

__all__ = ["deliver_pending"]
