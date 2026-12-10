"""Editable packing list of an order: load, save (draft or final), reset to the plan and preview."""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from . import packing_list
from .auth import User, current_user
from .database import Database, connect, now_iso
from .shipping_docs import render_packing_list_pdf

router = APIRouter()


class PackingListSavePayload(BaseModel):
    draft: dict[str, Any]
    # The user's statement that boxes, contents and weights were checked: saves it as final.
    final: bool = False
    # Revision the edits started from (None: first save). A different saved revision means
    # someone else saved in between, so the save is refused instead of overwriting their work.
    revision: int | None = None


class PackingListPreviewPayload(BaseModel):
    draft: dict[str, Any]
    final: bool = False


def _context(db: Database, draft: dict[str, Any]) -> dict[str, Any]:
    """Box type capacities and product SKU / capacity family, for the capacity warning."""
    capacities = {}
    for row in db.execute("SELECT id, capacities FROM box_types").fetchall():
        try:
            caps = json.loads(row["capacities"] or "{}")
        except ValueError:
            caps = {}
        if caps:
            capacities[row["id"]] = caps
    ids = sorted({line["product_id"] for line in draft["lines"] if line["product_id"] is not None})
    products = {}
    if ids:
        rows = db.execute(f"SELECT id, sku, capacity_family FROM products WHERE id IN ({', '.join('?' * len(ids))})",
                          tuple(ids)).fetchall()
        products = {row["id"]: {"sku": row["sku"], "family": row["capacity_family"]} for row in rows}
    return {"box_capacities": capacities, "products": products}


def _order(order_id: int) -> dict[str, Any]:
    from .main import get_order  # local import: main registers this router

    return get_order(order_id)


def _plan_draft(order: dict[str, Any]) -> dict[str, Any]:
    from .main import shipping_parties  # local import: main registers this router

    ids = [item["product_id"] for item in order["items"] if item.get("product_id") is not None]
    eans: dict[int, str] = {}
    if ids:
        with connect() as db:
            rows = db.execute(f"SELECT id, ean FROM products WHERE id IN ({', '.join('?' * len(ids))})",
                              tuple(ids)).fetchall()
        eans = {row["id"]: row["ean"] or "" for row in rows}
    return packing_list.from_plan(order, eans=eans, **shipping_parties(order))


def _saved(db: Database, order_id: int):
    return db.execute("SELECT draft_json, revision, finalized_at, updated_by, updated_at FROM packing_lists "
                      "WHERE order_id = ?", (order_id,)).fetchone()


def _user_email(user: Any) -> str:
    return user.email if isinstance(user, User) else ""


def _state(order: dict[str, Any], user: Any = None) -> dict[str, Any]:
    with connect() as db:
        saved = _saved(db, order["id"])
    draft = packing_list.normalize_draft(json.loads(saved["draft_json"])) if saved else _plan_draft(order)
    if not draft["signatory_email"].strip():
        draft["signatory_email"] = _user_email(user)
    with connect() as db:
        context = _context(db, draft)
    result = packing_list.compute(draft, context)
    return {
        "saved": bool(saved),
        "final": bool(saved and saved["finalized_at"]),
        "revision": saved["revision"] if saved else None,
        "updated_at": saved["updated_at"] if saved else None,
        "updated_by": saved["updated_by"] if saved else None,
        "plan_complete": bool(order.get("plan") and order["plan"]["result"].get("status") == "complete"),
        "draft": draft,
        "context": {"box_capacities": {str(k): v for k, v in context["box_capacities"].items()},
                    "products": {str(k): v for k, v in context["products"].items()}},
        **result,
    }


def _clean(raw: dict[str, Any]) -> dict[str, Any]:
    try:
        return packing_list.normalize_draft(raw)
    except packing_list.PackingListError as exc:
        raise HTTPException(422, str(exc)) from exc


def saved_list_shipment(order_id: int, user: Any = None) -> dict[str, Any] | None:
    """The saved list in the shape the packing list PDF prints (None when nothing was saved)."""
    with connect() as db:
        saved = _saved(db, order_id)
        if not saved:
            return None
        draft = packing_list.normalize_draft(json.loads(saved["draft_json"]))
        context = _context(db, draft)
    if not draft["signatory_email"].strip():
        draft["signatory_email"] = _user_email(user)
    order = _order(order_id)
    final = bool(saved["finalized_at"]) and not packing_list.compute(draft, context)["errors"]
    return packing_list.to_shipment(draft, order, final=final, context=context)


@router.get("/api/orders/{order_id}/packing-list")
def get_packing_list(order_id: int, user: User | None = Depends(current_user)) -> dict[str, Any]:
    return _state(_order(order_id), user)


