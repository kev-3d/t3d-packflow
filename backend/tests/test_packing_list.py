"""Editable packing list: draft from the plan, validation, weights, saving and the PDF."""
import copy
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pypdf import PdfReader

from app import database
from app import packing_list as pl
from app.auth import User
from app.main import (OrderItemPayload, OrderReviewPayload, analyze_order, create_manual_order,
                      export_packing_list)
from app.packing_list_routes import (PackingListPreviewPayload, PackingListSavePayload, get_packing_list,
                                     preview_packing_list, reset_packing_list, save_packing_list)
from app.shipments_routes import ensure_order_shipment


def pdf_text(content: bytes) -> str:
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(content)).pages)


def line(id_="L1", quantity=10, weight=0.5, dims=(5, 5, 10), **extra):
    return {"id": id_, "product_id": None, "code": "SKU-1", "description": "Bed adhesive", "ean": "",
            "quantity": quantity, "unit_weight_kg": weight, "dims_cm": list(dims), **extra}


def box(id_="B1", allocations=None, dims=(30, 20, 20), tare=0.4, **extra):
    return {"id": id_, "label": f"Box {id_[1:]}", "box_type_id": None, "box_code": "S", "dims_cm": list(dims),
            "tare_kg": tare, "packing_material_kg": 0.1, "measured_gross_kg": None,
            "allocations": allocations if allocations is not None else {"L1": 10}, **extra}


def draft(**extra):
    base = pl.empty_draft()
    base.update({"invoice_number": "INV-1", "invoice_date": "2026-12-01",
                 "consignee": {**base["consignee"], "name": "Client GmbH"},
                 "lines": [line()], "boxes": [box()]})
    base.update(extra)
    return pl.normalize_draft(base)


class ComputeTests(unittest.TestCase):
    def test_complete_list_has_no_errors_and_estimates_gross(self):
        result = pl.compute(draft())
        self.assertEqual(result["errors"], [])
        stats = result["boxes"][0]
        self.assertAlmostEqual(stats["net_kg"], 5.0)
        self.assertAlmostEqual(stats["gross_kg"], 5.5)  # products + 0.4 tare + 0.1 packing
        self.assertFalse(stats["measured"])
        self.assertAlmostEqual(stats["volume_m3"], 0.012)
        self.assertEqual(result["totals"]["assigned_units"], 10)

    def test_measured_gross_takes_precedence(self):
        result = pl.compute(draft(boxes=[box(measured_gross_kg=6.2)]))
        self.assertEqual(result["boxes"][0]["gross_kg"], 6.2)
        self.assertTrue(result["boxes"][0]["measured"])

    def test_unassigned_and_over_allocated_units_block(self):
        under = pl.compute(draft(boxes=[box(allocations={"L1": 7})]))
        self.assertIn("SKU-1: 3 unassigned.", under["errors"])
        self.assertEqual(under["totals"]["unassigned_units"], 3)
        over = pl.compute(draft(boxes=[box("B1", {"L1": 7}), box("B2", {"L1": 5})]))
        self.assertIn("SKU-1: over-allocated by 2.", over["errors"])

    def test_missing_weight_dims_and_header_block(self):
        result = pl.compute(draft(invoice_number="", lines=[line(weight=None)], boxes=[box(tare=None)]))
        self.assertIn("Enter the invoice number.", result["errors"])
        self.assertIn("SKU-1: enter the unit weight.", result["errors"])
        self.assertTrue(any("empty weight" in e for e in result["errors"]))
        self.assertIsNone(result["boxes"][0]["net_kg"])
        self.assertIsNone(result["totals"]["gross_kg"])

    def test_duplicate_labels_and_empty_boxes_block(self):
        twin = box("B2", {})
        twin["label"] = "Box 1"
        result = pl.compute(draft(boxes=[box(), twin]))
        self.assertIn("Each box needs a unique, non-empty label.", result["errors"])
        self.assertIn("Box 1: the box has no contents.", result["errors"])

    def test_fit_warnings_do_not_block(self):
        result = pl.compute(draft(lines=[line(dims=(50, 5, 5))], boxes=[box(dims=(30, 20, 20))]))
        self.assertEqual(result["errors"], [])
        self.assertTrue(any("larger than this box" in w for w in result["warnings"]))
        low = pl.compute(draft(boxes=[box(measured_gross_kg=1.0)]))
        self.assertTrue(any("Measured gross is below" in w for w in low["warnings"]))

    def test_capacity_warning_uses_the_box_type_reference(self):
        with_type = draft(lines=[line(product_id=7)], boxes=[box(box_type_id=3)])
        context = {"box_capacities": {3: {"b50": 8}}, "products": {7: {"sku": "X", "family": "b50"}}}
        self.assertTrue(any("reference capacity" in w for w in pl.compute(with_type, context)["warnings"]))

    def test_normalize_rejects_bad_structure(self):
        for bad in ({"boxes": [box(allocations={"L9": 1})], "lines": [line()]},
                    {"lines": [line(), line()]},
                    {"lines": [line()], "boxes": [box(allocations={"L1": 1.5})]},
                    {"lines": [line(weight=-1)]}):
            raw = copy.deepcopy(pl.empty_draft())
            raw.update(bad)
            with self.assertRaises(pl.PackingListError):
                pl.normalize_draft(raw)


