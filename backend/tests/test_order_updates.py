import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import database
from app.main import (
    OrderItemPayload, OrderReviewPayload, analyze_order, create_manual_order, get_order, review_order, save_analysis_report,
)
from app.order_changes import diff, snapshot
from app.slack_notify import build_message


def order(**overrides):
    base = {
        "order_number": "PO-1", "client": "Acme", "delivery_address": "Berlin", "requested_date": "2026-12-01",
        "items": [{"description": "Glue", "quantity": 5}, {"description": "Tape", "quantity": 2}],
        "plan": {"result": {"unit_count": 7, "total_weight_kg": 4.0, "box_count": 1, "boxes": [
            {"sequence": 1, "box_code": "B3", "dimensions_cm": [10, 10, 10], "gross_weight_kg": 4.0,
             "items": [{"name": "Glue", "quantity": 5}, {"name": "Tape", "quantity": 2}]}]}},
    }
    return {**base, **overrides}


class DiffTest(unittest.TestCase):
    def test_identical_orders_have_no_changes(self):
        self.assertEqual(diff(snapshot(order()), snapshot(order())), [])

    def test_field_item_and_box_changes_are_listed(self):
        after = order(client="Beta", items=[{"description": "Glue", "quantity": 8}, {"description": "Foam", "quantity": 1}],
                      plan={"result": {"unit_count": 9, "total_weight_kg": 6.5, "box_count": 2, "boxes": [
                          {"box_code": "B3", "items": [{"name": "Glue", "quantity": 8}]},
                          {"box_code": "B5", "items": [{"name": "Foam", "quantity": 1}]}]}})
        text = "\n".join(diff(snapshot(order()), snapshot(after)))
        for expected in ["Client:* Acme → Beta", "Glue: 5 → 8 units", "Added 1 × Foam", "Removed 2 × Tape",
                         "Boxes: 1 (B3) → 2 (B3, B5)", "Units: 7 → 9", "6.5 kg"]:
            self.assertIn(expected, text)

    def test_long_text_changes_do_not_dump_the_text(self):
        text = "\n".join(diff(snapshot(order()), snapshot(order(delivery_address="Paris"))))
        self.assertIn("Delivery address* changed", text)
        self.assertNotIn("Paris", text)

    def test_long_lists_are_capped(self):
        many = order(items=[{"description": f"Item {n}", "quantity": 1} for n in range(40)])
        changes = diff(snapshot(order()), snapshot(many))
        self.assertLessEqual(len(changes), 16)
        self.assertIn("more changes", changes[-1])


class UpdateMessageTest(unittest.TestCase):
    def test_new_order_message_is_unchanged(self):
        message = build_message(order())
        self.assertIn("is ready to pack", message["text"])
        self.assertNotIn("Changes made", str(message["blocks"]))

    def test_updated_order_message_lists_changes(self):
        message = build_message(order(), ["*Client:* Acme → Beta", "➕ Added 1 × Foam"])
        self.assertIn("PO-1 has been updated", message["text"])
        body = str(message["blocks"])
        for expected in ["Changes made", "Acme → Beta", "Added 1 × Foam", "Updated packing list"]:
            self.assertIn(expected, body)

    def test_updated_without_differences_or_history(self):
        self.assertIn("products and boxes are the same", str(build_message(order(), [])["blocks"]))
        self.assertIn("before changes were tracked", str(build_message(order(), [], details_known=False)["blocks"]))


class SaveKindTest(unittest.TestCase):
    def setUp(self):
        self.original_path = database.DB_PATH
        self.temp_directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.temp_directory.name) / "updates.db"
        database.init_db()
        patcher = mock.patch("app.main.slack_events.order_saved", return_value="sent")
        self.notify = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_directory.cleanup()

    def test_new_then_unchanged_then_update(self):
        created = create_manual_order(OrderReviewPayload(
            order_number="UPD-1", client="Acme", items=[OrderItemPayload(description="Guantes de nitrilo · caja", quantity=1)]))
        order_id = created["id"]
        analyze_order(order_id)
        self.assertFalse(get_order(order_id)["was_saved"])

        first = save_analysis_report(order_id)
        self.assertEqual(first["save_kind"], "new")
        self.assertEqual(self.notify.call_count, 1)
        self.assertEqual(len(self.notify.call_args.args), 1)  # a new order: no change list, the normal message
        self.assertTrue(get_order(order_id)["was_saved"])

        again = save_analysis_report(order_id)  # same plan: nothing to tell the packing team
        self.assertEqual((again["save_kind"], again["slack_notification"]), ("unchanged", "skipped"))
        self.assertEqual(self.notify.call_count, 1)

        review_order(order_id, OrderReviewPayload(
            order_number="UPD-1", client="Beta", items=[OrderItemPayload(description="Guantes de nitrilo · caja", quantity=3)]))
        self.assertTrue(get_order(order_id)["was_saved"])  # still saved before: the button reads Save & Update
        analyze_order(order_id)
        updated = save_analysis_report(order_id)
        self.assertEqual(updated["save_kind"], "update")
        self.assertEqual(self.notify.call_count, 2)
        changes = self.notify.call_args.args[1]
        self.assertEqual(changes, updated["changes"])
        text = "\n".join(changes)
        self.assertIn("Acme → Beta", text)
        self.assertIn("1 → 3 units", text)
        self.assertTrue(self.notify.call_args.args[2])

    def test_update_of_an_order_saved_before_snapshots_still_notifies(self):
        created = create_manual_order(OrderReviewPayload(
            order_number="UPD-2", client="Acme", items=[OrderItemPayload(description="Guantes de nitrilo · caja", quantity=1)]))
        analyze_order(created["id"])
        save_analysis_report(created["id"])
        with database.connect() as db:  # a report saved by an older version has no snapshot
            db.execute("UPDATE analysis_reports SET snapshot_json = NULL WHERE order_id = ?", (created["id"],))
        review_order(created["id"], OrderReviewPayload(
            order_number="UPD-2", client="Acme", items=[OrderItemPayload(description="Guantes de nitrilo · caja", quantity=2)]))
        analyze_order(created["id"])
        result = save_analysis_report(created["id"])
        self.assertEqual(result["save_kind"], "update")
        self.assertFalse(self.notify.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
