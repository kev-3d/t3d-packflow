"""What the app tells Slack, and when: one function per event, all delivered through the outbox."""
from __future__ import annotations

from typing import Any

from . import slack_notify, slack_outbox

OPEN_ORDER = "Open order in OptimusPack"


def actor_name(user: Any) -> str:
    """Signed-in user's name (or e-mail); '' when there is no user (tests, sign-in disabled)."""
    return (getattr(user, "full_name", "") or getattr(user, "email", "") or "").strip()


def _by(verb: str, actor: str) -> str:
    return f"{verb} by *{actor}*" if actor else ""


def _mention(message: dict[str, Any], event: str) -> dict[str, Any]:
    """@mention the configured people (e.g. Hellui) right under the title."""
    people = slack_outbox.mentions_for(event)
    if not people:
        return message
    blocks = list(message.get("blocks") or [])
    position = 1 if blocks and blocks[0].get("type") == "header" else 0
    blocks.insert(position, slack_notify.mention_block(people))
    return {**message, "blocks": blocks}


def _order_link(order: dict[str, Any]) -> str | None:
    return slack_notify.app_link(order=order["id"]) if order.get("id") else None


def order_saved(order: dict[str, Any], changes: list[str] | None = None, details_known: bool = True,
                actor: str = "") -> str:
    """Save & Finish (``changes`` None) opens the order's Slack thread; Save & Update replies in it with
    the changes and refreshes the first message with the current plan. First attempt is made now, so
    the user learns the result; returns 'sent', 'failed' (retried automatically) or 'skipped'."""
    event = "order_updated" if changes is not None else "order_new"
    message = _mention(slack_notify.decorate(
        slack_notify.build_message(order, changes, details_known),
        _by("Updated" if changes is not None else "Saved", actor), _order_link(order), OPEN_ORDER), event)
    if changes is None:
        return slack_outbox.enqueue(event, message, wait=True, order_id=order.get("id"), thread_role="root")
    current_plan = slack_notify.decorate(slack_notify.build_message(order), _by("Last updated", actor),
                                         _order_link(order), OPEN_ORDER)
    return slack_outbox.enqueue(event, message, wait=True, order_id=order.get("id"), thread_role="reply",
                                root_status=f"🔄 Order {order['order_number']} updated — ready to pack",
                                root_message=current_plan)


def package_packed(package: dict[str, Any], actor: str = "") -> str:
    """Checklist: Mark packed / drag to Packed. Replies in the order's thread, in the background."""
    message = _mention(slack_notify.decorate(slack_notify.build_packed_message(package), _by("Packed", actor),
                                             slack_notify.app_link(page="checklist"), "Open Checklist"), "package_packed")
    return slack_outbox.enqueue("package_packed", message, order_id=package.get("order_id"), thread_role="reply",
                                root_status=f"✅ Order {package.get('po') or '—'} packed — ready for pickup")


def package_picked_up(package: dict[str, Any], email: dict[str, Any] | None = None, actor: str = "") -> str:
    """Checklist: the carrier collected the package. Replies in the order's thread, in the background."""
    message = _mention(slack_notify.decorate(slack_notify.build_pickup_message(package, email), _by("Pickup recorded", actor),
                                             slack_notify.app_link(page="checklist"), "Open Checklist"), "package_picked_up")
    return slack_outbox.enqueue("package_picked_up", message, order_id=package.get("order_id"), thread_role="reply",
                                root_status=f"🚚 Order {package.get('po') or '—'} picked up — on its way")


def send_test(actor: str = "") -> str:
    """Admin page: a test message, sent now (even if every event is switched off)."""
    title = "🔔 OptimusPack test message"
    message = slack_notify.decorate(
        {"text": title, "blocks": [
            {"type": "header", "text": {"type": "plain_text", "text": title, "emoji": True}},
            {"type": "section", "text": {"type": "mrkdwn", "text": "Slack notifications from OptimusPack reach this channel."}}]},
        _by("Sent", actor), slack_notify.app_link(), "Open OptimusPack")
    return slack_outbox.enqueue("test", message, wait=True, force=True)
