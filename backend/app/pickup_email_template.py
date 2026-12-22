"""HTML of the "Your order is on its way!" e-mail sent when the carrier picks up a package.

The design comes from docs/Email Template.html. E-mail clients (Gmail, Outlook) ignore flexbox, grid
and SVG, so the layout is rebuilt with tables and inline styles, and the logo and icons are PNGs
(backend/app/assets/email/) that travel inside the message. `image_src(name)` decides how they are
referenced: "cid:..." in the real e-mail, data URIs in the browser preview.

Optional footer details come from the environment (anything not set is left out):
  EMAIL_COMPANY_ADDRESS  address lines separated by "|"
  EMAIL_WEBSITE_URL, EMAIL_LINKEDIN_URL, EMAIL_INSTAGRAM_URL, EMAIL_PRIVACY_URL
"""
from __future__ import annotations

import html
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

ASSETS_DIR = Path(__file__).parent / "assets" / "email"

# Design tokens (docs/Email Template.html)
TEAL = "#0A6F8F"
CYAN = "#88E2FF"
ACCENT = "#30C5F4"
INK = "#10232B"
TEXT = "#3F4144"
MUTED = "#58595B"
SUBTLE = "#6B7075"
LINE = "#D5DDE2"
CARD_LINE = "#E1E7EB"
QTY_BG = "#DDF4FC"
PAGE = "#F4F7F9"
OUTER = "#C9D3DA"   # backdrop around the e-mail, dark enough for the white card to stand out
CARD_RADIUS = 20
BADGE = "#91BECD"  # white at 55 % over the teal hero, as a solid colour
FOOTER_TEXT = "#B7C4CB"
SOCIAL_RING = "#2E4A57"
# Web font first; where a client blocks web fonts (Gmail), the closest system font: San Francisco / Avenir Next
# on macOS and iOS, Segoe UI on Windows.
BODY = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
DISPLAY = "'Exo 2', 'Avenir Next', Avenir, 'Segoe UI', 'Trebuchet MS', Arial, sans-serif"

# The two fonts of the design (variable fonts: one file per family covers every weight).
FONT_FILES = {
    "Exo 2": "https://fonts.gstatic.com/s/exo2/v26/7cHmv4okm5zmbtYoK-4W4nIp.woff2",
    "Inter": "https://fonts.gstatic.com/s/inter/v20/UcC73FwrK3iLTeHuS_nVMrMxCp50SjIa1ZL7W0Q5nw.woff2",
}
GOOGLE_FONTS_CSS = ("https://fonts.googleapis.com/css2?family=Exo+2:wght@600;700;800"
                    "&family=Inter:wght@400;500;600;700&display=swap")

# Fonts and mobile rules live in two separate <style> blocks: a client that rejects one block
# (Gmail drops @font-face) still applies the other.
FONT_CSS = "".join(
    f"@font-face{{font-family:'{family}';font-style:normal;font-weight:100 900;font-display:swap;"
    f"src:url({url}) format('woff2');}}"
    for family, url in FONT_FILES.items()
)
MOBILE_CSS = """
@media screen and (max-width:600px){
  .wrap{width:100% !important}
  .backdrop{padding:16px 8px 24px !important}
  .wrap{border-radius:14px !important}
  .round-top{border-radius:14px 14px 0 0 !important}
  .round-bottom{border-radius:0 0 14px 14px !important}
  .hero{padding:34px 16px 32px !important}
  .hero-title{font-size:40px !important;line-height:1 !important}
  .hero-dear{font-size:22px !important}
  .hero-intro{font-size:15px !important;line-height:1.6 !important}
  .card-pad{padding:18px 14px !important}
  .pill-customer{font-size:21px !important;padding:14px 12px !important}
  .pill{padding:14px 8px !important}
  .pill-value{font-size:19px !important}
  .pill-count{font-size:24px !important}
  .pill-icon{padding-right:8px !important}
  .tracker{padding:24px 6px 28px !important}
  .step-label{font-size:11px !important}
  .section{padding:26px 10px 4px !important}
  .section-title{font-size:20px !important}
  .product{max-width:50% !important}
  .note-wrap{padding:16px 16px 0 !important}
  .tips{padding:20px 16px 4px !important}
  .tip{display:block !important;width:100% !important;padding:0 0 26px !important}
  .signoff{padding:20px 20px 36px !important}
  .footer{padding:8px 20px 32px !important}
}"""

