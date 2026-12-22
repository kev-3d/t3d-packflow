"""Slack outbox: every notification is stored, sent in the background and retried, so none is lost.

Lifecycle of a row: pending -> sending -> sent, or back to pending with a later ``next_attempt_at``
after a failure (retries after 1, 5 and 15 minutes), and failed after the last attempt. A failed (or
sent) message can be resent from the admin page. Each event type can be switched off in app_settings.

Threads (bot token): the first message of an order opens its thread (``slack_threads``); later
events of the order reply in it and update the first message's title with the order's status. When
the bot cannot post (bad token, bot not in the channel, or every retry used) the Incoming Webhook,
if set, sends the message instead, outside the thread, so the team is still told.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from . import slack_notify
from .database import connect, now_iso

logger = logging.getLogger(__name__)

# event -> label shown in the settings page
EVENTS = {
    "order_new": "New order ready to pack (Save & Finish)",
    "order_updated": "Order updated (Save & Update)",
    "package_packed": "Package packed (Checklist)",
    "package_picked_up": "Package picked up by the carrier (Checklist)",
    "digest_daily": "Daily summary: packed yesterday + waiting for pickup (weekdays, morning)",
    "digest_weekly": "Weekly summary: packed and picked up last week (Mondays, morning)",
    "digest_monthly": "Monthly summary: packed and picked up last month (1st of the month, morning)",
}
SETTINGS_KEY = "slack_events"
MENTIONS_KEY = "slack_mentions"
DEFAULT_MENTION_EVENTS = {"order_new": True, "order_updated": True, "package_packed": False, "package_picked_up": False,
                          "digest_daily": False, "digest_weekly": False, "digest_monthly": False}
MEMBER_ID = re.compile(r"^[UW][A-Z0-9]{6,20}$")
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
STALE_SENDING = timedelta(minutes=5)  # a row stuck in "sending" (process stopped mid-send) is retried
WAIT_FOR_ROOT = timedelta(seconds=20)  # a reply waits for its order's first message to be sent
RETRY_LOOP_SECONDS = 60
# Bot errors that a retry will not fix: go straight to the webhook backup.
PERMANENT_BOT_ERRORS = {
    "invalid_auth", "not_authed", "token_revoked", "token_expired", "account_inactive", "channel_not_found",
    "not_in_channel", "is_archived", "missing_scope", "no_permission", "restricted_action", "ekm_access_denied",
}

_loop_started = threading.Event()


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- settings ----------

def _stored(key: str) -> dict[str, Any]:
    with connect() as db:
        row = db.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    try:
        value = json.loads(row["value"]) if row else {}
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _store(key: str, value: dict[str, Any]) -> None:
    with connect() as db:
        db.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) "
                   "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))


def event_settings() -> dict[str, bool]:
    """Which events are sent to Slack (all on by default)."""
    stored = _stored(SETTINGS_KEY)
    return {event: bool(stored.get(event, True)) for event in EVENTS}


def save_event_settings(changes: dict[str, bool]) -> dict[str, bool]:
    settings = {**event_settings(), **{key: bool(value) for key, value in changes.items() if key in EVENTS}}
    _store(SETTINGS_KEY, settings)
    return settings


def _member_ids(values: Any) -> list[str]:
    items = values.split(",") if isinstance(values, str) else (values or [])
    ids: list[str] = []
    for item in items:
        member = str(item).strip().lstrip("@").upper()
        if member and member not in ids:
            ids.append(member)
    return ids


def mention_settings() -> dict[str, Any]:
    """Who is @mentioned, and on which events. Until saved from the settings page the people come from
    SLACK_MENTION_USER_IDS (comma-separated Slack member IDs)."""
    stored = _stored(MENTIONS_KEY)
    user_ids = _member_ids(stored["user_ids"] if "user_ids" in stored else os.getenv("SLACK_MENTION_USER_IDS", ""))
    events = stored.get("events") if isinstance(stored.get("events"), dict) else {}
    return {"user_ids": user_ids,
            "events": {event: bool(events.get(event, DEFAULT_MENTION_EVENTS[event])) for event in EVENTS}}


def save_mention_settings(user_ids: list[str] | str | None = None, events: dict[str, bool] | None = None) -> dict[str, Any]:
    current = mention_settings()
    ids = current["user_ids"] if user_ids is None else _member_ids(user_ids)
    invalid = [member for member in ids if not MEMBER_ID.match(member)]
    if invalid:
        raise ValueError(f"Not a Slack member ID: {', '.join(invalid)} (it looks like U0123ABCD).")
    chosen = {**current["events"], **{key: bool(value) for key, value in (events or {}).items() if key in EVENTS}}
    _store(MENTIONS_KEY, {"user_ids": ids, "events": chosen})
    return mention_settings()


def mentions_for(event: str) -> list[str]:
    settings = mention_settings()
    return settings["user_ids"] if settings["events"].get(event) else []


# ---------- queue ----------

def _public(row: Any) -> dict[str, Any]:
    entry = dict(row)
    for private in ("payload_json", "root_json"):
        entry.pop(private, None)
    return entry


def enqueue(event: str, message: dict[str, Any], wait: bool = False, force: bool = False, *,
            order_id: int | None = None, thread_role: str | None = None,
            root_status: str | None = None, root_message: dict[str, Any] | None = None) -> str:
    """Store a message and send it. ``order_id`` + ``thread_role`` ('root' opens the order's thread,
    'reply' answers in it); ``root_status`` is the new title of the thread's first message and
    ``root_message`` its new content (both applied after the reply is sent). Returns:

    - 'skipped': Slack not configured, or the event is switched off (nothing stored);
    - 'sent' / 'failed' with ``wait`` (first attempt done now; a failure is retried later);
    - 'queued' without ``wait`` (sent in a background thread).
    """
    if slack_notify.configured_mode() is None:
        return "skipped"
    if not force and event in EVENTS and not event_settings().get(event, True):
        return "skipped"
    timestamp = now_iso()
    with connect() as db:
        outbox_id = db.insert_returning_id(
            "INSERT INTO slack_outbox (event, title, payload_json, status, created_at, updated_at, "
            "order_id, thread_role, root_status, root_json) "
            "VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?) RETURNING id",
            (event, str(message.get("text") or "")[:300], json.dumps(message), timestamp, timestamp,
             order_id, thread_role if order_id else None, root_status,
             json.dumps(root_message) if root_message else None))
    if wait:
        return deliver(outbox_id)
    threading.Thread(target=deliver, args=(outbox_id,), daemon=True).start()
    return "queued"


def thread_of(order_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute("SELECT * FROM slack_threads WHERE order_id = ?", (order_id,)).fetchone()
    return dict(row) if row else None


def _root_pending(row: dict[str, Any]) -> bool:
    """Is the order's first message still waiting to be sent (so this reply must wait for it)?"""
    with connect() as db:
        return db.execute(
            "SELECT 1 FROM slack_outbox WHERE order_id = ? AND thread_role = 'root' AND id < ? "
            "AND status IN ('pending', 'sending')", (row["order_id"], row["id"])).fetchone() is not None


