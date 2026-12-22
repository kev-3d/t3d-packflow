import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError

from app import database
from app.main import ProductPayload, create_product, list_products, update_product


class ProductPriceTests(unittest.TestCase):
    def setUp(self):
        self.original_path = database.DB_PATH
        self.temp_directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.temp_directory.name) / "prices.db"
        database.init_db()
        self.base = dict(name="Price test bottle", length_cm=3.6, width_cm=3.6, height_cm=16.5, weight_kg=0.085)

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_directory.cleanup()

    def test_prices_in_usd_and_eur_are_stored_kept_and_cleared(self):
        created = create_product(ProductPayload(**self.base, price_usd=17.5, price_eur=15, reseller_price_usd=11))
        self.assertEqual((created["price_usd"], created["price_eur"], created["reseller_price_usd"], created["reseller_price_eur"]),
                         (17.5, 15, 11, None))
        kept = update_product(created["id"], ProductPayload(**self.base))  # prices omitted: kept
        self.assertEqual((kept["price_usd"], kept["reseller_price_usd"]), (17.5, 11))
        cleared = update_product(created["id"], ProductPayload(**self.base, price_eur=None, reseller_price_eur=9.5))
        self.assertEqual((cleared["price_eur"], cleared["reseller_price_eur"], cleared["price_usd"]), (None, 9.5, 17.5))
        listed = next(p for p in list_products() if p["id"] == created["id"])
        self.assertEqual(listed["reseller_price_eur"], 9.5)

    def test_sku_is_edited_kept_cleared_and_unique(self):
        product = create_product(ProductPayload(**self.base))
        other = create_product(ProductPayload(**{**self.base, "name": "Other test bottle"}, sku="MO2016"))
        edited = update_product(product["id"], ProductPayload(**self.base, sku=" MS2026 "))
        self.assertEqual(edited["sku"], "MS2026")
        kept = update_product(product["id"], ProductPayload(**self.base))  # SKU omitted: kept
        self.assertEqual(kept["sku"], "MS2026")
        with self.assertRaises(HTTPException) as raised:
            update_product(product["id"], ProductPayload(**self.base, sku=other["sku"]))
        self.assertEqual(raised.exception.status_code, 409)
        cleared = update_product(product["id"], ProductPayload(**self.base, sku=""))
        self.assertTrue(cleared["sku"].startswith("PRODUCT-"))  # back to an internal code: "no SKU"

    def test_negative_prices_are_rejected(self):
        with self.assertRaises(ValidationError):
            ProductPayload(**self.base, price_usd=-1)


if __name__ == "__main__":
    unittest.main()
