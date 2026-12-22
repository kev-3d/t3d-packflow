import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from app import database
from app.main import (BoxPayload, BoxSettingsPayload, OrderItemPayload, OrderReviewPayload, analyze_order,
                      create_box, create_manual_order, get_box_settings, list_boxes, update_box, update_box_settings)


class BoxSettingsTests(unittest.TestCase):
    def setUp(self):
        self.original_path = database.DB_PATH
        self.temp_directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.temp_directory.name) / "boxes.db"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_directory.cleanup()

    def payload(self, **changes):
        values = dict(code="T-1", name="Test", length_cm=40, width_cm=40, height_cm=40, empty_weight_kg=0.5,
                      max_weight_kg=25, reference_50ml=200, reference_250ml=60)
        return BoxPayload(**{**values, **changes})

    def test_every_value_is_stored(self):
        box = create_box(self.payload())
        values = dict(length_cm=41.5, width_cm=39, height_cm=38, empty_weight_kg=0.123, max_weight_kg=30,
                      reference_50ml=150, reference_250ml=None)
        update_box(box["id"], self.payload(**values))
        stored = next(row for row in list_boxes() if row["id"] == box["id"])
        self.assertEqual({key: stored[key] for key in values}, values)

    def test_clearing_a_reference_drops_only_that_imported_capacity(self):
        box = create_box(self.payload(capacities={"50ml": 200, "120ml": 90}))
        kept = update_box(box["id"], self.payload())
        self.assertEqual(json.loads(kept["capacities"]), {"50ml": 200, "120ml": 90})
        cleared = update_box(box["id"], self.payload(reference_50ml=None))
        self.assertEqual(json.loads(cleared["capacities"]), {"120ml": 90})

    def test_general_limit_is_saved_and_used_by_the_plans(self):
        self.assertEqual(get_box_settings(), {"max_parcel_kg": 20})
        with database.connect() as db:
            db.execute("UPDATE box_types SET max_weight_kg = 25")
            product = db.execute("SELECT name FROM products WHERE active = 1 ORDER BY id LIMIT 1").fetchone()["name"]
        order = create_manual_order(OrderReviewPayload(
            order_number="TEST-LIMIT", client="Test", currency="EUR",
            items=[OrderItemPayload(description=product, quantity=1, unit_price=1, amount=1)]))
        for limit, expected in ((20, 20), (22.5, 22.5), (None, 25)):
            self.assertEqual(update_box_settings(BoxSettingsPayload(max_parcel_kg=limit)), {"max_parcel_kg": limit})
            self.assertEqual(get_box_settings(), {"max_parcel_kg": limit})
            self.assertEqual(analyze_order(order["id"])["boxes"][0]["max_weight_kg"], expected)
        with self.assertRaises(ValidationError):
            BoxSettingsPayload(max_parcel_kg=-1)


if __name__ == "__main__":
    unittest.main()
