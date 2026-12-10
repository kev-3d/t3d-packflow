"""E-mail to the client when the carrier picks up their package (Checklist → Confirm pickup).

Configuration (environment variables, loaded from .env / .env.local like the Slack ones):
  - SMTP_HOST (default smtp.gmail.com), SMTP_PORT (default 587; 465 uses implicit TLS)
  - SMTP_USER and SMTP_PASSWORD: the mailbox login. For Google Workspace, an app password of
    shipping@thought3d.com (requires 2-step verification on that account).
  - EMAIL_FROM: the sender address (default SMTP_USER, else shipping@thought3d.com).
Without SMTP_USER and SMTP_PASSWORD sending is disabled; nothing else is affected.
"""
from __future__ import annotations

import base64
import logging
import os
import re
import smtplib
from dataclasses import dataclass
from functools import lru_cache
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from .pickup_email_template import ASSETS_DIR, PickupEmailData, ShipmentProduct, render_html, render_text

logger = logging.getLogger(__name__)

DEFAULT_SENDER = "shipping@thought3d.com"
SENDER_NAME = "Thought3D Shipping"
HEADLINE = "Your order is on its way!"
TIMEOUT_SECONDS = 20

MAX_ATTACHMENTS = 10
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # total; Gmail refuses messages over 25 MB once encoded
ATTACHMENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
}

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    user: str
    password: str
    sender: str


def smtp_config() -> SmtpConfig | None:
    """The configured mailbox, or None when sending is not set up."""
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    if not user or not password:
        return None
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
    except ValueError:
        port = 587
    sender = os.getenv("EMAIL_FROM", "").strip() or user or DEFAULT_SENDER
    return SmtpConfig(os.getenv("SMTP_HOST", "smtp.gmail.com").strip() or "smtp.gmail.com", port, user, password, sender)


def sender_address() -> str:
    config = smtp_config()
    return config.sender if config else (os.getenv("EMAIL_FROM", "").strip() or DEFAULT_SENDER)


def split_recipients(raw: str) -> list[str]:
    """Addresses from a free-text field: separated by commas, semicolons or spaces, duplicates removed."""
    seen: dict[str, str] = {}
    for part in re.split(r"[;,\s]+", raw or ""):
        address = part.strip().strip("<>")
        if address and address.lower() not in seen:
            seen[address.lower()] = address
    return list(seen.values())


def invalid_recipients(addresses: list[str]) -> list[str]:
    return [address for address in addresses if not _EMAIL.match(address)]


@dataclass(frozen=True)
class Attachment:
    filename: str
    content: bytes
    content_type: str


def attachment_problem(attachments: list[Attachment]) -> str | None:
    """Why these attachments cannot be sent, or None when they can."""
    if len(attachments) > MAX_ATTACHMENTS:
        return f"Attach at most {MAX_ATTACHMENTS} files."
    for attachment in attachments:
        extension = os.path.splitext(attachment.filename.lower())[1]
        if extension not in ATTACHMENT_TYPES:
            return f"{attachment.filename}: file type not allowed (PDF, images, Excel, Word, CSV or text)."
        if not attachment.content:
            return f"{attachment.filename} is empty."
    if sum(len(a.content) for a in attachments) > MAX_ATTACHMENT_BYTES:
        return "Attachments are too large: 20 MB in total at most."
    return None


def content_type_for(filename: str) -> str:
    return ATTACHMENT_TYPES.get(os.path.splitext(filename.lower())[1], "application/octet-stream")


CID_DOMAIN = "thought3d"
PHOTO_SIDE = 290  # product photos are shown at 145 px: twice that keeps them sharp on retina screens


def cid_src(name: str) -> str:
    """How the real e-mail references a template image: a part inside the same message."""
    return f"cid:{name}@{CID_DOMAIN}"


@lru_cache(maxsize=None)
def _asset_bytes(name: str) -> bytes:
    return (ASSETS_DIR / f"{name}.png").read_bytes()


