"""Editable packing list: invoice lines, physical boxes and how many units of each line go in each box.

The packing plan gives the starting draft (``from_plan``). The warehouse then adjusts boxes,
allocations, packing material and measured gross weights. ``compute`` returns per-box weights
plus the blocking errors (the final document needs none) and non-blocking fit/weight warnings.
The same rules are mirrored in ``frontend/src/packingList.ts`` for live feedback; the backend
remains the authority when a list is finalized.
"""
from __future__ import annotations

import math
import re
from typing import Any

from .shipping_docs import DEFAULT_EXPORTER, format_date, product_code

LIMITS = {"text": 200, "long_text": 4000, "lines": 500, "boxes": 200}
TEXT_FIELDS = ("invoice_number", "invoice_date", "reference", "origin_country", "destination_country",
               "dispatch", "packing_info", "signatory_name", "signatory_title", "signatory_email", "additional_info")
EXPORTER_FIELDS = ("company", "address", "phone", "contact")
CONSIGNEE_FIELDS = ("name", "address", "contact", "phone", "email")
_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
EPS = 1e-9


class PackingListError(ValueError):
    """Invalid packing list draft (bad structure, type or length)."""


# --------------------------------------------------------------------------- helpers


def _positive(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _non_negative(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) or (
        isinstance(value, float) and value.is_integer())


def _dims(value: Any) -> list[float | None]:
    """Three dimensions in cm; missing or invalid values become None."""
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        return [None, None, None]
    return [float(v) if _positive(v) else None for v in value]


def _number_or_none(value: Any, *, allow_zero: bool = True) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PackingListError("Weights must be numbers.")
    if value < 0 or (value == 0 and not allow_zero):
        raise PackingListError("Weights must be positive.")
    return float(value)


def box_label(index: int) -> str:
    return f"Box {index + 1}"


# --------------------------------------------------------------------------- draft


def empty_draft(*, exporter: dict[str, str] | None = None) -> dict[str, Any]:
    profile = {**DEFAULT_EXPORTER, **(exporter or {})}
    return {
        "invoice_number": "", "invoice_date": "", "reference": "",
        "exporter": {key: profile.get(key, "") for key in EXPORTER_FIELDS},
        "consignee": {key: "" for key in CONSIGNEE_FIELDS},
        "origin_country": profile.get("country_of_origin", ""),
        "destination_country": "",
        "dispatch": "",
        "packing_info": profile.get("packing_info", ""),
        "signatory_name": profile.get("signatory_name", ""),
        "signatory_title": profile.get("signatory_title", ""),
        # Contact e-mail printed under the signatory; defaults to the signed-in user's.
        "signatory_email": "",
        "additional_info": "",
        "lines": [],
        "boxes": [],
    }


def from_plan(order: dict[str, Any], *, exporter: dict[str, str] | None = None,
              consignee: dict[str, str] | None = None, destination: str = "", dispatch: str = "",
              eans: dict[int, str] | None = None) -> dict[str, Any]:
    """Starting draft: one line per order item and the boxes of the latest plan.

    The plan stores ``str(products.id)`` as each item's sku; its per-box counts are spread over
    the order lines of that product in order. Units the plan could not place stay unassigned.
    """
    draft = empty_draft(exporter=exporter)
    draft.update({
        "invoice_date": (order.get("order_date") or "")[:10],
        "reference": order.get("order_number") or "",
        "consignee": {**draft["consignee"], **{k: v for k, v in (consignee or {}).items() if k in CONSIGNEE_FIELDS},
                      "name": (consignee or {}).get("name") or order.get("client") or ""},
        "destination_country": destination,
        "dispatch": dispatch,
    })
    if not draft["consignee"]["address"]:
        draft["consignee"]["address"] = order.get("delivery_address") or ""

    lines = []
    for index, item in enumerate(order.get("items") or []):
        if (item.get("quantity") or 0) <= 0:
            continue
        product_id = item.get("product_id")
        weight = item.get("weight_kg")
        lines.append({
            "id": f"L{index + 1}",
            "product_id": product_id,
            "code": product_code(item),
            "description": item.get("description") or item.get("product_name") or "",
            "ean": (eans or {}).get(product_id, "") if product_id is not None else "",
            "quantity": int(item["quantity"]),
            "unit_weight_kg": float(weight) if _positive(weight) else None,
            "dims_cm": _dims([item.get("length_cm"), item.get("width_cm"), item.get("height_cm")]),
        })
    draft["lines"] = lines

    remaining = {line["id"]: line["quantity"] for line in lines}
    boxes = []
    plan = (order.get("plan") or {}).get("result") or {}
    for index, box in enumerate(plan.get("boxes") or []):
        allocations: dict[str, int] = {}
        for item in box.get("items") or []:
            left = int(item.get("quantity") or 0)
            for line in lines:
                if left <= 0:
                    break
                if str(line["product_id"]) != str(item.get("sku")):
                    continue
                take = min(left, remaining[line["id"]])
                if take:
                    allocations[line["id"]] = allocations.get(line["id"], 0) + take
                    remaining[line["id"]] -= take
                    left -= take
        boxes.append({
            "id": f"B{index + 1}",
            "label": box_label(index),
            "box_type_id": box.get("box_type_id"),
            "box_code": box.get("box_code") or "",
            "dims_cm": _dims(box.get("dimensions_cm")),
            "tare_kg": float(box["empty_weight_kg"]) if _non_negative(box.get("empty_weight_kg")) else None,
            "packing_material_kg": 0.0,
            "measured_gross_kg": None,
            "allocations": allocations,
        })
    draft["boxes"] = boxes
    return draft


def _text(raw: dict[str, Any], key: str, limit: int) -> str:
    value = raw.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise PackingListError(f"Invalid {key.replace('_', ' ')}.")
    return value


def normalize_draft(raw: Any) -> dict[str, Any]:
    """Validate structure, types and lengths; returns a clean copy. Raises PackingListError.

    Incomplete data (blank weights, unassigned units) is allowed: those are reported by
    ``compute`` as issues so a draft can be saved at any point.
    """
    if not isinstance(raw, dict):
        raise PackingListError("Invalid packing list.")
    out: dict[str, Any] = {}
    for key in TEXT_FIELDS:
        out[key] = _text(raw, key, LIMITS["long_text"] if key in ("additional_info", "packing_info") else LIMITS["text"])
    for group, fields in (("exporter", EXPORTER_FIELDS), ("consignee", CONSIGNEE_FIELDS)):
        source = raw.get(group) or {}
        if not isinstance(source, dict):
            raise PackingListError(f"Invalid {group}.")
        out[group] = {key: _text(source, key, LIMITS["long_text"] if key == "address" else LIMITS["text"]) for key in fields}

    lines_raw, boxes_raw = raw.get("lines") or [], raw.get("boxes") or []
    if not isinstance(lines_raw, list) or not isinstance(boxes_raw, list):
        raise PackingListError("Invalid packing list.")
    if len(lines_raw) > LIMITS["lines"] or len(boxes_raw) > LIMITS["boxes"]:
        raise PackingListError(f"Too many lines or boxes (maximum {LIMITS['lines']} lines / {LIMITS['boxes']} boxes).")

    lines, line_ids = [], set()
    for line in lines_raw:
        if not isinstance(line, dict) or not isinstance(line.get("id"), str) or not _ID.match(line["id"]) \
                or line["id"] in line_ids:
            raise PackingListError("Invalid or duplicate line ID.")
        line_ids.add(line["id"])
        quantity = line.get("quantity", 0)
        if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or not math.isfinite(quantity) or quantity < 0:
            raise PackingListError("Line quantities must be zero or positive numbers.")
        product_id = line.get("product_id")
        if product_id is not None and (isinstance(product_id, bool) or not isinstance(product_id, int)):
            raise PackingListError("Invalid product reference.")
        lines.append({
            "id": line["id"], "product_id": product_id,
            "code": _text(line, "code", LIMITS["text"]),
            "description": _text(line, "description", LIMITS["long_text"]),
            "ean": _text(line, "ean", LIMITS["text"]),
            "quantity": int(quantity) if _whole(quantity) else quantity,
            "unit_weight_kg": _number_or_none(line.get("unit_weight_kg"), allow_zero=False),
            "dims_cm": _dims(line.get("dims_cm")),
        })

    boxes, box_ids = [], set()
    for box in boxes_raw:
        if not isinstance(box, dict) or not isinstance(box.get("id"), str) or not _ID.match(box["id"]) \
                or box["id"] in box_ids:
            raise PackingListError("Invalid or duplicate box ID.")
        box_ids.add(box["id"])
        type_id = box.get("box_type_id")
        if type_id is not None and (isinstance(type_id, bool) or not isinstance(type_id, int)):
            raise PackingListError("Invalid box type.")
        allocations_raw = box.get("allocations") or {}
        if not isinstance(allocations_raw, dict):
            raise PackingListError("Invalid box allocations.")
        allocations: dict[str, int] = {}
        for line_id, quantity in allocations_raw.items():
            if line_id not in line_ids:
                raise PackingListError("A box references a line that does not exist.")
            if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or not _whole(quantity) or quantity < 0:
                raise PackingListError("Box allocations must be whole numbers, zero or more.")
            allocations[line_id] = int(quantity)
        boxes.append({
            "id": box["id"],
            "label": _text(box, "label", LIMITS["text"]),
            "box_type_id": type_id,
            "box_code": _text(box, "box_code", LIMITS["text"]),
            "dims_cm": _dims(box.get("dims_cm")),
            "tare_kg": _number_or_none(box.get("tare_kg")),
            "packing_material_kg": _number_or_none(box.get("packing_material_kg")) or 0.0,
            "measured_gross_kg": _number_or_none(box.get("measured_gross_kg"), allow_zero=False),
            "allocations": allocations,
        })
    out["lines"], out["boxes"] = lines, boxes
    return out


# --------------------------------------------------------------------------- calculation


def _capacity_share(box: dict[str, Any], lines: dict[str, dict[str, Any]], context: dict[str, Any]) -> float:
    """Share of the box's workbook "what fits" capacity used (above 1 = over capacity)."""
    caps = (context.get("box_capacities") or {}).get(box.get("box_type_id")) or {}
    if not caps:
        return 0.0
    products = context.get("products") or {}
    share = 0.0
    for line_id, quantity in box["allocations"].items():
        product = products.get(lines[line_id].get("product_id")) or {}
        cap = caps.get(product.get("sku") or "") or caps.get(product.get("family") or "")
        if cap:
            share += quantity / cap
    return share


def box_stats(box: dict[str, Any], lines: dict[str, dict[str, Any]], context: dict[str, Any] | None = None) -> dict[str, Any]:
    contents = [(lines[line_id], qty) for line_id, qty in box["allocations"].items() if qty > 0 and line_id in lines]
    quantity = sum(qty for _, qty in contents)
    weights_known = all(_positive(line["unit_weight_kg"]) for line, _ in contents)
    net = sum(line["unit_weight_kg"] * qty for line, qty in contents) if weights_known else None
    estimated = (net + box["tare_kg"] + box["packing_material_kg"]
                 if net is not None and _non_negative(box["tare_kg"]) else None)
    measured = box["measured_gross_kg"]
    dims = box["dims_cm"]
    volume = dims[0] * dims[1] * dims[2] / 1_000_000 if all(_positive(v) for v in dims) else None

    warnings: list[str] = []
    if any(not all(_positive(v) for v in line["dims_cm"]) for line, _ in contents):
        warnings.append("Some product dimensions are missing. Check physical fit manually.")
    known = [(line, qty) for line, qty in contents if all(_positive(v) for v in line["dims_cm"])]
    if volume is not None:
        products_volume = sum(math.prod(line["dims_cm"]) * qty / 1_000_000 for line, qty in known)
        if products_volume > volume + EPS:
            warnings.append("The products' volume exceeds the box volume.")
        inside = sorted(dims)
        if any(any(a > b for a, b in zip(sorted(line["dims_cm"]), inside)) for line, _ in known):
            warnings.append("At least one product is larger than this box in every orientation.")
    if _capacity_share(box, lines, context or {}) > 1 + EPS:
        warnings.append("The contents exceed this box type's reference capacity.")
    if measured is not None and net is not None and measured < net + (box["tare_kg"] or 0) - EPS:
        warnings.append("Measured gross is below products plus empty box. Recheck the weights.")

    return {
        "id": box["id"], "quantity": quantity, "net_kg": net, "estimated_gross_kg": estimated,
        "gross_kg": measured if measured is not None else estimated, "measured": measured is not None,
        "volume_m3": volume, "warnings": warnings,
    }


def compute(draft: dict[str, Any], context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Per-box weights, totals, remaining units per line, blocking errors and warnings."""
    lines = {line["id"]: line for line in draft["lines"]}
    boxes = draft["boxes"]
    allocated = {line_id: sum(box["allocations"].get(line_id, 0) for box in boxes) for line_id in lines}
    remaining = {line_id: line["quantity"] - allocated[line_id] for line_id, line in lines.items()}
    stats = [box_stats(box, lines, context) for box in boxes]

    errors: list[str] = []
    if not draft["invoice_number"].strip():
        errors.append("Enter the invoice number.")
    if not draft["invoice_date"].strip():
        errors.append("Enter the invoice date.")
    if not draft["consignee"]["name"].strip():
        errors.append("Enter the consignee.")
    if not lines:
        errors.append("Add at least one invoice line.")
    for line in draft["lines"]:
        name = line["code"] or line["description"] or "Line"
        if not _whole(line["quantity"]) or line["quantity"] <= 0:
            errors.append(f"{name}: the invoice quantity must be a positive whole number.")
        if not line["description"].strip():
            errors.append(f"{name}: enter a description.")
        if not _positive(line["unit_weight_kg"]):
            errors.append(f"{name}: enter the unit weight.")
        if remaining[line["id"]] > 0:
            errors.append(f"{name}: {remaining[line['id']]:g} unassigned.")
        elif remaining[line["id"]] < 0:
            errors.append(f"{name}: over-allocated by {-remaining[line['id']]:g}.")
    if not boxes:
        errors.append("Add at least one box.")
    labels: set[str] = set()
    for box, stat in zip(boxes, stats):
        label = box["label"].strip()
        if not label or label.lower() in labels:
            errors.append("Each box needs a unique, non-empty label.")
        labels.add(label.lower())
        name = label or "Box"
        if not all(_positive(v) for v in box["dims_cm"]) or not _non_negative(box["tare_kg"]):
            errors.append(f"{name}: choose a box type or enter its dimensions and empty weight.")
        if not stat["quantity"]:
            errors.append(f"{name}: the box has no contents.")

    def total(key: str) -> float | None:
        values = [stat[key] for stat in stats]
        return None if any(v is None for v in values) else sum(values)

    warnings = [f"{box['label'] or 'Box'}: {w}" for box, stat in zip(boxes, stats) for w in stat["warnings"]]
    return {
        "boxes": stats,
        "remaining": remaining,
        "totals": {
            "boxes": len(boxes),
            "invoice_units": sum(line["quantity"] for line in draft["lines"]),
            "assigned_units": sum(stat["quantity"] for stat in stats),
            "unassigned_units": sum(max(0, v) for v in remaining.values()),
            "net_kg": total("net_kg"), "gross_kg": total("gross_kg"), "volume_m3": total("volume_m3"),
        },
        "errors": list(dict.fromkeys(errors)),
        "warnings": warnings,
    }


# --------------------------------------------------------------------------- document


def to_shipment(draft: dict[str, Any], order: dict[str, Any], *, final: bool,
                context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Shape ``shipping_docs.render_packing_list_pdf`` prints, built from an edited draft."""
    result = compute(draft, context)
    lines = {line["id"]: line for line in draft["lines"]}
    total_boxes = len(draft["boxes"])
    boxes = []
    for index, (box, stat) in enumerate(zip(draft["boxes"], result["boxes"])):
        contents = []
        for line_id, qty in box["allocations"].items():
            if qty <= 0 or line_id not in lines:
                continue
            line = lines[line_id]
            weight = line["unit_weight_kg"]
            description = line["description"] + (f"\nEAN {line['ean']}" if line["ean"] else "")
            contents.append({"sku": str(line["product_id"] or line_id), "code": line["code"],
                             "description": description, "quantity": qty,
                             "net_weight_kg": round(weight * qty, 3) if _positive(weight) else None})
        boxes.append({
            "sequence": index + 1, "label": box["label"],
            "box_code": box["box_code"] or "Custom", "box_name": box["box_code"] or "Custom",
            "dimensions_cm": [v or 0 for v in box["dims_cm"]],
            "volume_m3": stat["volume_m3"],
            "net_weight_kg": stat["net_kg"], "gross_weight_kg": stat["gross_kg"],
            "measured": stat["measured"], "tare_kg": box["tare_kg"],
            "packing_material_kg": box["packing_material_kg"],
            "lines": contents, "placements": [], "warnings": stat["warnings"],
        })
    totals = result["totals"]
    exporter = {**DEFAULT_EXPORTER, **draft["exporter"], "country_of_origin": draft["origin_country"],
                "packing_info": draft["packing_info"], "signatory_name": draft["signatory_name"],
                "signatory_title": draft["signatory_title"], "signatory_email": draft["signatory_email"]}
    return {
        "order_number": order.get("order_number") or "",
        "order_date": format_date(order.get("order_date")),
        "invoice_number": draft["invoice_number"],
        "invoice_date": format_date(draft["invoice_date"]),
        "reference": draft["reference"],
        "client": order.get("client") or "",
        "exporter": exporter,
        "consignee": draft["consignee"],
        "destination": draft["destination_country"],
        "dispatch": draft["dispatch"],
        "additional_info": draft["additional_info"],
        "boxes": boxes,
        "products": {},
        "draft": not final,
        "outstanding": result["errors"],
        "totals": {"boxes": total_boxes, "units": totals["assigned_units"], "net_weight_kg": totals["net_kg"],
                   "gross_weight_kg": totals["gross_kg"], "volume_m3": totals["volume_m3"]},
        "guide": False,
    }
