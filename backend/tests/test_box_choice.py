import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from app import database
from app.main import (
    OrderItemPayload, OrderReviewPayload, analyze_order, create_manual_order, get_order,
)


class BoxChoiceApiTests(unittest.TestCase):
    """Changing one carton's box type through POST /api/orders/{id}/analyze?box_types=..."""

    def setUp(self):
        self.original = database.DB_PATH
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.tmp.name) / "boxes.db"
        database.init_db()
        with database.connect() as db:
            self.box_ids = [row["id"] for row in db.execute(
                "SELECT id FROM box_types WHERE active = 1 ORDER BY length_cm * width_cm * height_cm")]
            product = db.execute("SELECT name FROM products WHERE active = 1 ORDER BY id LIMIT 1").fetchone()["name"]
        self.order = create_manual_order(OrderReviewPayload(order_number="BOX-CHOICE", client="Acme", items=[
            OrderItemPayload(description=product, quantity=6)]))
        analyze_order(self.order["id"])

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def plan(self):
        return get_order(self.order["id"])["plan"]["result"]

    def test_chosen_boxes_are_used_kept_on_recalculation_and_cleared_by_a_goal(self):
        largest = self.box_ids[-1]
        result = analyze_order(self.order["id"], box_types=str(largest))
        self.assertEqual([box["box_type_id"] for box in result["boxes"]], [largest])
        self.assertEqual(result["box_choice"]["box_types"], [largest])
        self.assertEqual(result["suggestions"][0]["title"], "Boxes chosen by hand")
        self.assertFalse(any(option["selected"] for option in result["options"]))

        # A recalculation without parameters (e.g. a new wall clearance) keeps the chosen boxes.
        again = analyze_order(self.order["id"], allowance_cm=0)
        self.assertEqual(again["box_choice"]["box_types"], [largest])

        recommended = analyze_order(self.order["id"], objective="fewest_boxes")
        self.assertNotIn("box_choice", recommended)
        self.assertIsNone(self.plan().get("box_choice"))

    def test_invalid_box_types_are_rejected(self):
        for value in ("abc", "", "999999"):
            with self.subTest(value=value), self.assertRaises(HTTPException) as error:
                analyze_order(self.order["id"], box_types=value)
            self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