def _refresh_root(thread: dict[str, Any], row: dict[str, Any]) -> None:
    """Show the order's current status (and, after an update, its current plan) on the thread's
    first message. A failure here is only logged: the reply itself was sent."""
    if not row.get("root_status") and not row.get("root_json"):
        return
    base = json.loads(row["root_json"] or thread["root_json"])
    title = row.get("root_status") or thread.get("status_title")
    shown = slack_notify.with_title(base, title) if title else base
    status, error, _ = slack_notify.bot_call("chat.update", {"channel": thread["channel"], "ts": thread["ts"], **shown})
    if status != "sent":
        logger.warning("Slack thread of order %s not updated: %s", thread["order_id"], error)
        return
    with connect() as db:
        db.execute("UPDATE slack_threads SET root_json = ?, status_title = ?, updated_at = ? WHERE order_id = ?",
                   (json.dumps(base), title, now_iso(), thread["order_id"]))


def _deliver_bot(row: dict[str, Any], message: dict[str, Any]) -> tuple[str, str | None, str | None]:
    """Post with the bot, in the order's thread. Returns (status, error, ts); status 'wait' means
    the order's first message has not been sent yet."""
    order_id = row.get("order_id")
    thread = thread_of(order_id) if order_id else None
    if order_id and thread is None and row.get("thread_role") == "reply" and _root_pending(row):
        return "wait", None, None
    payload: dict[str, Any] = {"channel": thread["channel"] if thread else slack_notify.bot_channel(), **message}
    if thread:
        payload["thread_ts"] = thread["ts"]
    status, error, response = slack_notify.bot_call("chat.postMessage", payload)
    if status != "sent":
        return status, error, None
    ts = str(response.get("ts") or "")
    if order_id and thread is None and ts:
        # This message opens the order's thread (normally "ready to pack"; for orders saved before
        # threads existed, whichever event comes first).
        timestamp = now_iso()
        with connect() as db:
            db.execute("INSERT INTO slack_threads (order_id, channel, ts, root_json, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (order_id) DO NOTHING",
                       (order_id, str(response.get("channel") or payload["channel"]), ts, json.dumps(message),
                        timestamp, timestamp))
    elif thread and row.get("thread_role") == "reply":
        _refresh_root(thread, row)
    return "sent", None, ts