ImageSrc = Callable[[str], str]

DHL_TRACKING_URL = "https://mydhl.express.dhl/mt/en/tracking.html#/results?id="


def tracking_url(courier: str, tracking: str) -> str:
    """Public tracking page of a shipment (same carriers as the Export page); '' without a tracking number."""
    number = (tracking or "").strip()
    if not number:
        return ""
    code = quote(number, safe="")
    carrier = (courier or "").strip().lower()
    if carrier.startswith("dhl"):
        return DHL_TRACKING_URL + code
    if carrier == "tnt":
        return f"https://www.tnt.com/express/en_gc/site/shipping-tools/tracking.html?searchType=con&cons={code}"
    if carrier == "ups":
        return f"https://www.ups.com/track?tracknum={code}"
    return f"https://t.17track.net/en#nums={code}"


@dataclass
class ShipmentProduct:
    name: str
    quantity: int
    # Photo from the catalog (product_images), already converted for e-mail (JPEG); empty when there is none.
    image: bytes = b""
    # Name of the image inside the message (cid) / preview.
    image_name: str = ""


@dataclass
class PickupEmailData:
    customer: str
    po: str
    courier: str
    tracking: str
    picked_up_on: str
    box_count: int
    products: list[ShipmentProduct] = field(default_factory=list)
    note: str = ""


def asset_names() -> list[str]:
    return sorted(path.stem for path in ASSETS_DIR.glob("*.png"))


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _env_url(name: str) -> str:
    """Only http(s) links from the configuration are used."""
    value = os.getenv(name, "").strip()
    return value if value.startswith(("https://", "http://")) else ""


def _img(src: ImageSrc, name: str, width: int, height: int, alt: str = "", style: str = "") -> str:
    return (f'<img src="{_esc(src(name))}" width="{width}" height="{height}" alt="{_esc(alt)}" '
            f'style="display:block;width:{width}px;height:{height}px;border:0;outline:none;text-decoration:none;{style}">')


def _spacer(height: int, colspan: int = 1) -> str:
    return f'<tr><td colspan="{colspan}" height="{height}" style="height:{height}px;font-size:0;line-height:0">&nbsp;</td></tr>'


def _summary_value(label: str, value: str) -> str:
    return (f'<td width="48%" valign="middle" class="pill" style="background:{CYAN};border-radius:15px;padding:18px 16px;text-align:center">'
            f'<div style="font-family:{BODY};font-size:12px;font-weight:500;line-height:1.4;letter-spacing:.5px;color:{TEAL}">{_esc(label)}</div>'
            f'<div class="pill-value" style="margin-top:6px;font-family:{DISPLAY};font-size:24px;font-weight:700;line-height:1.2;color:{INK};word-break:break-word">{_esc(value)}</div></td>')


def _summary_count(src: ImageSrc, icon: str, value: str, label: str) -> str:
    return (f'<td width="48%" valign="middle" class="pill" style="background:{CYAN};border-radius:15px;padding:16px 16px">'
            f'<table role="presentation" cellpadding="0" cellspacing="0" align="center"><tr>'
            f'<td valign="middle" class="pill-icon" style="padding-right:14px">{_img(src, icon, 22, 22)}</td>'
            f'<td valign="middle" style="text-align:center"><div class="pill-count" style="font-family:{DISPLAY};font-size:30px;font-weight:800;line-height:1;color:{INK}">{_esc(value)}</div>'
            f'<div style="margin-top:4px;font-family:{BODY};font-size:12px;font-weight:400;line-height:1.3;color:{TEAL}">{_esc(label)}</div></td>'
            f'</tr></table></td>')


