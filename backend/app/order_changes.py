"""What changed in an order between two Save & Finish / Save & Update saves.

``snapshot`` captures the parts a packer cares about (order details, product lines and the
packing plan) and is stored with each saved report; ``diff`` compares two snapshots and returns
short, human-readable lines for the Slack "order updated" message.
"""
from __future__ import annotations

from typing import Any

# order column -> label shown in the change list
TRACKED_FIELDS = {
    "client": "Client",
    "delivery_address": "Delivery address",
    "requested_date": "Requested date",
    "order_date": "Order date",
    "currency": "Currency",
    "terms": "Terms",
    "notes": "Notes",
}
MAX_CHANGES = 15


def _line_name(item: dict[str, Any]) -> str:
    return (item.get("description") or item.get("product_name") or item.get("sku_raw") or "Item").strip()


def snapshot(order: dict[str, Any]) -> dict[str, Any]:
    """Comparable summary of an order and its current packing plan."""
    lines: dict[str, int] = {}
    for item in order.get("items") or []:
        name = _line_name(item)
        lines[name] = lines.get(name, 0) + int(item.get("quantity") or 0)
    result = (order.get("plan") or {}).get("result") or {}
    boxes = [
        {"code": str(box.get("box_code") or box.get("box_name") or ""),
         "items": {str(i.get("name")): int(i.get("quantity") or 0) for i in box.get("items", [])}}
        for box in result.get("boxes", [])
    ]
    return {
        "fields": {key: str(order.get(key) or "").strip() for key in TRACKED_FIELDS},
        "total": round(float(order.get("total_amount") or 0), 2),
        "lines": lines,
        "plan": {
            "boxes": boxes,
            "units": int(result.get("unit_count") or 0),
            "weight_kg": round(float(result.get("total_weight_kg") or 0), 2),
        },
    }


def _fmt(value: float) -> str:
    return f"{value:g}"


def diff(previous: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """Readable change lines (Slack mrkdwn), empty when nothing a packer cares about changed."""
    changes: list[str] = []

    for key, label in TRACKED_FIELDS.items():
        before, after = previous.get("fields", {}).get(key, ""), current["fields"].get(key, "")
        if before == after:
            continue
        if key in {"delivery_address", "terms", "notes"}:
            changes.append(f"*{label}* changed")
        else:
            changes.append(f"*{label}:* {before or '—'} → {after or '—'}")

    old_lines, new_lines = previous.get("lines", {}), current["lines"]
    for name in sorted(set(old_lines) | set(new_lines)):
        before, after = old_lines.get(name), new_lines.get(name)
        if before == after:
            continue
        if before is None:
            changes.append(f"➕ Added {after} × {name}")
        elif after is None:
            changes.append(f"➖ Removed {before} × {name}")
        else:
            changes.append(f"✏️ {name}: {before} → {after} units")

    old_plan, new_plan = previous.get("plan", {}), current["plan"]
    old_codes = [box["code"] for box in old_plan.get("boxes", [])]
    new_codes = [box["code"] for box in new_plan["boxes"]]
    if old_codes != new_codes:
        changes.append(f"📦 Boxes: {len(old_codes)} ({', '.join(old_codes) or '—'}) → "
                       f"{len(new_codes)} ({', '.join(new_codes) or '—'})")
    elif [box["items"] for box in old_plan.get("boxes", [])] != [box["items"] for box in new_plan["boxes"]]:
        changes.append("📦 Products were redistributed between the boxes")
    if old_plan.get("units") != new_plan["units"]:
        changes.append(f"🔢 Units: {old_plan.get('units', 0)} → {new_plan['units']}")
    if old_plan.get("weight_kg") != new_plan["weight_kg"]:
        changes.append(f"⚖️ Total weight: {_fmt(old_plan.get('weight_kg', 0))} kg → {_fmt(new_plan['weight_kg'])} kg")

    if len(changes) > MAX_CHANGES:
        hidden = len(changes) - MAX_CHANGES
        changes = changes[:MAX_CHANGES] + [f"_…and {hidden} more changes (see the saved PDF)_"]
    return changes
