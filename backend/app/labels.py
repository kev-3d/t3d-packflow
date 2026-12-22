"""Box labels: one 4 x 6 in portrait page per box (standard label-printer stock), Thought3D branded."""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.units import cm, inch
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as pdf_canvas

from .country_style import FLAGS_DIR, country_code, country_color, flag_path as _flag_path  # noqa: F401
from .shipping_docs import LOGO_PATH, NAVY

LABEL_SIZE = (4 * inch, 6 * inch)  # 101.6 x 152.4 mm portrait, fed by thermal label printers
INK = colors.HexColor("#171717")
SOFT = colors.HexColor("#5C6B7A")


def _clip(text: Any, limit_pt: float, font: str, size: float) -> str:
    """Single-line text cut to ``limit_pt`` points with an ellipsis (contents list only)."""
    text = " ".join(str(text or "").split())
    if stringWidth(text, font, size) <= limit_pt:
        return text
    while text and stringWidth(text + "…", font, size) > limit_pt:
        text = text[:-1]
    return text.rstrip() + "…"


def _pill(c: pdf_canvas.Canvas, text: str, x: float, y: float, fill=INK, size: float = 7) -> float:
    """Rounded tag with white text; (x, y) is its bottom-left corner. Returns its width."""
    height = size * 1.75
    c.setFont("Helvetica-Bold", size)
    width = c.stringWidth(text, "Helvetica-Bold", size) + size * 1.6
    c.setFillColor(fill)
    c.roundRect(x, y, width, height, height / 2, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.drawString(x + size * 0.8, y + height * 0.3, text)
    return width


def wrap_text(text: str, font: str, size: float, width: float) -> list[str]:
    """Word-wrap ``text`` to ``width`` points; words longer than a line are split. Nothing is cut."""
    out: list[str] = []
    for raw in (text or "").splitlines() or [""]:
        line = ""
        for word in raw.split():
            while stringWidth(word, font, size) > width:  # e.g. long e-mail addresses
                cut = len(word)
                while cut > 1 and stringWidth(word[:cut], font, size) > width:
                    cut -= 1
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:cut])
                word = word[cut:]
            candidate = f"{line} {word}".strip()
            if line and stringWidth(candidate, font, size) > width:
                out.append(line)
                line = word
            else:
                line = candidate
        if line:
            out.append(line)
    return out


PARTY_HEAD = 14  # tag row height


def _party_layout(name: str, address: list[str], width: float, size: float) -> tuple[list[str], list[str], float]:
    name_lines = wrap_text(name, "Helvetica-Bold", size + 1.5, width)
    address_lines = [l for line in address for l in wrap_text(line, "Courier", size, width)]
    return name_lines, address_lines, _party_height(len(name_lines), len(address_lines), size)


def _party_height(names: int, addresses: int, size: float) -> float:
    """Exact drawn height of a FROM / TO block: tag row down to the last line's descender."""
    steps = [size + 3.2] * names + [size + 2] * addresses
    return PARTY_HEAD + 3 + size + sum(steps[:-1]) + 0.3 * size


def _party(c: pdf_canvas.Canvas, label: str, name_lines: list[str], address_lines: list[str],
           x: float, top: float, size: float, tag_fill=INK, flag: Path | None = None,
           flag_text: str = "", right_edge: float = 0) -> float:
    """FROM / TO block: tag (+ flag and country) row, full name, full address. Returns the y below it."""
    tag = _pill(c, label, x, top - 12.25, tag_fill)
    if flag:
        flag_h = 12.5
        flag_x = x + tag + 5
        c.drawImage(str(flag), flag_x, top - 12.5, height=flag_h, width=flag_h * 1.5,
                    preserveAspectRatio=True, anchor="w", mask="auto")
        c.setStrokeColor(colors.HexColor("#C9CED6"))
        c.setLineWidth(0.3)
        c.rect(flag_x, top - 12.5, flag_h * 1.5, flag_h, stroke=1, fill=0)
        if flag_text:
            text_x = flag_x + flag_h * 1.5 + 5
            font_size = 9
            while font_size > 5 and stringWidth(flag_text, "Helvetica-Bold", font_size) > right_edge - text_x:
                font_size -= 0.25
            c.setFillColor(tag_fill)
            c.setFont("Helvetica-Bold", font_size)
            c.drawString(text_x, top - 9.5, flag_text)
    y = top - PARTY_HEAD - 3 - size
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", size + 1.5)
    for line in name_lines:
        c.drawString(x, y, line)
        y -= size + 3.2
    c.setFont("Courier", size)
    for line in address_lines:
        c.drawString(x, y, line)
        y -= size + 2
    return top - _party_height(len(name_lines), len(address_lines), size)