def _tracker(src: ImageSrc) -> str:
    """Packed ✓ → Picked up (current) → In transit → Delivered. Every dot is 30px so lines and labels align."""
    steps = [("Packed", "done"), ("Picked up", "current"), ("In transit", "todo"), ("Delivered", "todo")]
    cells = []
    for index, (label, state) in enumerate(steps):
        if state == "done":
            dot = (f'<div style="width:30px;height:23px;padding-top:7px;border-radius:50%;background:{INK}">'
                   f'{_img(src, "icon-check", 16, 16, style="margin:0 auto")}</div>')
        elif state == "current":
            # The 6px halo of the design, as a soft ring around the accent dot.
            dot = (f'<div style="width:30px;height:23px;padding-top:7px;border-radius:50%;background:{ACCENT};box-shadow:0 0 0 6px #CBF0FC">'
                   f'{_img(src, "icon-truck", 16, 16, style="margin:0 auto")}</div>')
        else:
            dot = f'<div style="width:24px;height:24px;border-radius:50%;background:#FFFFFF;border:3px solid {LINE}"></div>'
        left = "transparent" if index == 0 else (INK if index == 1 else LINE)
        right = "transparent" if index == len(steps) - 1 else (INK if index == 0 else LINE)
        bar = '<div style="height:3px;line-height:3px;font-size:0;background:{0}">&nbsp;</div>'
        weight, color = {"done": (600, INK), "current": (700, INK), "todo": (500, SUBTLE)}[state]
        cells.append(
            f'<td width="25%" valign="top" style="text-align:center">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            f'<td valign="middle">{bar.format(left)}</td>'
            f'<td width="30" valign="middle">{dot}</td>'
            f'<td valign="middle">{bar.format(right)}</td></tr></table>'
            f'<div class="step-label" style="margin-top:10px;font-family:{BODY};font-size:12px;font-weight:{weight};line-height:1.3;color:{color}">{label}</div></td>')
    return "".join(cells)


def _product_card(src: ImageSrc, product: ShipmentProduct) -> str:
    if product.image and product.image_name:
        picture = (f'<img src="{_esc(src(product.image_name))}" width="145" height="145" alt="{_esc(product.name)}" '
                   f'style="display:block;width:100%;max-width:145px;height:auto;border:0;border-radius:12px;background:#FFFFFF">')
    else:
        # No photo yet: a soft tile with a product icon, so the grid keeps its shape.
        picture = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
                   f'<td height="145" align="center" valign="middle" style="height:145px;background:{QTY_BG};border-radius:12px">'
                   f'{_img(src, "icon-bottle", 44, 44, product.name)}</td></tr></table>')
    return (f'<td valign="top" style="padding:6px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
            f'style="background:#FFFFFF;border:1px solid {CARD_LINE};border-radius:18px">'
            f'<tr><td style="padding:10px 10px 0">{picture}</td></tr>'
            f'<tr><td height="36" valign="top" style="padding:10px 16px 0;height:36px;font-family:{DISPLAY};font-size:15px;font-weight:700;line-height:1.2;color:{INK}">{_esc(product.name)}</td></tr>'
            f'<tr><td style="padding:8px 16px 16px"><span style="display:inline-block;background:{QTY_BG};color:{INK};'
            f'border-radius:999px;padding:4px 10px;font-family:{BODY};font-size:12px;font-weight:600;line-height:1.4">Qty: {product.quantity}</span></td></tr>'
            f'</table></td>')


def _products(src: ImageSrc, products: list[ShipmentProduct]) -> str:
    """Cards flow 3 per row (174 px each) and 2 per row on phones (.product max-width 50 %).

    Outlook for Windows ignores inline-block widths, so it gets the same cards in a fixed 3-column table
    through conditional comments.
    """
    cards = []
    for index, product in enumerate(products):
        opens_row = index % 3 == 0
        cards.append(
            ('<!--[if mso]><tr><![endif]-->' if opens_row else '')
            + '<!--[if mso]><td width="174" valign="top"><![endif]-->'
            + f'<div class="product" style="display:inline-block;width:100%;max-width:174px;vertical-align:top;font-size:14px">'
            + f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{_product_card(src, product)}</tr></table></div>'
            + '<!--[if mso]></td><![endif]-->'
            + ('<!--[if mso]></tr><![endif]-->' if index % 3 == 2 or index == len(products) - 1 else ''))
    units = sum(product.quantity for product in products)
    items = len(products)
    return (f'<tr><td class="section" style="padding:32px 34px 8px">'
            f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>'
            f'<td class="section-title" style="padding:0 6px;font-family:{DISPLAY};font-size:22px;font-weight:700;line-height:1.2;color:{INK}">In this shipment</td>'
            f'<td align="right" style="padding:0 6px;font-family:{BODY};font-size:13px;font-weight:600;line-height:1.2;color:{MUTED}">{units} units &middot; {items} {"item" if items == 1 else "items"}</td>'
            f'</tr></table>'
            f'<div style="margin-top:14px;font-size:0;line-height:0;text-align:left">'
            f'<!--[if mso]><table role="presentation" width="522" cellpadding="0" cellspacing="0"><![endif]-->'
            f'{"".join(cards)}'
            f'<!--[if mso]></table><![endif]-->'
            f'</div></td></tr>')


