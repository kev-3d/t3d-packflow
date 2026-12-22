import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.frontend_files import ASSET_CACHE, PAGE_CACHE, FrontendFiles


class FrontendCacheTest(unittest.TestCase):
    """After a deploy the browser must pick up the new index.html (and through it the new bundle)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        (root / "assets").mkdir()
        (root / "index.html").write_text('<script src="/assets/index-abc123.js"></script>', encoding="utf-8")
        (root / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
        (root / "logo.jpg").write_bytes(b"jpg")
        app = FastAPI()
        app.mount("/", FrontendFiles(directory=root, html=True), name="frontend")
        self.client = TestClient(app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_page_is_revalidated_on_every_load(self):
        for url in ("/", "/index.html", "/logo.jpg"):
            self.assertEqual(self.client.get(url).headers["cache-control"], PAGE_CACHE, url)

    def test_hashed_assets_are_cached_for_a_year(self):
        response = self.client.get("/assets/index-abc123.js")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], ASSET_CACHE)

    def test_revalidation_keeps_the_header(self):
        etag = self.client.get("/").headers["etag"]
        again = self.client.get("/", headers={"If-None-Match": etag})
        self.assertEqual(again.status_code, 304)
        self.assertEqual(again.headers["cache-control"], PAGE_CACHE)

    def test_missing_file_is_a_plain_404(self):
        self.assertEqual(self.client.get("/assets/missing.js").status_code, 404)


if __name__ == "__main__":
    unittest.main()