def render_box_labels_pdf(shipment: dict[str, Any], box_number: int | None = None) -> bytes:
    """One label per box, or only ``box_number``. Raises ValueError for a box not in the plan."""
    boxes = shipment["boxes"]
    if box_number is not None:
        boxes = [b for b in boxes if b["sequence"] == box_number]
        if not boxes:
            raise ValueError(f"Box {box_number} is not in this packing plan.")
    W, H = LABEL_SIZE
    m, pad = 0.25 * cm, 8            # outer margin, inner padding
    left, right, top, bottom = m + pad, W - m - pad, H - m - pad, m + pad
    inner = right - left
    total = shipment["totals"]["boxes"]
    consignee = shipment["consignee"]
    exporter = shipment["exporter"]
    origin = country_code(exporter.get("country_of_origin", ""))
    destination = country_code(shipment.get("destination", ""))
    accent = country_color(destination)  # one color per destination country
    band_h = 15

    # FROM / TO content is the same on every label of the shipment.
    from_address = [", ".join(l.strip().rstrip(",") for l in (exporter.get("address") or "").splitlines() if l.strip())]
    from_address += [v for v in (exporter.get("contact"), exporter.get("phone")) if v]
    to_address = [l.strip() for l in (consignee.get("address") or "").splitlines() if l.strip()]
    to_address += [v for v in (consignee.get("contact") and f"Attn: {consignee['contact']}",
                               consignee.get("phone"), consignee.get("email")) if v]
    from_name, to_name = exporter["company"], consignee.get("name") or shipment["client"]

    stream = BytesIO()
    c = pdf_canvas.Canvas(stream, pagesize=LABEL_SIZE)
    c.setTitle(f"Box labels - {shipment['order_number']}")
    c.setAuthor(exporter["company"])

    for box in boxes:
        c.setStrokeColor(INK)
        c.setLineWidth(1.2)
        c.roundRect(m, m, W - 2 * m, H - 2 * m, 6, stroke=1, fill=0)
        c.setLineWidth(0.8)

        # --- Header: logo + brand | order no. and date ------------------------------------
        x = left
        if LOGO_PATH.exists():
            c.drawImage(str(LOGO_PATH), x - 2, top - 27, width=27, height=27, mask="auto")
            x += 27
        c.setFillColor(NAVY)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(x, top - 14, "THOUGHT3D.")
        c.setFillColor(SOFT)
        c.setFont("Helvetica", 6.5)
        c.drawString(x + 0.5, top - 24, f"{exporter['company']} · {exporter.get('country_of_origin') or ''}".upper())
        c.setFillColor(INK)
        c.setFont("Courier", 7)
        c.drawRightString(right - stringWidth(shipment["order_number"], "Courier-Bold", 7.5) - 4, top - 11, "Order No.")
        c.drawRightString(right - stringWidth(shipment["order_date"] or "-", "Courier-Bold", 7.5) - 4, top - 23, "Date.")
        c.setFont("Courier-Bold", 7.5)
        c.drawRightString(right, top - 11, shipment["order_number"])
        c.drawRightString(right, top - 23, shipment["order_date"] or "-")
        header_bottom = top - 34

        # --- Box number (country color) | gross weight, size and box type -----------------
        row_top, row_h = header_bottom - 2, 64
        block_w = inner * 0.45
        c.setFillColor(accent)
        c.roundRect(left, row_top - row_h, block_w, row_h, 6, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica", 8)
        c.drawCentredString(left + block_w / 2, row_top - 16, "BOX")
        number = f"{box['sequence']} / {total}"
        size = 32
        while size > 16 and stringWidth(number, "Helvetica-Bold", size) > block_w - 12:
            size -= 1
        c.setFont("Helvetica-Bold", size)
        c.drawCentredString(left + block_w / 2, row_top - 50, number)

        wx = left + block_w + 10
        weight = f"{box['gross_weight_kg']:.2f}"
        size = 32
        while size > 18 and stringWidth(weight, "Helvetica-Bold", size) + 22 > right - wx:
            size -= 1
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", size)
        c.drawString(wx, row_top - 30, weight)
        c.setFont("Helvetica-Bold", 12)
        c.drawString(wx + stringWidth(weight, "Helvetica-Bold", size) + 2, row_top - 30, "kg")
        c.setFillColor(SOFT)
        c.setFont("Helvetica", 7)
        c.drawString(wx, row_top - 41, "GROSS WEIGHT")
        dims = " x ".join(f"{v:g}" for v in box["dimensions_cm"])
        c.setFillColor(INK)
        c.setFont("Courier", 7)
        c.drawString(wx, row_top - 53, _clip(f"{dims} cm", right - wx, "Courier", 7))
        c.drawString(wx, row_top - 62, _clip(f"Box {box['box_code']}", right - wx, "Courier", 7))
        contents_top = row_top - row_h - 8
        c.setStrokeColor(INK)
        c.line(m, contents_top, W - m, contents_top)

        # --- FROM / TO (bottom up, printed in full: the font shrinks until they fit) -------
        party_room = (contents_top - (bottom + band_h + 6)) - 70  # keep at least ~5 contents lines
        gap = 7
        for party_size in (7.5, 7.0, 6.5, 6.0, 5.5, 5.0, 4.5, 4.0):
            from_layout = _party_layout(from_name, from_address, inner, party_size)
            to_layout = _party_layout(to_name, to_address, inner, party_size)
            if from_layout[2] + to_layout[2] + gap <= party_room:
                break
        parties_h = from_layout[2] + to_layout[2] + gap
        parties_top = bottom + band_h + 6 + parties_h
        y = _party(c, "FROM", from_layout[0], from_layout[1], left, parties_top, party_size)
        _party(c, "TO", to_layout[0], to_layout[1], left, y - gap, party_size, tag_fill=accent,
               flag=_flag_path(destination), flag_text=(shipment.get("destination") or "").upper(),
               right_edge=right)
        divider = parties_top + 7
        c.setStrokeColor(INK)
        c.setLineWidth(0.8)
        c.line(m, divider, W - m, divider)

        # --- Contents: as many lines as fit between the box row and FROM -------------------
        _pill(c, "CONTENTS", left, contents_top - 20)
        units = sum(l["quantity"] for l in box["lines"])
        c.setFillColor(SOFT)
        c.setFont("Courier", 7)
        c.drawRightString(right, contents_top - 16, f"{units} units")
        step, list_top = 9.5, contents_top - 32
        max_lines = max(1, int((list_top - (divider + 6)) // step) + 1)
        lines = box["lines"]
        shown = lines if len(lines) <= max_lines else lines[: max_lines - 1]
        y = list_top
        for line in shown:
            qty = f"{line['quantity']}x "
            qty_w = stringWidth(qty, "Courier-Bold", 7.5)
            c.setFillColor(INK)
            c.setFont("Courier-Bold", 7.5)
            c.drawString(left, y, qty)
            text = f"{line['code']} {line['description']}" if line["code"] else line["description"]
            c.setFont("Courier", 7.5)
            c.drawString(left + qty_w, y, _clip(text, inner - qty_w, "Courier", 7.5))
            y -= step
        if len(shown) < len(lines):
            c.setFillColor(SOFT)
            c.setFont("Courier-Oblique", 7)
            c.drawString(left, y, f"+{len(lines) - len(shown)} more line(s) - see packing list")

        # --- Footer band -----------------------------------------------------------------
        c.setFillColor(accent)
        c.roundRect(left, bottom, inner, band_h, 4, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Courier-Bold", 7.5)
        c.drawCentredString((left + right) / 2, bottom + 4.8,
                            f"{origin} > {destination} · BOX {box['sequence']} OF {total} · HANDLE WITH CARE")
        c.showPage()
    c.save()
    return stream.getvalue()