def _tip(src: ImageSrc, icon: str, title: str, text: str) -> str:
    return (f'<td width="50%" valign="top" class="tip" style="padding:0 14px;text-align:center">'
            f'{_img(src, icon, 44, 44, style="margin:0 auto")}'
            f'<div style="margin-top:10px;font-family:{DISPLAY};font-size:17px;font-weight:700;line-height:1.3;color:{INK}">{_esc(title)}</div>'
            f'<div style="margin-top:10px;font-family:{BODY};font-size:14px;font-weight:400;line-height:1.55;color:{MUTED}">{_esc(text)}</div></td>')


def _footer(src: ImageSrc) -> str:
    address = [line.strip() for line in os.getenv("EMAIL_COMPANY_ADDRESS", "").split("|") if line.strip()]
    socials = [(url, icon, label) for url, icon, label in (
        (_env_url("EMAIL_WEBSITE_URL"), "social-web", "Website"),
        (_env_url("EMAIL_LINKEDIN_URL"), "social-linkedin", "LinkedIn"),
        (_env_url("EMAIL_INSTAGRAM_URL"), "social-instagram", "Instagram"),
    ) if url]
    privacy = _env_url("EMAIL_PRIVACY_URL")
    parts = [f'<div style="padding:24px 0 6px">{_img(src, "logo-dark", 124, 51, "Thought3D", "margin:0 auto")}</div>']
    if address:
        parts.append(f'<div style="margin-top:14px;font-family:{BODY};font-size:13px;font-weight:400;line-height:1.6;color:{FOOTER_TEXT}">'
                     + "<br>".join(_esc(line) for line in address) + "</div>")
    if socials:
        # Phones need a 44 px target that is the link itself: the whole circle is the <a>, the icon inside
        # is centred with line-height (no padding, which some apps drop) and ignores taps, so the Gmail app
        # does not open it in its image viewer instead of following the link.
        links = "".join(
            f'<td style="padding:0 6px">'
            f'<a href="{_esc(url)}" target="_blank" rel="noopener" title="{label}" aria-label="{label}" '
            f'style="display:block;width:44px;height:44px;line-height:44px;text-align:center;'
            f'border:1.5px solid {SOCIAL_RING};border-radius:50%;box-sizing:border-box;text-decoration:none;color:#FFFFFF">'
            f'<img src="{_esc(src(icon))}" width="18" height="18" alt="{label}" '
            f'style="display:inline-block;width:18px;height:18px;border:0;vertical-align:middle;pointer-events:none"></a></td>'
            for url, icon, label in socials)
        parts.append(f'<table role="presentation" cellpadding="0" cellspacing="0" align="center" style="margin-top:14px"><tr>{links}</tr></table>')
        # The same links as text: every mail app follows a text link, whatever it does with images.
        text_links = ' <span style="color:#5D7480">&middot;</span> '.join(
            f'<a href="{_esc(url)}" target="_blank" rel="noopener" style="color:#FFFFFF;text-decoration:underline;'
            f'display:inline-block;padding:10px 4px">{label}</a>'
            for url, _icon, label in socials)
        parts.append(f'<div class="social-text" style="margin-top:4px;font-family:{BODY};font-size:12px;line-height:1.4;color:{FOOTER_TEXT}">{text_links}</div>')
    if privacy:
        parts.append(f'<div style="margin-top:14px;font-family:{BODY};font-size:12px;font-weight:400;line-height:1.4"><a href="{_esc(privacy)}" style="color:#FFFFFF">Privacy policy</a></div>')
    return "".join(parts)


