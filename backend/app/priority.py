"""Packing priority of purchase orders: low, medium (default) or high.

Only admins set it. The app only *suggests* High when the PO's requested date is close;
it never changes the priority by itself.

Environment:
    PRIORITY_SUGGEST_DAYS  Business days ahead (default 3) within which a requested date suggests High.
"""
from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Any

PRIORITIES = ("low", "medium", "high")
DEFAULT_PRIORITY = "medium"
# Orders already boxed or gone need no packing priority any more.
DONE_STATUSES = frozenset({"boxed", "waiting_for_courier", "shipped"})


def suggest_days() -> int:
    try:
        return max(0, int(os.getenv("PRIORITY_SUGGEST_DAYS", "3")))
    except ValueError:
        return 3


def business_days_until(target: date, today: date) -> int:
    """Business days (Mon–Fri) from today to target; negative when target is past."""
    if target <= today:
        return -sum(1 for n in range((today - target).days) if (target + timedelta(n)).weekday() < 5)
    return sum(1 for n in range(1, (target - today).days + 1) if (today + timedelta(n)).weekday() < 5)


def suggestion(order: dict[str, Any], today: date | None = None) -> str | None:
    """'high' when the order is not High yet, still to pack, and its requested date is overdue
    or within PRIORITY_SUGGEST_DAYS business days; otherwise None."""
    if order.get("priority") == "high" or order.get("status") in DONE_STATUSES:
        return None
    raw = str(order.get("requested_date") or "")[:10]
    try:
        requested = date.fromisoformat(raw)
    except ValueError:
        return None
    return "high" if business_days_until(requested, today or date.today()) <= suggest_days() else None


def with_suggestion(order: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    order["priority"] = order.get("priority") or DEFAULT_PRIORITY
    order["priority_suggestion"] = suggestion(order, today)
    return order