@router.put("/api/orders/{order_id}/packing-list")
def save_packing_list(order_id: int, payload: PackingListSavePayload,
                      user: User | None = Depends(current_user)) -> dict[str, Any]:
    order = _order(order_id)
    draft = _clean(payload.draft)
    with connect() as db:
        if payload.final:
            errors = packing_list.compute(draft, _context(db, draft))["errors"]
            if errors:
                raise HTTPException(422, " ".join(errors))
        saved = _saved(db, order_id)
        current = saved["revision"] if saved else None
        if payload.revision != current:
            raise HTTPException(409, "Someone else saved this packing list in the meantime. "
                                     "Reload it to see their changes before saving again.")
        stamp = now_iso()
        who = (user.full_name or user.email) if isinstance(user, User) else ""
        db.execute(
            """INSERT INTO packing_lists (order_id, draft_json, revision, finalized_at, updated_by, created_at, updated_at)
               VALUES (?, ?, 1, ?, ?, ?, ?)
               ON CONFLICT (order_id) DO UPDATE SET draft_json = excluded.draft_json,
                   revision = packing_lists.revision + 1, finalized_at = excluded.finalized_at,
                   updated_by = excluded.updated_by, updated_at = excluded.updated_at""",
            (order_id, json.dumps(draft), stamp if payload.final else None, who, stamp, stamp),
        )
        if payload.final:
            # The Export sheet's "PL" check, and its invoice number when it was still blank.
            db.execute("UPDATE shipments SET doc_pl = 1, updated_at = ? WHERE order_id = ? AND doc_pl IS NOT NULL",
                       (stamp, order_id))
            db.execute("UPDATE shipments SET invoice_number = ?, updated_at = ? "
                       "WHERE order_id = ? AND trim(invoice_number) = ''", (draft["invoice_number"], stamp, order_id))
    return _state(order, user)


@router.delete("/api/orders/{order_id}/packing-list")
def reset_packing_list(order_id: int, user: User | None = Depends(current_user)) -> dict[str, Any]:
    """Discard the saved list: the order goes back to the draft built from its latest plan."""
    order = _order(order_id)
    with connect() as db:
        db.execute("DELETE FROM packing_lists WHERE order_id = ?", (order_id,))
    return _state(order, user)


@router.post("/api/orders/{order_id}/packing-list/preview.pdf")
def preview_packing_list(order_id: int, payload: PackingListPreviewPayload) -> Response:
    """Render the unsaved draft for the editor's viewer. Nothing is stored. It looks final only
    when the list has no blocking issues and the user ticked the review; otherwise it is a DRAFT."""
    order = _order(order_id)
    draft = _clean(payload.draft)
    with connect() as db:
        context = _context(db, draft)
    final = payload.final and not packing_list.compute(draft, context)["errors"]
    content = render_packing_list_pdf(packing_list.to_shipment(draft, order, final=final, context=context))
    return Response(content=content, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="packing-list-preview.pdf"',
                             "Cache-Control": "no-store"})


# --------------------------------------------------------------------------- signatories

# Choices for the packing list's "Authorized signatory" and "Title" fields, shared by everyone.
SIGNATORY_KINDS = {"names": "packing_list_signatory_names", "titles": "packing_list_signatory_titles"}
SIGNATORY_LIMIT = 100


class SignatoryOptionPayload(BaseModel):
    kind: str
    value: str


def _signatory_list(db: Database, kind: str) -> list[str]:
    row = db.execute("SELECT value FROM app_settings WHERE key = ?", (SIGNATORY_KINDS[kind],)).fetchone()
    try:
        values = json.loads(row["value"]) if row else []
    except ValueError:
        values = []
    return [v for v in values if isinstance(v, str)]


def _signatory_options(db: Database) -> dict[str, list[str]]:
    return {kind: _signatory_list(db, kind) for kind in SIGNATORY_KINDS}


@router.get("/api/settings/signatories")
def get_signatories() -> dict[str, list[str]]:
    with connect() as db:
        return _signatory_options(db)


@router.post("/api/settings/signatories")
def add_signatory_option(payload: SignatoryOptionPayload) -> dict[str, list[str]]:
    """Add an authorized person ("names") or a job title ("titles"); duplicates are ignored."""
    if payload.kind not in SIGNATORY_KINDS:
        raise HTTPException(422, "Choose names or titles.")
    value = " ".join(payload.value.split())
    if not value or len(value) > packing_list.LIMITS["text"]:
        raise HTTPException(422, f"Enter a value of 1 to {packing_list.LIMITS['text']} characters.")
    with connect() as db:
        values = _signatory_list(db, payload.kind)
        if value.lower() not in {v.lower() for v in values}:
            if len(values) >= SIGNATORY_LIMIT:
                raise HTTPException(422, f"At most {SIGNATORY_LIMIT} options.")
            values = sorted([*values, value], key=str.lower)
            db.execute("INSERT INTO app_settings (key, value) VALUES (?, ?) "
                       "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                       (SIGNATORY_KINDS[payload.kind], json.dumps(values)))
        return _signatory_options(db)
