"""Slack notification sent when a packing plan is saved (Save & Finish).

Configuration (environment variables, first match wins):
  - SLACK_WEBHOOK_URL: Incoming Webhook URL (posts to the channel chosen when the webhook was created).
  - SLACK_BOT_TOKEN + SLACK_CHANNEL_ID: bot token (xoxb-, scope chat:write) posting via chat.postMessage.
If neither is set the notification is skipped. Failures never block saving the plan.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request
from urllib.parse import urlencode
from typing import Any, Callable

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 5
MAX_ITEM_LINES = 25

Sender = Callable[[str, dict[str, Any], dict[str, str]], dict[str, Any]]


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", **headers}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed Slack URLs
        body = response.read().decode("utf-8", "replace")
    if body.strip() == "ok":  # Incoming webhooks answer with plain "ok".
        return {"ok": True}
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"ok": False, "error": body[:200]}


def _fmt(value: Any) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def build_message(order: dict[str, Any], changes: list[str] | None = None, details_known: bool = True) -> dict[str, Any]:
    """Block Kit message: package ready to pack + packing list summary.

    ``changes`` set (even empty) means the order was saved before: the message says it was updated
    and lists what changed. ``details_known`` False: the earlier save has no record to compare with."""
    result = order["plan"]["result"]
    boxes = result.get("boxes") or []
    updated = changes is not None
    title = (f"🔄 Order {order['order_number']} has been updated" if updated
             else f"📦 Order {order['order_number']} is ready to pack")
    if order.get("priority") == "high":
        title = f"[HIGH] ⚡ {title}"
    lines: list[str] = []
    for box in boxes:
        dims = " x ".join(_fmt(v) for v in box.get("dimensions_cm", []))
        lines.append(f"*Box {box['sequence']} – {box['box_code']}* ({dims} cm, {_fmt(box.get('gross_weight_kg', 0))} kg)")
        for item in box.get("items", []):
            lines.append(f"   • {item['quantity']} × {item['name']}")
    if len(lines) > MAX_ITEM_LINES:
        hidden = len(lines) - MAX_ITEM_LINES
        lines = lines[:MAX_ITEM_LINES] + [f"_…and {hidden} more lines (see the saved PDF)_"]
    packing_list = "\n".join(lines) or "_No boxes in the plan._"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150], "emoji": True}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Client:*\n{order.get('client') or '—'}"},
            {"type": "mrkdwn", "text": f"*Boxes:*\n{result.get('box_count', len(boxes))}"},
            {"type": "mrkdwn", "text": f"*Units:*\n{result.get('unit_count', '—')}"},
            {"type": "mrkdwn", "text": f"*Total weight:*\n{_fmt(result.get('total_weight_kg', 0))} kg"},
        ]},
        {"type": "divider"},
    ]
    if updated:
        if changes:
            summary = "\n".join(f"• {change}" for change in changes)
        elif details_known:
            summary = "_The packing plan was saved again; products and boxes are the same._"
        else:
            summary = "_The previous version was saved before changes were tracked; see the packing list below._"
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"*Changes made*\n{summary}"[:3000]}})
        blocks.append({"type": "divider"})
    blocks.append({"type": "section", "text": {"type": "mrkdwn",
                   "text": f"*{'Updated packing list' if updated else 'Packing list'}*\n{packing_list}"[:3000]}})
    return {"text": title, "blocks": blocks}


def notify_plan_ready(order: dict[str, Any], sender: Sender = _post_json,
                      changes: list[str] | None = None, details_known: bool = True) -> str:
    """Send the notification (new order, or "updated" with its changes when ``changes`` is given).
    Returns 'sent', 'skipped' (not configured) or 'failed'."""
    webhook = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    token = os.getenv("SLACK_BOT_TOKEN", "").strip()
    channel = os.getenv("SLACK_CHANNEL_ID", "").strip()
    message = build_message(order, changes, details_known)
    try:
        if webhook:
            response = sender(webhook, message, {})
        elif token and channel:
            response = sender("https://slack.com/api/chat.postMessage", {"channel": channel, **message},
                              {"Authorization": f"Bearer {token}"})
        else:
            return "skipped"
    except Exception as error:  # Network/HTTP errors must not break Save & Finish.
        logger.warning("Slack notification failed for order %s: %s", order.get("order_number"), error)
        return "failed"
    if not response.get("ok"):
        logger.warning("Slack rejected notification for order %s: %s", order.get("order_number"), response.get("error"))
        return "failed"
    return "sent"


# ---------- Checklist: a package was marked as packed ----------

_SLOT_LABELS = {"morning": "Morning", "afternoon": "Afternoon"}


def _display_date(value: str | None) -> str:
    """"2026-12-04" -> "04/12/2026" (dates are shown as dd/mm/yyyy); other text unchanged."""
    parts = (value or "")[:10].split("-")
    return f"{parts[2]}/{parts[1]}/{parts[0]}" if len(parts) == 3 and all(p.isdigit() for p in parts) else (value or "")


def build_packed_message(package: dict[str, Any]) -> dict[str, Any]:
    """Block Kit message for the packing channel: the package is packed and ready to be collected.

    ``package`` is the checklist package as returned by ``GET /api/checklist`` (po, customer, destination,
    items, boxes, carrier, tracking, pickup_date, pickup_slot).
    """
    po = package.get("po") or "—"
    title = f"✅ {po} packed — ready for pickup ⏱"
    boxes = [box for box in (package.get("boxes") or []) if box]
    pickup = _display_date(package.get("pickup_date"))
    if pickup and package.get("pickup_slot"):
        pickup = f"{pickup} · {_SLOT_LABELS.get(package['pickup_slot'], package['pickup_slot'])}"
    carrier = " · ".join(part for part in (package.get("carrier"), package.get("tracking")) if part)
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150], "emoji": True}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Client:*\n{package.get('customer') or '—'}"},
            {"type": "mrkdwn", "text": f"*Destination:*\n{package.get('destination') or '—'}"},
            {"type": "mrkdwn", "text": f"*Boxes:*\n{len(boxes)}" + (f" ({', '.join(boxes)})" if boxes else "")},
            {"type": "mrkdwn", "text": f"*Units:*\n{package.get('items') or '—'}"},
            {"type": "mrkdwn", "text": f"*Carrier / tracking:*\n{carrier or '—'}"},
            {"type": "mrkdwn", "text": f"*Pickup:*\n{pickup or 'Not scheduled yet'}"},
        ]},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": "The package is packed and waiting to be collected."}]},
    ]
    return {"text": title, "blocks": blocks}


def notify_package_packed(package: dict[str, Any], sender: Sender = _post_json) -> str:
    """Tell the packing channel a package is packed. Returns 'sent', 'skipped' (not configured) or 'failed'."""
    webhook = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    token = os.getenv("SLACK_BOT_TOKEN", "").strip()
    channel = os.getenv("SLACK_CHANNEL_ID", "").strip()
    message = build_packed_message(package)
    try:
        if webhook:
            response = sender(webhook, message, {})
        elif token and channel:
            response = sender("https://slack.com/api/chat.postMessage", {"channel": channel, **message},
                              {"Authorization": f"Bearer {token}"})
        else:
            return "skipped"
    except Exception as error:  # Network/HTTP errors must never break the checklist.
        logger.warning("Slack packed notification failed for %s: %s", package.get("po"), error)
        return "failed"
    if not response.get("ok"):
        logger.warning("Slack rejected packed notification for %s: %s", package.get("po"), response.get("error"))
        return "failed"
    return "sent"


# ---------- Shared delivery and message extras (used by slack_events / slack_outbox) ----------

def configured_mode() -> str | None:
    """'bot' (thread per order; the webhook, if set, is the backup), 'webhook' or None (not configured)."""
    if os.getenv("SLACK_BOT_TOKEN", "").strip() and os.getenv("SLACK_CHANNEL_ID", "").strip():
        return "bot"
    if os.getenv("SLACK_WEBHOOK_URL", "").strip():
        return "webhook"
    return None


def has_webhook() -> bool:
    return bool(os.getenv("SLACK_WEBHOOK_URL", "").strip())


def bot_channel() -> str:
    return os.getenv("SLACK_CHANNEL_ID", "").strip()


def _result(call: Callable[[], dict[str, Any]]) -> tuple[str, str | None, dict[str, Any]]:
    try:
        response = call()
    except Exception as error:  # Network/HTTP errors are reported, never raised.
        return "failed", str(error)[:300] or error.__class__.__name__, {}
    if not response.get("ok"):
        return "failed", str(response.get("error") or "rejected")[:300], response
    return "sent", None, response


def bot_call(method: str, payload: dict[str, Any], sender: Sender = _post_json) -> tuple[str, str | None, dict[str, Any]]:
    """Slack Web API call with the bot token (chat.postMessage, chat.update).
    Returns ('sent' | 'skipped' | 'failed', error, response). Never raises."""
    token = os.getenv("SLACK_BOT_TOKEN", "").strip()
    if not token:
        return "skipped", None, {}
    return _result(lambda: sender(f"https://slack.com/api/{method}", payload, {"Authorization": f"Bearer {token}"}))


def webhook_post(message: dict[str, Any], sender: Sender = _post_json) -> tuple[str, str | None]:
    """Post through the Incoming Webhook (no threads). Returns ('sent' | 'skipped' | 'failed', error)."""
    webhook = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook:
        return "skipped", None
    status, error, _ = _result(lambda: sender(webhook, message, {}))
    return status, error


def with_title(message: dict[str, Any], title: str) -> dict[str, Any]:
    """The same message with a new header (used to show the order's status on the thread's first message)."""
    blocks = [dict(block) for block in message.get("blocks") or []]
    for block in blocks:
        if block.get("type") == "header":
            block["text"] = {"type": "plain_text", "text": title[:150], "emoji": True}
            break
    else:
        blocks.insert(0, {"type": "header", "text": {"type": "plain_text", "text": title[:150], "emoji": True}})
    return {**message, "text": title, "blocks": blocks}


def mention_block(user_ids: list[str]) -> dict[str, Any]:
    return {"type": "section", "text": {"type": "mrkdwn", "text": " ".join(f"<@{uid}>" for uid in user_ids)}}


def app_link(**params: Any) -> str | None:
    """Link into the app (``?order=12`` or ``?page=checklist``), from SLACK_APP_URL, PACKFLOW_APP_URL or
    the first address of AUTH_APP_URL (which may list several, comma-separated)."""
    configured = os.getenv("SLACK_APP_URL", "") or os.getenv("PACKFLOW_APP_URL", "") or os.getenv("AUTH_APP_URL", "")
    base = configured.split(",")[0].strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        return None
    return f"{base}/?{urlencode(params)}" if params else f"{base}/"


def decorate(message: dict[str, Any], byline: str = "", url: str | None = None,
             label: str = "Open in OptimusPack") -> dict[str, Any]:
    """Add who did it (a context line) and an "Open in OptimusPack" link button to a message."""
    blocks = list(message.get("blocks") or [])
    if byline:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": byline[:300]}]})
    if url:
        blocks.append({"type": "actions", "elements": [
            {"type": "button", "text": {"type": "plain_text", "text": label[:75], "emoji": True}, "url": url[:3000]}]})
    return {**message, "blocks": blocks}


def build_pickup_message(package: dict[str, Any], email: dict[str, Any] | None = None) -> dict[str, Any]:
    """The carrier collected the package: closes the cycle ready to pack -> packed -> picked up."""
    po = package.get("po") or "—"
    title = f"🚚 {po} picked up — on its way"
    boxes = [box for box in (package.get("boxes") or []) if box]
    carrier = " · ".join(part for part in (package.get("carrier"), package.get("tracking")) if part)
    status = (email or {}).get("status")
    if status == "sent":
        client_email = "Sent to " + ", ".join((email or {}).get("recipients") or []) if (email or {}).get("recipients") else "Sent"
    elif status == "failed":
        client_email = "⚠️ Could not be sent"
    else:
        client_email = "Not sent"
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": title[:150], "emoji": True}},
        {"type": "section", "fields": [
            {"type": "mrkdwn", "text": f"*Client:*\n{package.get('customer') or '—'}"},
            {"type": "mrkdwn", "text": f"*Destination:*\n{package.get('destination') or '—'}"},
            {"type": "mrkdwn", "text": f"*Carrier / tracking:*\n{carrier or '—'}"},
            {"type": "mrkdwn", "text": f"*Boxes / units:*\n{len(boxes)} / {package.get('items') or '—'}"},
            {"type": "mrkdwn", "text": f"*Picked up:*\n{_display_date(package.get('picked_up_at')) or 'Today'}"},
            {"type": "mrkdwn", "text": f"*Client e-mail:*\n{client_email}"[:2000]},
        ]},
    ]
    return {"text": title, "blocks": blocks}