def _tracking_html(data: PickupEmailData) -> str:
    """The tracking number as a link to the carrier's tracking page, so the client can follow the parcel."""
    url = tracking_url(data.courier, data.tracking)
    if not url:
        return _esc(data.tracking or "Will be shared soon")
    return (f'<a href="{_esc(url)}" target="_blank" rel="noopener" title="Track this shipment" '
            f'style="color:{TEAL};text-decoration:underline;display:inline-block;padding:4px 0">{_esc(data.tracking.strip())}</a>'
            f'<span style="font-family:{BODY};font-size:12px;font-weight:500;letter-spacing:0;color:{MUTED}">&nbsp;&nbsp;Track &rsaquo;</span>')


def render_html(data: PickupEmailData, image_src: ImageSrc) -> str:
    src = image_src
    customer = data.customer or "there"
    courier = data.courier or "our carrier"
    order = f"order {_esc(data.po)}" if data.po else "your order"
    when = f"on {_esc(data.picked_up_on)}" if data.picked_up_on else "today"
    boxes_word = "Box" if data.box_count == 1 else "Boxes"
    products_word = "Product" if len(data.products) == 1 else "Products"
    check_text = (f"Check that all {data.box_count} {'box is' if data.box_count == 1 else 'boxes are'} there"
                  if data.box_count else "Check that everything is there")
    note = (
        f'<tr><td class="note-wrap" style="padding:16px 40px 0"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="background:#FFFFFF;border:1px solid {CARD_LINE};border-left:4px solid {TEAL};border-radius:12px"><tr>'
        f'<td style="padding:16px 18px;font-family:{BODY};font-size:15px;font-weight:400;line-height:1.6;color:{TEXT};white-space:pre-wrap">{_esc(data.note.strip())}</td>'
        f'</tr></table></td></tr>'
    ) if data.note.strip() else ""

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<title>Thought3D &middot; Order picked up by courier</title>
<link href="{_esc(GOOGLE_FONTS_CSS)}" rel="stylesheet">
<style>{FONT_CSS}</style>
<style>{MOBILE_CSS}</style>
</head>
<body style="margin:0;padding:0;background:{OUTER}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{_esc(data.po and f'Order {data.po} ' or 'Your order ')}was picked up by {_esc(courier)}.</div>
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:{OUTER}"><tr><td align="center" class="backdrop" style="padding:40px 16px 48px">
<table role="presentation" class="wrap" width="600" cellpadding="0" cellspacing="0" style="width:100%;max-width:600px;background:{PAGE};font-family:{BODY};color:{TEXT};border:1px solid #B7C3CB;border-radius:{CARD_RADIUS}px;border-collapse:separate;overflow:hidden;box-shadow:0 8px 28px rgba(16,35,43,0.18)">

<tr><td align="center" class="round-top" style="background:#FFFFFF;height:84px;padding:12px 0 4px;border-radius:{CARD_RADIUS}px {CARD_RADIUS}px 0 0">{_img(src, "logo-light", 140, 57, "Thought3D", "margin:0 auto")}</td></tr>

