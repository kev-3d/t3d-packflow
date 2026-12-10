import tempfile
import unittest
from pathlib import Path

from app import database
from app.database import apply_price_list_msrp_eur, apply_price_list_skus
from app.main import OrderItemPayload, OrderReviewPayload, ProductPayload, create_manual_order, create_product


class PriceListSkuTests(unittest.TestCase):
    def setUp(self):
        self.original = database.DB_PATH
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.tmp.name) / "skus.db"
        database.init_db()
        with database.connect() as db:
            # Start from an empty catalog (demo orders reference the seeded products).
            for table in ("order_items", "packing_plans", "orders", "product_images", "products"):
                db.execute(f"DELETE FROM {table}")

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def add(self, sku, name, ean=""):
        with database.connect() as db:
            return db.insert_returning_id(
                """INSERT INTO products (sku, name, length_cm, width_cm, height_cm, weight_kg, ean, created_at)
                   VALUES (?, ?, 3.5, 3.5, 16.5, .085, ?, ?) RETURNING id""",
                (sku, name, ean, database.now_iso()))

    def sku(self, product_id):
        with database.connect() as db:
            return db.execute("SELECT sku FROM products WHERE id = ?", (product_id,)).fetchone()["sku"]

    def test_internal_codes_get_the_price_list_sku_by_ean_or_alias(self):
        by_ean = self.add("PRODUCT-AAAAAAAAAA", "Bottle renamed by a user", "5356660999303")
        by_alias = self.add("PRODUCT-BBBBBBBBBB", "Magigoo Glide Roller")
        typed = self.add("MY-OWN-SKU", "Magigoo PA", "5350583999969")
        unknown = self.add("PRODUCT-CCCCCCCCCC", "supergrip 2ml")
        with database.connect() as db:
            self.assertEqual(apply_price_list_skus(db), 2)
        self.assertEqual(self.sku(by_ean), "MO2016")
        self.assertEqual(self.sku(by_alias), "MGR2025")
        self.assertEqual(self.sku(typed), "MY-OWN-SKU")  # a typed SKU is never overwritten
        self.assertEqual(self.sku(unknown), "PRODUCT-CCCCCCCCCC")
        with database.connect() as db:
            self.assertEqual(apply_price_list_skus(db), 0)  # idempotent

    def test_a_sku_already_in_use_is_skipped(self):
        first = self.add("PRODUCT-DDDDDDDDDD", "Magigoo Original", "5356660999303")
        second = self.add("PRODUCT-EEEEEEEEEE", "Magigoo Original 50ml copy", "5356660999303")
        with database.connect() as db:
            self.assertEqual(apply_price_list_skus(db), 1)
        skus = sorted([self.sku(first), self.sku(second)])
        self.assertEqual(skus[0], "MO2016")  # one gets the SKU...
        self.assertTrue(skus[1].startswith("PRODUCT-"))  # ...the other keeps its internal code

    def test_backfill_runs_once_on_start_up(self):
        product = self.add("PRODUCT-FFFFFFFFFF", "Magigoo HT", "5350583999990")
        database.init_db()  # flag already set by the first start-up: no backfill
        self.assertEqual(self.sku(product), "PRODUCT-FFFFFFFFFF")
        with database.connect() as db:
            db.execute("DELETE FROM app_settings WHERE key = 'price_list_sku_v1'")
        database.init_db()
        self.assertEqual(self.sku(product), "MHT2019")

    def test_new_products_take_a_typed_or_price_list_sku(self):
        dims = dict(length_cm=3.5, width_cm=3.5, height_cm=16.5, weight_kg=.085)
        self.assertEqual(create_product(ProductPayload(name="Magigoo PC", **dims))["sku"], "MPC2018")
        self.assertEqual(create_product(ProductPayload(name="Custom bottle", sku=" CB-1 ", **dims))["sku"], "CB-1")
        self.assertTrue(create_product(ProductPayload(name="Other bottle", **dims))["sku"].startswith("PRODUCT-"))


    def test_empty_msrp_eur_is_filled_from_the_price_list_and_set_prices_are_kept(self):
        empty = self.add("MO2016", "Magigoo Original")
        priced = self.add("MGR2025", "Magigoo Glide Roller")
        unknown = self.add("PRODUCT-GGGGGGGGGG", "supergrip 2ml")
        with database.connect() as db:
            db.execute("UPDATE products SET price_eur = 30 WHERE id = ?", (priced,))
            self.assertEqual(apply_price_list_msrp_eur(db), 1)
            prices = {row["id"]: row["price_eur"] for row in db.execute("SELECT id, price_eur FROM products")}
        self.assertEqual(prices[empty], 15)
        self.assertEqual(prices[priced], 30)
        self.assertIsNone(prices[unknown])


    def test_order_lines_link_by_sku_then_ean_then_name(self):
        flex = self.add("MF2019", "Magigoo Flex", "5350583999983")
        glide = self.add("MGPP2025", "Magigoo PP Glide 250ml", "5350583000252")
        order = create_manual_order(OrderReviewPayload(order_number="QB-1", client="IGO3D GmbH", items=[
            OrderItemPayload(description="Magigoo Pro Flex", sku_raw="MF2019", quantity=25),  # wording differs from the catalog
            OrderItemPayload(description="Glide PP bottle", ean="5350583000252", quantity=10),
            OrderItemPayload(description="Unknown thing", sku_raw="XX9999", quantity=1),
        ]))
        self.assertEqual([item["product_id"] for item in order["items"]], [flex, glide, None])


if __name__ == "__main__":
    unittest.main()
