"""Shipment checklist (warehouse board): pack each finished order and hand it to the carrier.

Every shipment is a package on the board. Save & Finish adds the order's shipment (see
``shipments_routes.ensure_order_shipment``), so a finished PO shows up here as "to pack".
Lifecycle: to_pack -> packed -> picked_up, with a pickup day and slot assigned on the way.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from . import email_notify, slack_events
from .auth import User, current_user
from .database import Database, connect, latest_plan, now_iso
from .dhl_pricing import load_tariff
from .shipments_routes import sync_order_status

router = APIRouter()

PACK_STATUSES = ("to_pack", "packed", "picked_up")
SLOTS = ("morning", "afternoon")
# Picked-up shipments stay in the response this long, so the board can count today's pickups and undo one.
PICKED_UP_WINDOW = timedelta(days=7)

_SELECT = """SELECT s.id, s.order_id, s.po, s.client, s.destination, s.tracking_number, s.forwarder,
                    s.pack_status, s.pickup_date, s.pickup_slot, s.picked_up_at, o.order_number,
                    o.priority
               FROM shipments s LEFT JOIN orders o ON o.id = s.order_id"""


def _order_contents(db: Database, order_ids: list[int]) -> dict[int, dict[str, Any]]:
    """Units and boxes per order, from its latest packing plan (falling back to the PO quantities)."""
    if not order_ids:
        return {}
    marks = ", ".join("?" for _ in order_ids)
    contents: dict[int, dict[str, Any]] = {
        row["order_id"]: {"items": int(row["units"] or 0), "boxes": []}
        for row in db.execute(
            f"SELECT order_id, SUM(quantity) AS units FROM order_items WHERE order_id IN ({marks}) GROUP BY order_id",
            tuple(order_ids)).fetchall()
    }
    plans = db.execute(
        f"""SELECT p.order_id, p.result_json FROM packing_plans p
            WHERE p.order_id IN ({marks})
              AND p.id = (SELECT MAX(id) FROM packing_plans latest WHERE latest.order_id = p.order_id)""",
        tuple(order_ids)).fetchall()
    for plan in plans:
        try:
            result = json.loads(plan["result_json"])
        except (TypeError, ValueError):
            continue
        entry = contents.setdefault(plan["order_id"], {"items": 0, "boxes": []})
        entry["boxes"] = [str(box.get("box_code") or box.get("box_name") or "") for box in result.get("boxes", [])]
        if result.get("unit_count"):
            entry["items"] = int(result["unit_count"])
    return contents


def _public(row: Any, contents: dict[int, dict[str, Any]]) -> dict[str, Any]:
    package = contents.get(row["order_id"], {"items": 0, "boxes": []})
    return {
        "id": row["id"],
        "order_id": row["order_id"],
        "po": row["po"] or row["order_number"] or "",
        "tracking": row["tracking_number"] or "",
        "carrier": row["forwarder"] or "",
        "customer": row["client"] or "",
        "destination": row["destination"] or "",
        "items": package["items"],
        "boxes": package["boxes"],
        "status": row["pack_status"],
        "pickup_date": row["pickup_date"],
        "pickup_slot": row["pickup_slot"],
        "picked_up_at": row["picked_up_at"],
        # The order's packing priority; manual shipments (no order) count as medium.
        "priority": row["priority"] or "medium",
    }


def _fetch(db: Database, shipment_id: int) -> dict[str, Any]:
    row = db.execute(f"{_SELECT} WHERE s.id = ?", (shipment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Shipment not found.")
    return _public(row, _order_contents(db, [row["order_id"]] if row["order_id"] else []))


@router.get("/api/checklist")
def list_checklist() -> list[dict[str, Any]]:
    """Shipments still in the warehouse, plus those picked up in the last 7 days (the "Picked up" column)."""
    cutoff = (datetime.now(timezone.utc) - PICKED_UP_WINDOW).isoformat(timespec="seconds")
    with connect() as db:
        rows = db.execute(
            f"{_SELECT} WHERE s.pack_status <> 'picked_up' OR s.picked_up_at >= ? ORDER BY s.id",
            (cutoff,)).fetchall()
        contents = _order_contents(db, sorted({row["order_id"] for row in rows if row["order_id"]}))
        return [_public(row, contents) for row in rows]


@router.get("/api/checklist/{shipment_id}/items")
def checklist_items(shipment_id: int) -> dict[str, Any]:
    """The order lines of a package (product, quantity, unit weight), shown when its card is expanded."""
    with connect() as db:
        row = db.execute("SELECT order_id FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Shipment not found.")
        lines = [] if not row["order_id"] else [dict(item) for item in db.execute(
            """SELECT i.id, COALESCE(NULLIF(trim(i.description), ''), p.name, i.sku_raw) AS product,
                      i.quantity, p.weight_kg AS unit_weight_kg
               FROM order_items i LEFT JOIN products p ON p.id = i.product_id
               WHERE i.order_id = ? ORDER BY COALESCE(i.line_number, i.id), i.id""", (row["order_id"],)).fetchall()]
    return {"lines": lines, "units": sum(line["quantity"] for line in lines)}


class ChecklistAction(BaseModel):
    action: Literal["pack", "unpack", "assign_pickup", "pick_up", "undo_pick_up"]
    pickup_date: str | None = Field(default=None, max_length=10)
    pickup_slot: Literal["morning", "afternoon"] | None = None


# action -> (status it requires, status it leaves)
_TRANSITIONS = {
    "pack": ("to_pack", "packed"),
    "unpack": ("packed", "to_pack"),
    "pick_up": ("packed", "picked_up"),
    "undo_pick_up": ("picked_up", "packed"),
}
_REFUSED = {
    "pack": "Only a package that is still to pack can be marked packed.",
    "unpack": "Only a packed package can go back to packing.",
    "pick_up": "A package must be packed before the carrier picks it up.",
    "undo_pick_up": "This package has not been picked up.",
    "assign_pickup": "A package that was already picked up cannot be rescheduled.",
}


def _announce_packed(package: dict[str, Any], actor: str = "") -> None:
    """Post "packed, ready for pickup" to Slack through the outbox (background, retried):
    the click never waits for Slack, and a Slack failure never affects the package."""
    slack_events.package_packed(package, actor)


def _announce_picked_up(package: dict[str, Any], email: dict[str, Any] | None = None, actor: str = "") -> None:
    """Post "picked up, on its way" to Slack through the outbox (background, retried)."""
    slack_events.package_picked_up(package, email, actor)


def _sync_order_of(db: Database, shipment_id: int) -> None:
    row = db.execute("SELECT order_id FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
    if row is not None:
        sync_order_status(db, row["order_id"])


@router.patch("/api/checklist/{shipment_id}")
def update_checklist(shipment_id: int, payload: ChecklistAction, user: User | None = Depends(current_user)) -> dict[str, Any]:
    timestamp = now_iso()
    if payload.action == "assign_pickup":
        if not payload.pickup_date:
            raise HTTPException(422, "Choose a pickup day.")
        try:
            pickup_date = date.fromisoformat(payload.pickup_date).isoformat()
        except ValueError as exc:
            raise HTTPException(422, "Pickup day must be a valid date.") from exc
        sql = ("UPDATE shipments SET pickup_date = ?, pickup_slot = ?, updated_at = ? "
               "WHERE id = ? AND pack_status <> 'picked_up'")
        params: tuple[Any, ...] = (pickup_date, payload.pickup_slot, timestamp, shipment_id)
    else:
        required, target = _TRANSITIONS[payload.action]
        picked_up_at = timestamp if target == "picked_up" else None
        # packed_at feeds the Slack digests: set on pack, cleared on unpack, kept through pickup and its undo.
        packed_at = {"pack": "?", "unpack": "NULL"}.get(payload.action, "packed_at")
        # The status check sits in the WHERE clause, so two people acting at once cannot both win.
        sql = (f"UPDATE shipments SET pack_status = ?, picked_up_at = ?, packed_at = {packed_at}, updated_at = ? "
               "WHERE id = ? AND pack_status = ?")
        params = (target, picked_up_at, *((timestamp,) if payload.action == "pack" else ()),
                  timestamp, shipment_id, required)
    with connect() as db:
        if db.execute(sql, params).rowcount == 0:
            if not db.execute("SELECT 1 FROM shipments WHERE id = ?", (shipment_id,)).fetchone():
                raise HTTPException(404, "Shipment not found.")
            raise HTTPException(409, _REFUSED[payload.action])
        # The PO's status follows its package: ready to pack -> packed -> waiting for courier -> shipped.
        _sync_order_of(db, shipment_id)
        package = _fetch(db, shipment_id)
    if payload.action == "pack":
        # Only the request that really moved it to "packed" gets here (a repeat answers 409 above).
        _announce_packed(package, slack_events.actor_name(user))
    elif payload.action == "pick_up":
        _announce_picked_up(package, None, slack_events.actor_name(user))
    return package


# ---------- Pickup e-mail to the client ----------

def _country_name(code: str) -> str:
    for zone in load_tariff()["zones"]:
        if zone["code"] == code:
            return re.sub(r"\s*\(.*?\)", "", zone["name"]).strip() or code
    return code


def _client_email(db: Database, client: str) -> tuple[bool, str]:
    """(client found in Clients, its e-mail field), matched case-insensitively like the rest of the app."""
    row = db.execute("SELECT email FROM clients WHERE lower(trim(customer)) = lower(trim(?))", (client,)).fetchone()
    return (row is not None, (row["email"] or "").strip() if row else "")


def _shipment(db: Database, shipment_id: int) -> dict[str, Any]:
    row = db.execute(
        "SELECT s.*, o.order_number FROM shipments s LEFT JOIN orders o ON o.id = s.order_id WHERE s.id = ?",
        (shipment_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Shipment not found.")
    shipment = dict(row)
    shipment["po"] = shipment["po"] or shipment["order_number"] or ""
    shipment["destination_name"] = _country_name(shipment["destination"]) if shipment["destination"] else ""
    return shipment


def _catalog_photos(db: Database) -> dict[str, bytes]:
    """Catalog photos (product_images) keyed by product id, SKU and lower-case name, for matching shipment lines."""
    photos: dict[str, bytes] = {}
    rows = db.execute(
        "SELECT p.id, p.sku, p.name, pi.content FROM product_images pi JOIN products p ON p.id = pi.product_id").fetchall()
    for row in rows:
        content = bytes(row["content"])
        photos[str(row["id"])] = content
        photos.setdefault(row["sku"], content)
        photos.setdefault((row["name"] or "").strip().lower(), content)
    return photos


def _email_data(db: Database, shipment: dict[str, Any], note: str = "") -> email_notify.PickupEmailData:
    """Everything the pickup e-mail shows: summary, products with quantities and photos, box count."""
    products: list[email_notify.ShipmentProduct] = []
    box_count = 0
    if shipment["order_id"]:
        plan = latest_plan(db, shipment["order_id"])
        result = plan["result"] if plan else None
        items = [dict(row) for row in db.execute(
            """SELECT i.quantity, i.description, i.product_id, p.sku, p.name AS product_name
               FROM order_items i LEFT JOIN products p ON p.id = i.product_id
               WHERE i.order_id = ? ORDER BY COALESCE(i.line_number, i.id), i.id""", (shipment["order_id"],)).fetchall()]
        products = email_notify.products_from_plan(result, items, _catalog_photos(db))
        box_count = email_notify.box_count_from_plan(result)
    return email_notify.PickupEmailData(
        customer=shipment["client"], po=shipment["po"], courier=shipment["forwarder"], tracking=shipment["tracking_number"],
        picked_up_on=email_notify.pickup_date_label(shipment["picked_up_at"]), box_count=box_count,
        products=products, note=note[:2000],
    )


def _packing_list(db: Database, order_id: int | None) -> email_notify.Attachment | None:
    """The PDF saved by Save & Finish, which doubles as the packing list for the client."""
    if not order_id:
        return None
    row = db.execute(
        "SELECT filename, pdf_content FROM analysis_reports WHERE order_id = ? ORDER BY id DESC LIMIT 1",
        (order_id,)).fetchone()
    if row is None:
        return None
    return email_notify.Attachment(row["filename"], bytes(row["pdf_content"]), "application/pdf")


@router.get("/api/checklist/{shipment_id}/pickup-email")
def pickup_email_draft(shipment_id: int) -> dict[str, Any]:
    """What the pickup dialog shows: recipients from Clients, subject, preview and what can be attached."""
    with connect() as db:
        shipment = _shipment(db, shipment_id)
        client_found, email = _client_email(db, shipment["client"])
        data = _email_data(db, shipment)
        packing_list = _packing_list(db, shipment["order_id"])
    preview = email_notify.build_pickup_email(data, preview=True)
    return {
        "configured": email_notify.smtp_config() is not None,
        "sender": email_notify.sender_address(),
        "client": shipment["client"],
        "client_found": client_found,
        "to": email_notify.split_recipients(email),
        "subject": email_notify.default_subject(shipment["po"]),
        "headline": email_notify.HEADLINE,
        "preview": preview["text"],
        "preview_html": preview["html"],
        "packing_list": {"filename": packing_list.filename} if packing_list else None,
        "email_sent_at": shipment["email_client_sent_at"],
        "limits": {"max_files": email_notify.MAX_ATTACHMENTS, "max_bytes": email_notify.MAX_ATTACHMENT_BYTES,
                   "extensions": sorted(email_notify.ATTACHMENT_TYPES)},
    }


def _read_uploads(files: list[UploadFile]) -> list[email_notify.Attachment]:
    attachments = []
    for upload in files or []:
        if not upload.filename:
            continue
        # Read a little past the limit only, so a huge upload is refused without loading it all.
        content = upload.file.read(email_notify.MAX_ATTACHMENT_BYTES + 1)
        name = upload.filename.replace("\\", "/").rsplit("/", 1)[-1]
        attachments.append(email_notify.Attachment(name, content, email_notify.content_type_for(name)))
    return attachments


def _prepare_email(db: Database, shipment: dict[str, Any], to: str, subject: str, note: str,
                   attach_packing_list: bool, uploads: list[email_notify.Attachment]) -> dict[str, Any]:
    """Validate everything before anything changes; a 422 explains what to fix."""
    if email_notify.smtp_config() is None:
        raise HTTPException(422, "E-mail is not configured on the server. Confirm the pickup without e-mail.")
    recipients = email_notify.split_recipients(to)
    if not recipients:
        raise HTTPException(422, "Add at least one recipient e-mail address.")
    if bad := email_notify.invalid_recipients(recipients):
        raise HTTPException(422, f"Not a valid e-mail address: {', '.join(bad)}.")
    attachments = list(uploads)
    if attach_packing_list:
        packing_list = _packing_list(db, shipment["order_id"])
        if packing_list is None:
            raise HTTPException(422, "This order has no saved packing list to attach.")
        attachments.insert(0, packing_list)
    if problem := email_notify.attachment_problem(attachments):
        raise HTTPException(422, problem)
    return {
        "recipients": recipients,
        "subject": subject.strip()[:200] or email_notify.default_subject(shipment["po"]),
        # Built before the pickup is saved: without picked_up_at the date shown is today.
        "bodies": email_notify.build_pickup_email(_email_data(db, shipment, note)),
        "attachments": attachments,
    }


def _send_and_record(shipment_id: int, email: dict[str, Any]) -> dict[str, Any]:
    status, error = email_notify.send_pickup_email(email["recipients"], email["subject"], email["bodies"], email["attachments"])
    if status == "sent":
        timestamp = now_iso()
        with connect() as db:
            # The Export sheet's "Email client" check is the same fact: tick it.
            db.execute("UPDATE shipments SET email_client_sent = 1, email_client_sent_at = ?, updated_at = ? WHERE id = ?",
                       (timestamp, timestamp, shipment_id))
    return {"status": status, "error": error, "recipients": email["recipients"]}


@router.post("/api/checklist/{shipment_id}/pickup")
def confirm_pickup(
    shipment_id: int,
    send_email: bool = Form(True),
    to: str = Form("", max_length=1000),
    subject: str = Form("", max_length=300),
    note: str = Form("", max_length=4000),
    attach_packing_list: bool = Form(False),
    files: list[UploadFile] = File(default=[]),
    user: User | None = Depends(current_user),
) -> dict[str, Any]:
    """Record the pickup and, optionally, e-mail the client. A failed e-mail never undoes the pickup."""
    uploads = _read_uploads(files) if send_email else []
    with connect() as db:
        shipment = _shipment(db, shipment_id)
        email = _prepare_email(db, shipment, to, subject, note, attach_packing_list, uploads) if send_email else None
        timestamp = now_iso()
        updated = db.execute(
            "UPDATE shipments SET pack_status = 'picked_up', picked_up_at = ?, updated_at = ? "
            "WHERE id = ? AND pack_status = 'packed'", (timestamp, timestamp, shipment_id)).rowcount
        if updated == 0:
            raise HTTPException(409, _REFUSED["pick_up"])
        _sync_order_of(db, shipment_id)  # the PO is now Shipped, with or without the e-mail
    # The pickup is committed before talking to the mail server, so a slow or failing send cannot undo it.
    result = _send_and_record(shipment_id, email) if email else {"status": "skipped", "error": None, "recipients": []}
    with connect() as db:
        package = _fetch(db, shipment_id)
    _announce_picked_up(package, result, slack_events.actor_name(user))
    return {"package": package, "email": result}


@router.post("/api/checklist/{shipment_id}/pickup-email")
def resend_pickup_email(
    shipment_id: int,
    to: str = Form("", max_length=1000),
    subject: str = Form("", max_length=300),
    note: str = Form("", max_length=4000),
    attach_packing_list: bool = Form(False),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """Send (again) the pickup e-mail of a package that was already picked up."""
    uploads = _read_uploads(files)
    with connect() as db:
        shipment = _shipment(db, shipment_id)
        if shipment["pack_status"] != "picked_up":
            raise HTTPException(409, "Confirm the pickup first.")
        email = _prepare_email(db, shipment, to, subject, note, attach_packing_list, uploads)
    result = _send_and_record(shipment_id, email)
    with connect() as db:
        return {"package": _fetch(db, shipment_id), "email": result}
