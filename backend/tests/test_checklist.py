import json
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

import io
import os
from unittest import mock

from fastapi import UploadFile

from app import database
from app.checklist_routes import (
    ChecklistAction, confirm_pickup, list_checklist, pickup_email_draft, resend_pickup_email, update_checklist,
)
from app.shipments_routes import ShipmentCreate, create_shipment, ensure_order_shipment

SMTP_ENV = {"SMTP_USER": "shipping@thought3d.com", "SMTP_PASSWORD": "", "EMAIL_FROM": "shipping@thought3d.com"}


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "test.db"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def finished_order(self, number="PO-7001", quantity=5):
        """An order with a packing plan, added to the Export list as Save & Finish does."""
        with database.connect() as db:
            now = database.now_iso()
            order_id = db.insert_returning_id(
                """INSERT INTO orders (order_number, client, delivery_address, order_date, status, created_at, updated_at)
                   VALUES (?, 'Fbrc8 LLC', 'Berlin\nGermany', '2026-11-20', 'packed', ?, ?) RETURNING id""",
                (number, now, now))
            product_id = db.insert_returning_id(
                """INSERT INTO products (sku, name, length_cm, width_cm, height_cm, weight_kg, rotation_allowed,
                       fragile, active, created_at)
                   VALUES (?, 'Glue', 10, 10, 10, 1, 1, 0, 1, ?) RETURNING id""", (f"SKU-{number}", now))
            db.execute("""INSERT INTO order_items (order_id, product_id, sku_raw, description, quantity, unit_price)
                          VALUES (?, ?, 'X', 'X', ?, 1)""", (order_id, product_id, quantity))
            plan = {"unit_count": quantity, "boxes": [{"box_code": "B3"}, {"box_code": "B5"}]}
            db.execute("""INSERT INTO packing_plans (order_id, box_count, average_utilization, total_weight_kg, result_json, created_at)
                          VALUES (?, 2, 80, 4, ?, ?)""", (order_id, json.dumps(plan), now))
            shipment_id = ensure_order_shipment(db, order_id)
        return order_id, shipment_id

    def act(self, shipment_id, action, **extra):
        return update_checklist(shipment_id, ChecklistAction(action=action, **extra))

    def test_finished_order_appears_to_pack_with_its_contents(self):
        order_id, shipment_id = self.finished_order()
        [package] = list_checklist()
        self.assertEqual(package["id"], shipment_id)
        self.assertEqual(package["order_id"], order_id)
        self.assertEqual(package["po"], "PO-7001")
        self.assertEqual(package["customer"], "Fbrc8 LLC")
        self.assertEqual(package["status"], "to_pack")
        self.assertEqual(package["items"], 5)
        self.assertEqual(package["boxes"], ["B3", "B5"])
        self.assertIsNone(package["pickup_date"])

    def test_full_lifecycle_and_undo(self):
        _, shipment_id = self.finished_order()
        self.assertEqual(self.act(shipment_id, "pack")["status"], "packed")
        assigned = self.act(shipment_id, "assign_pickup", pickup_date="2026-11-26", pickup_slot="afternoon")
        self.assertEqual((assigned["pickup_date"], assigned["pickup_slot"]), ("2026-11-26", "afternoon"))
        picked = self.act(shipment_id, "pick_up")
        self.assertEqual(picked["status"], "picked_up")
        self.assertIsNotNone(picked["picked_up_at"])
        # Still listed right after pickup, so the board can count it and undo it.
        self.assertEqual([p["status"] for p in list_checklist()], ["picked_up"])
        undone = self.act(shipment_id, "undo_pick_up")
        self.assertEqual(undone["status"], "packed")
        self.assertIsNone(undone["picked_up_at"])

    def test_pickup_requires_packed(self):
        _, shipment_id = self.finished_order()
        with self.assertRaises(HTTPException) as caught:
            self.act(shipment_id, "pick_up")
        self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(HTTPException) as caught:
            self.act(shipment_id, "unpack")
        self.assertEqual(caught.exception.status_code, 409)

    def test_assign_validation_and_missing_shipment(self):
        _, shipment_id = self.finished_order()
        with self.assertRaises(HTTPException) as caught:
            self.act(shipment_id, "assign_pickup", pickup_date="26/11/2026")
        self.assertEqual(caught.exception.status_code, 422)
        with self.assertRaises(HTTPException) as caught:
            self.act(9999, "pack")
        self.assertEqual(caught.exception.status_code, 404)

    def test_old_pickups_leave_the_board(self):
        _, shipment_id = self.finished_order()
        with database.connect() as db:
            db.execute("UPDATE shipments SET pack_status = 'picked_up', picked_up_at = '2026-01-01T09:00:00+00:00' WHERE id = ?",
                       (shipment_id,))
        self.assertEqual(list_checklist(), [])

    def test_manual_shipment_without_order(self):
        shipment = create_shipment(ShipmentCreate(ship_date="2026-11-24", client="Trade show", destination="ES",
                                                  forwarder="UPS", tracking_number="1Z999"), user=None)
        [package] = list_checklist()
        self.assertEqual(package["id"], shipment["id"])
        self.assertEqual((package["carrier"], package["tracking"], package["items"], package["boxes"]), ("UPS", "1Z999", 0, []))