def email_photo(content: bytes) -> bytes:
    """A catalog photo (WebP, maybe transparent) as a small JPEG on white, which every mail client shows."""
    with Image.open(BytesIO(content)) as source:
        source.load()
        image = source.convert("RGBA")
    image.thumbnail((PHOTO_SIDE, PHOTO_SIDE), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (PHOTO_SIDE, PHOTO_SIDE), "#FFFFFF")
    canvas.paste(image, ((PHOTO_SIDE - image.width) // 2, (PHOTO_SIDE - image.height) // 2), image)
    output = BytesIO()
    canvas.save(output, format="JPEG", quality=85, optimize=True, progressive=True)
    return output.getvalue()


def products_from_plan(plan_result: dict[str, Any] | None, items: list[dict[str, Any]],
                       photos: dict[str, bytes] | None = None) -> list[ShipmentProduct]:
    """Each product once with its total quantity: from the packing plan, or the PO lines when there is no plan.

    `items` are PO lines ({quantity, description, product_id, product_name}). `photos` holds the catalog photos
    keyed by product id, SKU and lower-case name (plans store the product id in their "sku" field).
    """
    photos = photos or {}
    totals: dict[str, ShipmentProduct] = {}
    boxes = (plan_result or {}).get("boxes") or []
    lines = [(str(item.get("sku") or ""), item.get("name") or str(item.get("sku") or "") or "Item", int(item.get("quantity") or 0))
             for box in boxes for item in box.get("items") or []]
    if not lines:
        # No plan (or a plan without item detail): the PO lines, named as in the catalog when linked.
        lines = [(str(item.get("product_id") or item.get("sku") or ""),
                  item.get("product_name") or item.get("description") or "Item", int(item.get("quantity") or 0))
                 for item in items]
    for key, name, quantity in lines:
        product = totals.get(key or name)
        if product is None:
            photo = photos.get(key) or photos.get(name.strip().lower()) or b""
            product = totals[key or name] = ShipmentProduct(name=name, quantity=0)
            if photo:
                try:
                    product.image = email_photo(photo)
                    product.image_name = f"product-{len(totals)}"
                except (OSError, ValueError):
                    logger.warning("Product photo of %s could not be converted for e-mail", name)
        product.quantity += quantity
    return [product for product in totals.values() if product.quantity > 0]


def box_count_from_plan(plan_result: dict[str, Any] | None) -> int:
    boxes = (plan_result or {}).get("boxes") or []
    return int((plan_result or {}).get("box_count") or len(boxes))


def pickup_date_label(picked_up_at: str | None) -> str:
    """"26/11/2026" in the server's time zone; today when the pickup is not recorded yet."""
    moment = datetime.now().astimezone()
    if picked_up_at:
        try:
            parsed = datetime.fromisoformat(picked_up_at)
            moment = parsed.astimezone() if parsed.tzinfo else parsed
        except ValueError:
            pass
    return moment.strftime("%d/%m/%Y")


def default_subject(po: str) -> str:
    return f"Your package has been picked up – PO {po}" if po else "Your package has been picked up"


def build_pickup_email(data: PickupEmailData, preview: bool = False) -> dict[str, Any]:
    """Plain-text and HTML bodies of the "Your order is on its way!" e-mail, plus the images the HTML uses.

    In the e-mail every image is a part of the message (cid:); the browser preview cannot load those,
    so with `preview=True` the same images are written inline as data URIs.
    """
    photos = {product.image_name: product.image for product in data.products if product.image and product.image_name}
    images: dict[str, tuple[bytes, str]] = {}

    def image_src(name: str) -> str:
        if name not in images:
            try:
                images[name] = (photos[name], "jpeg") if name in photos else (_asset_bytes(name), "png")
            except OSError:
                logger.warning("E-mail image %s is missing from %s", name, ASSETS_DIR)
                return ""
        content, subtype = images[name]
        if preview:
            return f"data:image/{subtype};base64," + base64.b64encode(content).decode("ascii")
        return cid_src(name)

    html = render_html(data, image_src)
    return {"text": render_text(data), "html": html, "images": images}


Sender = Callable[[SmtpConfig, EmailMessage], None]


def _smtp_send(config: SmtpConfig, message: EmailMessage) -> None:
    if config.port == 465:
        with smtplib.SMTP_SSL(config.host, config.port, timeout=TIMEOUT_SECONDS) as server:
            server.login(config.user, config.password)
            server.send_message(message)
        return
    with smtplib.SMTP(config.host, config.port, timeout=TIMEOUT_SECONDS) as server:
        server.starttls()
        server.login(config.user, config.password)
        server.send_message(message)


def send_pickup_email(
    recipients: list[str], subject: str, bodies: dict[str, str], attachments: list[Attachment],
    sender: Sender | None = None,
) -> tuple[str, str | None]:
    """Send the e-mail. Returns ('sent', None), ('skipped', reason) or ('failed', reason); never raises."""
    config = smtp_config()
    if config is None:
        return "skipped", "E-mail is not configured on the server (SMTP_USER / SMTP_PASSWORD)."
    message = EmailMessage()
    message["From"] = formataddr((SENDER_NAME, config.sender))
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message["Message-ID"] = make_msgid(domain=config.sender.split("@")[-1])
    message.set_content(bodies["text"])
    message.add_alternative(bodies["html"], subtype="html")
    # Logo and icons travel inside the message (referenced as cid:...), so they show without loading remote images.
    html_part = message.get_payload()[1]
    for name, (content, subtype) in sorted(bodies.get("images", {}).items()):
        html_part.add_related(content, maintype="image", subtype=subtype, cid=f"<{name}@{CID_DOMAIN}>")
    for attachment in attachments:
        maintype, _, subtype = attachment.content_type.partition("/")
        message.add_attachment(attachment.content, maintype=maintype, subtype=subtype or "octet-stream",
                               filename=attachment.filename)
    try:
        (sender or _smtp_send)(config, message)
    except smtplib.SMTPAuthenticationError:
        logger.warning("Pickup e-mail not sent: the mailbox rejected the login for %s", config.user)
        return "failed", "The mail server rejected the login. Check SMTP_USER and the app password."
    except Exception as error:  # Network/SMTP errors must not undo the pickup.
        logger.warning("Pickup e-mail not sent to %s: %s", ", ".join(recipients), error)
        return "failed", "The e-mail could not be sent. Try again in a moment."
    return "sent", None