<tr><td align="center" class="hero" style="background:{TEAL};padding:48px 40px 48px;text-align:center">
  <table role="presentation" cellpadding="0" cellspacing="0" align="center"><tr><td style="background:{BADGE};border-radius:999px;padding:8px 16px;font-family:{DISPLAY};font-size:13px;font-weight:700;line-height:1.2;letter-spacing:3px;text-transform:uppercase;color:{INK}">Shipping update</td></tr></table>
  <h1 class="hero-title" style="margin:20px 0 0;font-family:{DISPLAY};font-size:58px;font-weight:800;line-height:0.98;letter-spacing:-1px;color:#FFFFFF">Your order<br>is on its way!</h1>
  <p class="hero-dear" style="margin:20px 0 0;font-family:{DISPLAY};font-size:26px;font-weight:800;line-height:1.1;letter-spacing:-.5px;color:#FFFFFF">Dear {_esc(customer)}</p>
  <p class="hero-intro" style="margin:20px auto 0;max-width:500px;font-family:{BODY};font-size:16px;font-weight:700;line-height:1.65;color:#FFFFFF">We&rsquo;re happy to confirm that {order} was picked up {when} by {_esc(courier)}. Here&rsquo;s everything that&rsquo;s travelling your way. Every mile from here brings it closer to your workshop.</p>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:28px;background:#FFFFFF;border-radius:24px;text-align:left">
  <tr><td class="card-pad" style="padding:28px">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td style="font-family:{DISPLAY};font-size:13px;font-weight:700;line-height:1.3;letter-spacing:2.5px;text-transform:uppercase;color:{TEAL}">Shipment summary</td>
      <td align="right" style="font-family:{BODY};font-size:12px;font-weight:400;line-height:1.3;color:{INK}">Picked up {_esc(data.picked_up_on)}</td>
    </table>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:12px"><tr>
      {_summary_value("Purchase order (PO)", data.po or "—")}<td width="4%">&nbsp;</td>{_summary_value("Courier", data.courier or "—")}
    </tr>{_spacer(12, 3)}<tr>
      {_summary_count(src, "icon-box", str(data.box_count or "—"), boxes_word)}<td width="4%">&nbsp;</td>{_summary_count(src, "icon-bottle", str(len(data.products) or "—"), products_word)}
    </tr></table>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:20px;border-top:1px solid {LINE}"><tr><td style="padding-top:18px">
      <div style="font-family:{BODY};font-size:12px;font-weight:400;line-height:1.3;color:{INK}">Tracking number</div>
      <div style="margin-top:4px;font-family:{DISPLAY};font-size:16px;font-weight:600;line-height:1.4;letter-spacing:1px;color:{INK}">{_tracking_html(data)}</div>
    </td></tr></table>
  </td></tr></table>
</td></tr>

<tr><td class="tracker" style="background:#FFFFFF;padding:32px 28px 36px">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>{_tracker(src)}</tr></table>
</td></tr>

{_products(src, data.products) if data.products else ""}
{note}

<tr><td align="center" style="padding:36px 0 8px">{_img(src, "wave", 150, 14, style="margin:0 auto")}</td></tr>

<tr><td class="tips" style="padding:24px 34px 8px"><table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
  {_tip(src, "tip-box", "When it arrives", check_text + " and the packaging is intact before signing for delivery.")}
  {_tip(src, "tip-chat", "Any questions?", "Just reply to this email with your PO number and our team will be glad to help.")}
</tr></table></td></tr>

<tr><td align="center" class="signoff" style="padding:36px 48px 48px;font-family:{BODY};font-size:15px;font-weight:400;line-height:1.6;color:{TEXT}">Thank you for trusting us.<br><strong style="color:{INK}">The Thought3D team</strong></td></tr>

<tr><td align="center" class="footer round-bottom" style="background:{INK};padding:8px 48px 40px;text-align:center;border-radius:0 0 {CARD_RADIUS}px {CARD_RADIUS}px">{_footer(src)}</td></tr>

</table>
</td></tr></table>
</body></html>"""


def render_text(data: PickupEmailData) -> str:
    lines = ["YOUR ORDER IS ON ITS WAY!", "", f"Dear {data.customer or 'customer'},", "",
             f"We're happy to confirm that {'order ' + data.po if data.po else 'your order'} was picked up "
             f"{'on ' + data.picked_up_on if data.picked_up_on else 'today'} by {data.courier or 'our carrier'}.",
             "", "SHIPMENT SUMMARY",
             f"Purchase order (PO): {data.po or '—'}",
             f"Courier: {data.courier or '—'}",
             f"Boxes: {data.box_count or '—'}",
             f"Products: {len(data.products) or '—'}",
             f"Tracking number: {data.tracking or 'Will be shared soon'}"]
    if tracking_url(data.courier, data.tracking):
        lines.append(f"Track your shipment: {tracking_url(data.courier, data.tracking)}")
    if data.products:
        units = sum(product.quantity for product in data.products)
        lines += ["", f"IN THIS SHIPMENT ({units} units · {len(data.products)} items)"]
        lines += [f"- {product.name}: {product.quantity}" for product in data.products]
    if data.note.strip():
        lines += ["", data.note.strip()]
    lines += ["", "When it arrives: check that all boxes are there and the packaging is intact before signing for delivery.",
              "Any questions? Just reply to this email with your PO number and our team will be glad to help.",
              "", "Thank you for trusting us.", "The Thought3D team"]
    return "\n".join(lines)
