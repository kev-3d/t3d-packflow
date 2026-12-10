"""Product photos stored in the database (table ``product_images``).

Uploads are checked with Pillow, scaled down to at most ``MAX_SIDE`` px and re-encoded as
WebP, so every stored image is a small, safe, uniform file whatever the source format.
"""
from __future__ import annotations

from io import BytesIO
from typing import Any

from PIL import Image, ImageOps, UnidentifiedImageError

from .database import now_iso

MAX_SIDE = 600
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MIME_TYPE = "image/webp"


class ProductImageError(ValueError):
    pass


def normalize_image(raw: bytes) -> bytes:
    """Validate an uploaded image and return it as a WebP of at most MAX_SIDE px."""
    if not raw:
        raise ProductImageError("The image file is empty.")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ProductImageError("The image is larger than 10 MB.")
    try:
        with Image.open(BytesIO(raw)) as source:
            source.load()
            image = ImageOps.exif_transpose(source)
            image = image.convert("RGBA" if "A" in image.getbands() else "RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ProductImageError("The file is not a supported image (PNG, JPEG, WebP, GIF).") from exc
    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    output = BytesIO()
    image.save(output, format="WEBP", quality=85, method=6)
    return output.getvalue()


def store_product_image(db: Any, product_id: int, raw: bytes) -> str:
    """Save (or replace) a product's photo; returns its new version stamp."""
    content = normalize_image(raw)
    stamp = now_iso()
    db.execute("DELETE FROM product_images WHERE product_id = ?", (product_id,))
    db.execute(
        "INSERT INTO product_images (product_id, mime_type, content, updated_at) VALUES (?, ?, ?, ?)",
        (product_id, MIME_TYPE, content, stamp),
    )
    return stamp
