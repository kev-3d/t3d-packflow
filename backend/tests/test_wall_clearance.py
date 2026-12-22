import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from app import database
from app.main import OrderItemPayload, OrderReviewPayload, analyze_order, create_manual_order, get_order


class WallClearanceTests(unittest.TestCase):
    def setUp(self):
        self.original_path = database.DB_PATH
        self.temp_directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.temp_directory.name) / "clearance.db"
        database.init_db()
        with database.connect() as db:
            product = db.execute("SELECT name FROM products WHERE active = 1 ORDER BY id LIMIT 1").fetchone()["name"]
        self.order = create_manual_order(OrderReviewPayload(
            order_number="TEST-CLEAR", client="Test", currency="EUR",
            items=[OrderItemPayload(description=product, quantity=3, unit_price=1, amount=3)],
        ))

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_directory.cleanup()

    def allowance(self):
        return get_order(self.order["id"])["plan"]["result"]["settings"]["allowance_cm"]

    def test_clearance_is_always_zero(self):
        analyze_order(self.order["id"])
        self.assertEqual(self.allowance(), 0)
        analyze_order(self.order["id"], allowance_cm=0)
        self.assertEqual(self.allowance(), 0)
        with database.connect() as db:
            db.execute("INSERT INTO app_settings (key, value) VALUES ('packing_allowance_cm', '0.5')")
        analyze_order(self.order["id"], objective="smallest_volume")
        self.assertEqual(self.allowance(), 0)

    def test_manual_box_packs_only_that_box_until_a_goal_is_picked(self):
        with database.connect() as db:
            box = db.execute("SELECT id, name FROM box_types WHERE active = 1 "
                             "ORDER BY length_cm * width_cm * height_cm DESC LIMIT 1").fetchone()
        result = analyze_order(self.order["id"], box_type_id=box["id"])
        self.assertEqual(result["manual_box"]["id"], box["id"])
        self.assertTrue(all(b["box_type_id"] == box["id"] for b in result["boxes"]))
        self.assertFalse(any(option["selected"] for option in result["options"]))
        kept = analyze_order(self.order["id"])
        self.assertEqual(kept["manual_box"]["id"], box["id"])
        back = analyze_order(self.order["id"], objective="fewest_boxes")
        self.assertNotIn("manual_box", back)
        self.assertTrue(any(option["selected"] for option in back["options"]))

    def test_unknown_box_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            analyze_order(self.order["id"], box_type_id=999999)
        self.assertEqual(raised.exception.status_code, 422)

    def test_any_other_clearance_is_rejected(self):
        for value in (0.2, 6):
            with self.assertRaises(HTTPException) as raised:
                analyze_order(self.order["id"], allowance_cm=value)
            self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