def deliver(outbox_id: int) -> str:
    """One attempt for a pending row; returns 'sent', 'failed' (retried later or given up), 'waiting'
    (its order's first message goes first) or 'busy'."""
    with connect() as db:
        claimed = db.execute(
            "UPDATE slack_outbox SET status = 'sending', attempts = attempts + 1, updated_at = ? "
            "WHERE id = ? AND status = 'pending'", (_iso(_now()), outbox_id)).rowcount
        if not claimed:
            return "busy"
        row = dict(db.execute("SELECT * FROM slack_outbox WHERE id = ?", (outbox_id,)).fetchone())
    message = json.loads(row["payload_json"])
    attempts = int(row["attempts"])
    mode = slack_notify.configured_mode()
    via, ts = mode, None
    if mode == "bot":
        status, error, ts = _deliver_bot(row, message)
        if status == "wait":
            with connect() as db:
                db.execute("UPDATE slack_outbox SET status = 'pending', attempts = attempts - 1, next_attempt_at = ?, "
                           "updated_at = ? WHERE id = ?", (_iso(_now() + WAIT_FOR_ROOT), _iso(_now()), outbox_id))
            return "waiting"
        if status == "failed" and slack_notify.has_webhook() and (error in PERMANENT_BOT_ERRORS or attempts >= MAX_ATTEMPTS):
            bot_error = error
            status, error = slack_notify.webhook_post(message)
            via = "webhook"
            error = f"Bot: {bot_error}; sent with the webhook (outside the thread)" if status == "sent" else f"Bot: {bot_error}; webhook: {error}"
    elif mode == "webhook":
        status, error = slack_notify.webhook_post(message)
    else:
        status, error = "skipped", None
    timestamp = _iso(_now())
    with connect() as db:
        if status == "sent":
            db.execute("UPDATE slack_outbox SET status = 'sent', sent_at = ?, updated_at = ?, last_error = ?, "
                       "next_attempt_at = NULL, slack_ts = ?, via = ? WHERE id = ?",
                       (timestamp, timestamp, error, ts or None, via, outbox_id))
            return "sent"
        if status == "skipped":  # Slack configuration removed meanwhile: keep it for a manual resend
            error = "Slack is not configured"
        if attempts < MAX_ATTEMPTS and status != "skipped":
            retry_at = _iso(_now() + RETRY_DELAYS[attempts - 1])
            db.execute("UPDATE slack_outbox SET status = 'pending', last_error = ?, next_attempt_at = ?, updated_at = ? "
                       "WHERE id = ?", (error, retry_at, timestamp, outbox_id))
        else:
            db.execute("UPDATE slack_outbox SET status = 'failed', last_error = ?, next_attempt_at = NULL, updated_at = ? "
                       "WHERE id = ?", (error, timestamp, outbox_id))
    logger.warning("Slack message %s not sent (attempt %s): %s", outbox_id, attempts, error)
    return "failed"


def retry_due() -> int:
    """Send every pending message whose retry time has come; returns how many were attempted."""
    now = _now()
    with connect() as db:
        db.execute("UPDATE slack_outbox SET status = 'pending', next_attempt_at = ? "
                   "WHERE status = 'sending' AND updated_at < ?", (_iso(now), _iso(now - STALE_SENDING)))
        due = [row["id"] for row in db.execute(
            "SELECT id FROM slack_outbox WHERE status = 'pending' AND next_attempt_at IS NOT NULL "
            "AND next_attempt_at <= ? ORDER BY id", (_iso(now),)).fetchall()]
    for outbox_id in due:
        deliver(outbox_id)
    return len(due)


def resend(outbox_id: int) -> dict[str, Any] | None:
    """Send a message again now (a failed one, or a sent one someone deleted in Slack)."""
    with connect() as db:
        reset = db.execute(
            "UPDATE slack_outbox SET status = 'pending', attempts = 0, next_attempt_at = NULL, updated_at = ? "
            "WHERE id = ? AND status IN ('failed', 'sent')", (now_iso(), outbox_id)).rowcount
        exists = db.execute("SELECT 1 FROM slack_outbox WHERE id = ?", (outbox_id,)).fetchone()
    if exists is None:
        return None
    if reset:
        deliver(outbox_id)
    with connect() as db:
        return _public(db.execute("SELECT * FROM slack_outbox WHERE id = ?", (outbox_id,)).fetchone())


def recent(limit: int = 50) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("SELECT * FROM slack_outbox ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),)).fetchall()
    return [_public(row) for row in rows]


def counts() -> dict[str, int]:
    with connect() as db:
        rows = db.execute("SELECT status, COUNT(*) AS n FROM slack_outbox GROUP BY status").fetchall()
    return {row["status"]: int(row["n"]) for row in rows}


def _retry_loop() -> None:
    while True:
        try:
            retry_due()
        except Exception:  # the loop must survive a database hiccup
            logger.exception("Slack retry loop failed")
        threading.Event().wait(RETRY_LOOP_SECONDS)


def start_retry_loop() -> None:
    """Started once at app start-up (lifespan); retries pending messages every minute."""
    if _loop_started.is_set():
        return
    _loop_started.set()
    threading.Thread(target=_retry_loop, name="slack-retry", daemon=True).start()