class PlanDraftTests(unittest.TestCase):
    def test_plan_boxes_become_allocations(self):
        order = {"order_number": "PO-9", "order_date": "2026-11-10", "client": "Acme", "delivery_address": "Road 1",
                 "items": [{"product_id": 4, "sku": "SKU-4", "sku_raw": "", "description": "Glue", "quantity": 5,
                            "weight_kg": 0.2, "length_cm": 4, "width_cm": 4, "height_cm": 9},
                           {"product_id": 4, "sku": "SKU-4", "sku_raw": "", "description": "Glue (2)", "quantity": 3,
                            "weight_kg": 0.2, "length_cm": 4, "width_cm": 4, "height_cm": 9}],
                 "plan": {"result": {"boxes": [
                     {"box_type_id": 1, "box_code": "S", "dimensions_cm": [20, 20, 20], "empty_weight_kg": 0.3,
                      "items": [{"sku": "4", "quantity": 6}]},
                     {"box_type_id": 1, "box_code": "S", "dimensions_cm": [20, 20, 20], "empty_weight_kg": 0.3,
                      "items": [{"sku": "4", "quantity": 2}]}]}}}
        made = pl.from_plan(order, eans={4: "1234567890123"})
        self.assertEqual([b["allocations"] for b in made["boxes"]], [{"L1": 5, "L2": 1}, {"L2": 2}])
        self.assertEqual(made["lines"][0]["ean"], "1234567890123")
        self.assertEqual(made["reference"], "PO-9")
        self.assertEqual(made["consignee"]["name"], "Acme")
        result = pl.compute(pl.normalize_draft({**made, "invoice_number": "INV"}))
        self.assertEqual(result["errors"], [])


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.path_patch = patch.object(database, "DB_PATH", Path(self.folder.name) / "pl.db")
        self.path_patch.start()
        database.init_db()
        order = create_manual_order(OrderReviewPayload(
            order_number="QA-EPL-1", client="Synthetic GmbH", order_date="2026-11-10",
            delivery_address="Sinterstraße 9\n44795 Bochum\nGermany",
            items=[OrderItemPayload(description="Guantes de nitrilo · caja", quantity=3, unit_price=10)]))
        analyze_order(order["id"])
        self.order_id = order["id"]

    def tearDown(self):
        self.path_patch.stop()
        self.folder.cleanup()

    def test_unsaved_list_comes_from_the_plan(self):
        state = get_packing_list(self.order_id)
        self.assertFalse(state["saved"])
        self.assertEqual(state["totals"]["unassigned_units"], 0)
        # Only the hand-typed header is missing.
        self.assertEqual(state["errors"], ["Enter the invoice number."])

    def test_save_final_and_revision_guard(self):
        state = get_packing_list(self.order_id)
        with self.assertRaises(HTTPException) as blocked:
            save_packing_list(self.order_id, PackingListSavePayload(draft=state["draft"], final=True), None)
        self.assertEqual(blocked.exception.status_code, 422)

        saved = save_packing_list(self.order_id, PackingListSavePayload(draft=state["draft"]), None)
        self.assertEqual((saved["saved"], saved["final"], saved["revision"]), (True, False, 1))
        with self.assertRaises(HTTPException) as stale:
            save_packing_list(self.order_id, PackingListSavePayload(draft=state["draft"], revision=None), None)
        self.assertEqual(stale.exception.status_code, 409)

        with database.connect() as db:
            ensure_order_shipment(db, self.order_id)
        ready = {**saved["draft"], "invoice_number": "INV-77"}
        final = save_packing_list(self.order_id, PackingListSavePayload(draft=ready, final=True, revision=1), None)
        self.assertEqual((final["final"], final["revision"]), (True, 2))
        with database.connect() as db:
            shipment = db.execute("SELECT doc_pl, invoice_number FROM shipments WHERE order_id = ?",
                                  (self.order_id,)).fetchone()
        self.assertEqual((shipment["doc_pl"], shipment["invoice_number"]), (1, "INV-77"))

        text = pdf_text(export_packing_list(self.order_id).body)
        self.assertIn("INV-77", text)
        self.assertNotIn("DRAFT", text)
        self.assertIn("estimated", text)

        reset = reset_packing_list(self.order_id)
        self.assertFalse(reset["saved"])

    def test_email_defaults_to_the_signed_in_user_and_prints_instead_of_signature(self):
        user = User(id=1, email="packer@example.com", full_name="Packer", role="user")
        state = get_packing_list(self.order_id, user)
        self.assertEqual(state["draft"]["signatory_email"], "packer@example.com")
        edited = {**state["draft"], "invoice_number": "INV-9", "signatory_email": "shipping@example.com"}
        save_packing_list(self.order_id, PackingListSavePayload(draft=edited), user)
        self.assertEqual(get_packing_list(self.order_id, user)["draft"]["signatory_email"], "shipping@example.com")
        text = pdf_text(export_packing_list(self.order_id, user).body)
        self.assertIn("Email", text)
        self.assertIn("shipping@example.com", text)
        self.assertNotIn("Signature", text)
        self.assertNotIn("Weights are based", text)
        # Type of package shows the carton size only, not its catalog code.
        box_code = state["draft"]["boxes"][0]["box_code"]
        self.assertNotIn(box_code, text)

    def test_fit_review_only_in_the_draft(self):
        from app.shipping_docs import render_packing_list_pdf
        d = draft(lines=[line(dims=(50, 5, 5))])
        order = {"order_number": "PO-1", "order_date": "2026-12-01", "client": "Client GmbH"}
        draft_text = pdf_text(render_packing_list_pdf(pl.to_shipment(d, order, final=False)))
        final_text = pdf_text(render_packing_list_pdf(pl.to_shipment(d, order, final=True)))
        self.assertIn("FIT / WEIGHT REVIEW", draft_text)
        self.assertNotIn("FIT / WEIGHT REVIEW", final_text)
        self.assertNotIn("larger than this box", final_text)

    def test_preview_marks_incomplete_lists_as_draft(self):
        state = get_packing_list(self.order_id)
        response = preview_packing_list(self.order_id, PackingListPreviewPayload(draft=state["draft"], final=True))
        text = pdf_text(response.body)
        self.assertIn("PACKING LIST · DRAFT", text)
        self.assertIn("OUTSTANDING CHECKS", text)
        self.assertIn("Enter the invoice number.", text)


    def test_signatory_options_are_shared_and_deduplicated(self):
        from app.packing_list_routes import SignatoryOptionPayload, add_signatory_option, get_signatories
        self.assertEqual(get_signatories(), {"names": [], "titles": []})
        add_signatory_option(SignatoryOptionPayload(kind="names", value="  Kevin   Smith "))
        add_signatory_option(SignatoryOptionPayload(kind="names", value="kevin smith"))
        options = add_signatory_option(SignatoryOptionPayload(kind="titles", value="Logistics Manager"))
        self.assertEqual(options, {"names": ["Kevin Smith"], "titles": ["Logistics Manager"]})
        with self.assertRaises(HTTPException):
            add_signatory_option(SignatoryOptionPayload(kind="other", value="x"))
        state = get_packing_list(self.order_id)
        signed = {**state["draft"], "invoice_number": "INV-5", "signatory_name": "Kevin Smith",
                  "signatory_title": "Logistics Manager"}
        save_packing_list(self.order_id, PackingListSavePayload(draft=signed), None)
        text = pdf_text(export_packing_list(self.order_id, None).body)
        self.assertIn("Logistics Manager", text)
        self.assertNotIn("Title / Date", text)


if __name__ == "__main__":
    unittest.main()
