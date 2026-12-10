import os
import re
import smtplib
import unittest
from io import BytesIO
from unittest import mock

from PIL import Image

from app import email_notify
from app.email_notify import Attachment
from app.pickup_email_template import asset_names

# Fake credentials: tests never connect to a mail server. Never put a real password here.
SMTP_ENV = {"SMTP_USER": "shipping@thought3d.com", "SMTP_PASSWORD": "app-password"}

def webp_photo(color=(200, 30, 60, 255), size=(600, 400)) -> bytes:
    """A catalog-style photo: WebP with a transparent margin, like the ones stored in product_images."""
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    image.paste(Image.new("RGBA", (size[0] // 2, size[1] // 2), color), (size[0] // 4, size[1] // 4))
    out = BytesIO(); image.save(out, format="WEBP"); return out.getvalue()


# Plans store the product id in "sku"; photos are keyed by id, SKU and lower-case name.
PHOTOS = {"PP": webp_photo()}

PLAN = {"box_count": 2, "boxes": [
    {"box_code": "B40", "items": [{"sku": "PP", "name": "Magigoo PP", "quantity": 20}, {"sku": "PC", "name": "Magigoo PC", "quantity": 25}]},
    {"box_code": "B20", "items": [{"sku": "PP", "name": "Magigoo PP", "quantity": 5}]},
]}


class EmailContentTest(unittest.TestCase):
    def data(self, **overrides):
        products = email_notify.products_from_plan(PLAN, [], PHOTOS)
        values = dict(customer="Fbrc8 <LLC>", po="PO-7001", courier="DHL", tracking="4829174630",
                      picked_up_on="26 Nov 2026", box_count=email_notify.box_count_from_plan(PLAN), products=products, note="Thanks!")
        return email_notify.PickupEmailData(**{**values, **overrides})

    def test_products_are_totalled_across_boxes_with_photos(self):
        products = email_notify.products_from_plan(PLAN, [], PHOTOS)
        self.assertEqual([(p.name, p.quantity, bool(p.image)) for p in products], [("Magigoo PP", 25, True), ("Magigoo PC", 25, False)])
        self.assertEqual(email_notify.box_count_from_plan(PLAN), 2)
        # The photo is converted for e-mail: a square JPEG on white, sharp at 2x.
        with Image.open(BytesIO(products[0].image)) as photo:
            self.assertEqual((photo.format, photo.size), ("JPEG", (email_notify.PHOTO_SIDE, email_notify.PHOTO_SIDE)))
            self.assertEqual(photo.getpixel((2, 2)), (255, 255, 255))  # transparent margin became white

    def test_photos_match_by_name_and_po_lines(self):
        by_name = email_notify.products_from_plan({"boxes": [{"items": [{"sku": "99", "name": "Magigoo PC", "quantity": 3}]}]},
                                                  [], {"magigoo pc": webp_photo()})
        self.assertTrue(by_name[0].image)
        from_po = email_notify.products_from_plan(None, [{"quantity": 4, "description": "PC", "product_id": 28,
                                                          "product_name": "Magigoo PC"}], {"28": webp_photo()})
        self.assertEqual((from_po[0].name, from_po[0].quantity, bool(from_po[0].image)), ("Magigoo PC", 4, True))

    def test_unreadable_photo_falls_back_to_the_icon(self):
        products = email_notify.products_from_plan(PLAN, [], {"PP": b"not an image"})
        self.assertEqual(products[0].image, b"")
        self.assertIn("cid:icon-bottle@thought3d", email_notify.build_pickup_email(self.data(products=products))["html"])

    def test_products_fall_back_to_po_lines(self):
        products = email_notify.products_from_plan(None, [{"quantity": 2, "description": "Glue stick", "sku": None}])
        self.assertEqual([(p.name, p.quantity) for p in products], [("Glue stick", 2)])
        self.assertEqual(email_notify.products_from_plan(None, []), [])
        self.assertEqual(email_notify.box_count_from_plan(None), 0)

    def test_template_has_every_section_of_the_design(self):
        bodies = email_notify.build_pickup_email(self.data())
        page = bodies["html"]
        for expected in ("Shipping update", "Your order<br>is on its way!", "Shipment summary", "Picked up 26 Nov 2026",
                         "PO-7001", "DHL", "4829174630", "Packed", "Picked up", "In transit", "Delivered",
                         "In this shipment", "50 units &middot; 2 items", "Qty: 25", "cid:product-1@thought3d",
                         "When it arrives", "Check that all 2 boxes are there", "Any questions?", "The Thought3D team",
                         "cid:logo-light@thought3d", "cid:icon-truck@thought3d", "Thanks!"):
            self.assertIn(expected, page)
        # Values are escaped, and the plain-text part carries the same facts.
        self.assertIn("Fbrc8 &lt;LLC&gt;", page)
        self.assertNotIn("<LLC>", page)
        for expected in ("YOUR ORDER IS ON ITS WAY!", "PO-7001", "Tracking number: 4829174630", "- Magigoo PP: 25"):
            self.assertIn(expected, bodies["text"])

    def test_missing_photo_and_footer_settings_leave_no_placeholders(self):
        page = email_notify.build_pickup_email(self.data(products=[email_notify.ShipmentProduct("Supergrip", 50)]))["html"]
        self.assertIn("cid:icon-bottle@thought3d", page)  # icon tile instead of a photo
        for placeholder in ("[", "{", "Unsubscribe", "View in browser"):
            # Outlook conditional comments (<!--[if mso]>) are markup, not visible text.
            visible = re.sub(r"<!--.*?-->", "", page.split("<body", 1)[1], flags=re.S)
            self.assertNotIn(placeholder, visible)
        with mock.patch.dict(os.environ, {"EMAIL_COMPANY_ADDRESS": "Triq il-Kbira 12|Mosta, Malta",
                                          "EMAIL_WEBSITE_URL": "https://thought3d.com", "EMAIL_PRIVACY_URL": "javascript:alert(1)"}):
            page = email_notify.build_pickup_email(self.data())["html"]
        self.assertIn("Triq il-Kbira 12<br>Mosta, Malta", page)
        self.assertIn('href="https://thought3d.com"', page)
        self.assertNotIn("javascript:", page)

    def test_preview_images_are_inline_data(self):
        page = email_notify.build_pickup_email(self.data(), preview=True)["html"]
        self.assertNotIn("cid:", page)
        self.assertIn('src="data:image/png;base64,', page)   # logo and icons
        self.assertIn('src="data:image/jpeg;base64,', page)  # product photo

    def test_every_template_image_exists(self):
        page = email_notify.build_pickup_email(self.data(products=[email_notify.ShipmentProduct("Glue", 1)]))["html"]
        used = set(re.findall(r"cid:([a-z0-9-]+)@thought3d", page))
        self.assertTrue(used)
        self.assertLessEqual(used, set(asset_names()))
        bodies = email_notify.build_pickup_email(self.data())
        self.assertEqual(set(bodies["images"]), set(re.findall(r"cid:([a-z0-9-]+)@thought3d", bodies["html"])))

    def test_fonts_and_mobile_rules(self):
        page = email_notify.build_pickup_email(self.data())["html"]
        # Web fonts declared for Apple Mail / iOS / Outlook for Mac, with system fallbacks elsewhere.
        self.assertIn("@font-face{font-family:'Exo 2'", page)
        self.assertIn("@font-face{font-family:'Inter'", page)
        self.assertIn("'Avenir Next'", page)
        self.assertIn("-apple-system", page)
        self.assertNotRegex(page, r"[;\"']font:")  # longhand only: some clients drop the shorthand
        # Phone layout: 2 products per row, smaller headline; Outlook gets a fixed 3-column table.
        self.assertIn("@media screen and (max-width:600px)", page)
        self.assertIn(".product{max-width:50% !important}", page)
        self.assertIn('class="product"', page)
        self.assertIn("<!--[if mso]>", page)

    def test_social_links_are_tappable_on_phones(self):
        env = {"EMAIL_WEBSITE_URL": "https://thought3d.com/", "EMAIL_LINKEDIN_URL": "https://www.linkedin.com/company/x",
               "EMAIL_INSTAGRAM_URL": "https://www.instagram.com/x/"}
        with mock.patch.dict(os.environ, env):
            page = email_notify.build_pickup_email(self.data())["html"]
        footer = page[page.index('class="footer'):]
        for url in env.values():
            # Icon link: the whole 44 px circle, opening outside the mail app.
            self.assertRegex(footer, r'<a href="%s" target="_blank" rel="noopener"[^>]*width:44px;height:44px' % re.escape(url))
            # Text fallback link, which every app follows.
            self.assertEqual(footer.count(f'href="{url}"'), 2)
        self.assertIn("pointer-events:none", footer)
        self.assertIn('class="social-text"', footer)

    def test_tracking_number_links_to_the_carrier(self):
        from app.pickup_email_template import tracking_url
        self.assertEqual(tracking_url("DHL", "48291 74630"), "https://mydhl.express.dhl/mt/en/tracking.html#/results?id=48291%2074630")
        self.assertTrue(tracking_url("DHL insured", "1").startswith("https://mydhl.express.dhl/"))
        self.assertIn("ups.com", tracking_url("UPS", "1Z9"))
        self.assertIn("17track", tracking_url("", "123"))
        self.assertEqual(tracking_url("DHL", "  "), "")
        bodies = email_notify.build_pickup_email(self.data())
        self.assertIn('<a href="https://mydhl.express.dhl/mt/en/tracking.html#/results?id=4829174630" target="_blank"', bodies["html"])
        self.assertIn("Track your shipment: https://mydhl.express.dhl/mt/en/tracking.html#/results?id=4829174630", bodies["text"])
        # Without a tracking number there is nothing to link.
        page = email_notify.build_pickup_email(self.data(tracking=""))["html"]
        self.assertIn("Will be shared soon", page)
        self.assertNotIn("mydhl.express.dhl", page)

    def test_subject(self):
        self.assertEqual(email_notify.default_subject("PO-1"), "Your package has been picked up – PO PO-1")
        self.assertEqual(email_notify.default_subject(""), "Your package has been picked up")


class RecipientsAndAttachmentsTest(unittest.TestCase):
    def test_split_and_validate_recipients(self):
        recipients = email_notify.split_recipients("a@x.com; b@y.com, A@x.com  <c@z.com>")
        self.assertEqual(recipients, ["a@x.com", "b@y.com", "c@z.com"])
        self.assertEqual(email_notify.invalid_recipients(["ok@x.com", "nope"]), ["nope"])

    def test_attachment_limits(self):
        pdf = Attachment("doc.pdf", b"%PDF", "application/pdf")
        self.assertIsNone(email_notify.attachment_problem([pdf]))
        self.assertIn("not allowed", email_notify.attachment_problem([Attachment("run.exe", b"x", "application/octet-stream")]))
        self.assertIn("empty", email_notify.attachment_problem([Attachment("a.pdf", b"", "application/pdf")]))
        self.assertIn("at most", email_notify.attachment_problem([pdf] * 11))
        big = Attachment("big.pdf", b"x" * (email_notify.MAX_ATTACHMENT_BYTES + 1), "application/pdf")
        self.assertIn("too large", email_notify.attachment_problem([big]))


class SendTest(unittest.TestCase):
    bodies = {"text": "hello", "html": "<p>hello</p>"}

    def test_not_configured_is_skipped(self):
        with mock.patch.dict(os.environ, {"SMTP_USER": "", "SMTP_PASSWORD": ""}):
            self.assertEqual(email_notify.send_pickup_email(["a@x.com"], "s", self.bodies, [])[0], "skipped")

    def test_message_sender_recipients_and_attachment(self):
        sent = []
        with mock.patch.dict(os.environ, SMTP_ENV):
            status, error = email_notify.send_pickup_email(
                ["a@x.com", "b@y.com"], "Subject", self.bodies, [Attachment("packing.pdf", b"%PDF-1", "application/pdf")],
                sender=lambda config, message: sent.append((config, message)))
        self.assertEqual((status, error), ("sent", None))
        config, message = sent[0]
        self.assertEqual(config.host, "smtp.gmail.com")
        self.assertEqual(config.port, 587)
        self.assertIn("shipping@thought3d.com", message["From"])
        self.assertEqual(message["To"], "a@x.com, b@y.com")
        self.assertEqual([part.get_filename() for part in message.iter_attachments()], ["packing.pdf"])

    def test_template_images_travel_inside_the_message(self):
        sent = []
        data = email_notify.PickupEmailData(customer="Acme", po="PO-1", courier="DHL", tracking="1", picked_up_on="26 Nov 2026",
                                            box_count=1, products=email_notify.products_from_plan(PLAN, [], PHOTOS))
        bodies = email_notify.build_pickup_email(data)
        with mock.patch.dict(os.environ, SMTP_ENV):
            email_notify.send_pickup_email(["a@x.com"], "s", bodies, [], sender=lambda config, message: sent.append(message))
        inline = {part["Content-ID"] for part in sent[0].walk() if part.get_content_type() in ("image/png", "image/jpeg")}
        self.assertIn("<product-1@thought3d>", inline)
        expected = {f"<{name}@thought3d>" for name in re.findall(r"cid:([a-z0-9-]+)@thought3d", bodies["html"])}
        self.assertEqual(inline, expected)

    def test_failures_are_reported_not_raised(self):
        def refuse(config, message):
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

        def offline(config, message):
            raise OSError("network down")

        with mock.patch.dict(os.environ, SMTP_ENV):
            status, error = email_notify.send_pickup_email(["a@x.com"], "s", self.bodies, [], sender=refuse)
            self.assertEqual(status, "failed")
            self.assertIn("app password", error)
            self.assertEqual(email_notify.send_pickup_email(["a@x.com"], "s", self.bodies, [], sender=offline)[0], "failed")


if __name__ == "__main__":
    unittest.main()