class PickupEmailTest(unittest.TestCase):
    """Confirm pickup with the client e-mail."""

    # Same database fixtures as ChecklistTest, without re-running its tests.
    setUp_db, tearDown_db = ChecklistTest.setUp, ChecklistTest.tearDown
    finished_order, act = ChecklistTest.finished_order, ChecklistTest.act

    def setUp(self):
        self.setUp_db()
        self.env = mock.patch.dict(os.environ, SMTP_ENV)
        self.env.start()
        self.sent = []
        self.smtp = mock.patch("app.email_notify._smtp_send", side_effect=lambda config, message: self.sent.append(message))
        self.smtp.start()
        self.order_id, self.shipment_id = self.finished_order()
        with database.connect() as db:
            now = database.now_iso()
            db.execute("""INSERT INTO clients (customer, email, created_at, updated_at)
                          VALUES ('FBRC8 LLC ', 'ops@fbrc8.com; buyer@fbrc8.com', ?, ?)""", (now, now))
            db.execute("""INSERT INTO analysis_reports (order_id, filename, pdf_content, created_at)
                          VALUES (?, 'plan-PO7001.pdf', ?, ?)""", (self.order_id, b"%PDF-1.4 plan", now))
        self.act(self.shipment_id, "pack")

    def tearDown(self):
        self.smtp.stop()
        self.env.stop()
        self.tearDown_db()

    def pickup(self, **form):
        values = {"send_email": True, "to": "", "subject": "", "note": "", "attach_packing_list": False, "files": [], **form}
        return confirm_pickup(self.shipment_id, **values)

    def test_draft_takes_recipients_from_clients(self):
        draft = pickup_email_draft(self.shipment_id)
        self.assertTrue(draft["configured"])
        self.assertTrue(draft["client_found"])
        self.assertEqual(draft["to"], ["ops@fbrc8.com", "buyer@fbrc8.com"])
        self.assertEqual(draft["sender"], "shipping@thought3d.com")
        self.assertEqual(draft["subject"], "Your package has been picked up – PO PO-7001")
        self.assertEqual(draft["packing_list"], {"filename": "plan-PO7001.pdf"})
        for expected in ("YOUR PACKAGE HAS BEEN PICKED UP", "PO-7001", "Germany", "Box 1 – B3"):
            self.assertIn(expected, draft["preview"])

    def test_pickup_sends_email_with_attachments_and_ticks_export(self):
        upload = UploadFile(file=io.BytesIO(b"%PDF invoice"), filename="C:\\docs\\invoice.pdf")
        result = self.pickup(to="ops@fbrc8.com", note="See you soon", attach_packing_list=True, files=[upload])
        self.assertEqual(result["package"]["status"], "picked_up")
        self.assertEqual(result["email"], {"status": "sent", "error": None, "recipients": ["ops@fbrc8.com"]})
        message = self.sent[0]
        self.assertEqual(message["To"], "ops@fbrc8.com")
        self.assertEqual([p.get_filename() for p in message.iter_attachments()], ["plan-PO7001.pdf", "invoice.pdf"])
        with database.connect() as db:
            row = db.execute("SELECT email_client_sent, email_client_sent_at FROM shipments WHERE id = ?", (self.shipment_id,)).fetchone()
        self.assertEqual(row["email_client_sent"], 1)
        self.assertIsNotNone(row["email_client_sent_at"])

    def test_invalid_email_changes_nothing(self):
        for form, status in (({"to": "not-an-address"}, 422), ({"to": ""}, 422),
                             ({"to": "a@b.com", "files": [UploadFile(file=io.BytesIO(b"x"), filename="run.exe")]}, 422)):
            with self.assertRaises(HTTPException) as caught:
                self.pickup(**form)
            self.assertEqual(caught.exception.status_code, status)
        self.assertEqual(list_checklist()[0]["status"], "packed")
        self.assertEqual(self.sent, [])

    def test_failed_send_keeps_pickup_and_can_be_resent(self):
        with mock.patch("app.email_notify._smtp_send", side_effect=OSError("network down")):
            result = self.pickup(to="ops@fbrc8.com")
        self.assertEqual(result["package"]["status"], "picked_up")
        self.assertEqual(result["email"]["status"], "failed")
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT email_client_sent FROM shipments WHERE id = ?", (self.shipment_id,)).fetchone()[0], 0)
        resent = resend_pickup_email(self.shipment_id, to="ops@fbrc8.com", subject="", note="", attach_packing_list=False, files=[])
        self.assertEqual(resent["email"]["status"], "sent")

    def test_pickup_without_email(self):
        result = self.pickup(send_email=False)
        self.assertEqual((result["package"]["status"], result["email"]["status"]), ("picked_up", "skipped"))
        self.assertEqual(self.sent, [])

    def test_not_packed_or_not_configured_is_refused(self):
        self.act(self.shipment_id, "unpack")
        with self.assertRaises(HTTPException) as caught:
            self.pickup(send_email=False)
        self.assertEqual(caught.exception.status_code, 409)
        self.act(self.shipment_id, "pack")
        with mock.patch.dict(os.environ, {"SMTP_USER": "", "SMTP_PASSWORD": ""}):
            self.assertFalse(pickup_email_draft(self.shipment_id)["configured"])
            with self.assertRaises(HTTPException) as caught:
                self.pickup(to="ops@fbrc8.com")
            self.assertEqual(caught.exception.status_code, 422)
        with self.assertRaises(HTTPException) as caught:
            resend_pickup_email(self.shipment_id, to="ops@fbrc8.com", subject="", note="", attach_packing_list=False, files=[])
        self.assertEqual(caught.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
