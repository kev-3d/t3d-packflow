"""Admin API for Slack notifications: which events are sent, a test message, the delivery log and the digests."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import digests, slack_events, slack_notify, slack_outbox
from .auth import User, current_user, require_admin

router = APIRouter(dependencies=[Depends(require_admin)])


class SlackMentionsUpdate(BaseModel):
    user_ids: list[str] | None = None
    events: dict[str, bool] | None = None


class DigestScheduleUpdate(BaseModel):
    timezone: str | None = None
    hour: int | None = None


class SlackSettingsUpdate(BaseModel):
    events: dict[str, bool] | None = None
    mentions: SlackMentionsUpdate | None = None
    digests: DigestScheduleUpdate | None = None


DigestKind = Literal["daily", "weekly", "monthly"]


def _settings() -> dict[str, Any]:
    return {
        "mode": slack_notify.configured_mode(),
        "webhook_backup": slack_notify.configured_mode() == "bot" and slack_notify.has_webhook(),
        "mentions": slack_outbox.mention_settings(),
        "app_url": slack_notify.app_link(),
        "events": slack_outbox.event_settings(),
        "labels": slack_outbox.EVENTS,
        "counts": slack_outbox.counts(),
        "digests": digests.schedule_settings(),
    }


@router.get("/api/settings/slack")
def get_slack_settings() -> dict[str, Any]:
    return _settings()


@router.put("/api/settings/slack")
def update_slack_settings(payload: SlackSettingsUpdate) -> dict[str, Any]:
    mention_events = payload.mentions.events if payload.mentions else None
    unknown = sorted((set(payload.events or {}) | set(mention_events or {})) - set(slack_outbox.EVENTS))
    if unknown:
        raise HTTPException(422, f"Unknown Slack event: {', '.join(unknown)}.")
    if payload.mentions:
        try:
            slack_outbox.save_mention_settings(payload.mentions.user_ids, mention_events)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    if payload.digests:
        try:
            digests.save_schedule_settings(payload.digests.timezone, payload.digests.hour)
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
    if payload.events:
        slack_outbox.save_event_settings(payload.events)
    return _settings()


@router.post("/api/settings/slack/test")
def send_slack_test(user: User | None = Depends(current_user)) -> dict[str, Any]:
    if slack_notify.configured_mode() is None:
        raise HTTPException(422, "Slack is not configured on the server (SLACK_BOT_TOKEN + SLACK_CHANNEL_ID, or SLACK_WEBHOOK_URL).")
    return {"status": slack_events.send_test(slack_events.actor_name(user))}


@router.get("/api/slack/outbox")
def slack_outbox_log(limit: int = 50) -> list[dict[str, Any]]:
    return slack_outbox.recent(limit)


@router.post("/api/slack/outbox/{outbox_id}/resend")
def resend_slack_message(outbox_id: int) -> dict[str, Any]:
    entry = slack_outbox.resend(outbox_id)
    if entry is None:
        raise HTTPException(404, "Slack message not found.")
    return entry


@router.get("/api/settings/slack/digests/{kind}/preview")
def preview_slack_digest(kind: DigestKind, day: date | None = None) -> dict[str, Any]:
    """The digest that would be sent on ``day`` (default today), without sending it."""
    return digests.preview(kind, day)


@router.post("/api/settings/slack/digests/{kind}/send")
def send_slack_digest(kind: DigestKind) -> dict[str, Any]:
    if slack_notify.configured_mode() is None:
        raise HTTPException(422, "Slack is not configured on the server (SLACK_BOT_TOKEN + SLACK_CHANNEL_ID, or SLACK_WEBHOOK_URL).")
    return {"status": digests.send_now(kind)}
