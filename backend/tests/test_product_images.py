import asyncio
import io
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image

from app import database
from app.main import (
    ProductPayload, create_product, delete_product, delete_product_image, get_product_image,
    list_products, upload_product_image,
)


def png(width=1200, height=800) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (200, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def upload(product_id: int, content: bytes):
    return asyncio.run(upload_product_image(product_id, UploadFile(file=io.BytesIO(content), filename="photo.png")))


class ProductImageTests(unittest.TestCase):
    def setUp(self):
        self.original_path = database.DB_PATH
        self.temp_directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.temp_directory.name) / "images.db"
        database.init_db()
        self.product = create_product(ProductPayload(name="Photo test bottle", length_cm=3.6, width_cm=3.6,
                                                     height_cm=16.5, weight_kg=0.085))

    def tearDown(self):
        database.DB_PATH = self.original_path
        self.temp_directory.cleanup()

    def listed(self):
        return next(p for p in list_products() if p["id"] == self.product["id"])

    def test_upload_stores_a_resized_webp_and_lists_its_version(self):
        self.assertIsNone(self.listed()["image_updated_at"])
        result = upload(self.product["id"], png())
        self.assertEqual(self.listed()["image_updated_at"], result["image_updated_at"])
        response = get_product_image(self.product["id"])
        self.assertEqual(response.media_type, "image/webp")
        with Image.open(io.BytesIO(response.body)) as stored:
            self.assertEqual(stored.format, "WEBP")
            self.assertLessEqual(max(stored.size), 600)

    def test_rejects_files_that_are_not_images(self):
        with self.assertRaises(HTTPException) as raised:
            upload(self.product["id"], b"%PDF-1.4 not an image")
        self.assertEqual(raised.exception.status_code, 422)

    def test_delete_image_and_cascade_with_product(self):
        upload(self.product["id"], png(100, 100))
        delete_product_image(self.product["id"])
        with self.assertRaises(HTTPException):
            get_product_image(self.product["id"])
        upload(self.product["id"], png(100, 100))
        delete_product(self.product["id"])
        with database.connect() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM product_images WHERE product_id = ?",
                                         (self.product["id"],)).fetchone())


if __name__ == "__main__":
    unittest.main()
