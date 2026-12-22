import io
import os
import unittest
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.po_lexicon import lexicon
from app.extraction import (
    _Cell,
    _address_only,
    _detect_decimal,
    _restore_wrapped_lines,
    _is_item_start,
    _layout_rows,
    _page_fragments,
    _resolve_day_first,
    _solve_line,
    _to_number,
    extract_pdf,
)
from pypdf import PdfReader


def make_pdf(lines):
    """A one-page PDF with each (x, y, text) drawn at its position, as a supplier's generator would."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setFont("Helvetica", 9)
    for x, y, text in lines:
        pdf.drawString(x, y, text)
    pdf.save()
    return buffer.getvalue()


SUPPLIER_LAYOUT = [
    (380, 700, "Order No.:"), (440, 700, "P2624730"),
    (380, 690, "Date:"), (440, 690, "11/10/2026"),
    (50, 650, "3DMENSIONALS - PONTIALIS GmbH & Co. KG"),
    (50, 620, "Pos."), (140, 620, "Description"), (400, 620, "Qty"), (450, 620, "Price"), (510, 620, "Total"),
    (50, 600, "1"), (80, 600, "MPP2018"), (140, 600, "[MPP2018] MAGIGOO PP Klebestift (Printing"),
    (400, 600, "25"), (450, 600, "11.90"), (510, 600, "297.50"),
    (140, 586, "Adhesive) for optimal adhesion"),
    (50, 570, "2"), (80, 570, "MO2016"), (140, 570, "[MO2016] MAGIGOO Original Klebestift"),
    (400, 570, "100"), (450, 570, "8.00"), (510, 570, "800.00"),
    (380, 480, "Total Net 1,097.50 EUR"),
]


# A price-less PO sent by a distributor: internal IDs and EAN before the description, quantity as the
# last column, an ISO date under its label, and a "Total qty" line that is not money.
QUANTITY_ONLY_LAYOUT = [
    (300, 800, "Example Printers Nordic AB"),
    (300, 700, "211 24 MALMO, SWEDEN"), (420, 700, "Purchase order 674993"),
    (34, 685, "Supplier"),
    (34, 674, "Thought3D"), (318, 674, "Our order ID"), (442, 674, "Reorder date"),
    (34, 664, "146, Morning Dew"), (318, 664, "674993"), (442, 664, "2026-11-20"),
    (34, 654, "SWQ 30 Swiegq"),
    (39, 566, "Pos Our Item EAN Supplier Item ID Description Quantity"),
    (39, 543, "1 23642 4721 5350583999945 MPC2018 Magigoo Pro PC - The 3D printing"), (542, 543, "150"),
    (359, 532, "adhesive"),
    (39, 516, "2 31879 16016 5350583000177 MGO2025 Magigoo Glide Original - 250 ml"), (547, 516, "5"),
    (495, 480, "Total qty 155,00"),
    (34, 440, "Delivery address:"),
    (34, 427, "Example Printers Nordic AB"),
    (34, 414, "Examplegatan 1"),
    (34, 401, "211 24 MALMO"),
    (34, 388, "Sweden"),
    (34, 340, "Please add our purchase order number 674993 to all documents."),
]


# An English PO in wording the parser has not seen in the reference documents: "PO Number", a written
# month, lines that start with their code, a description line that starts with "Total", a page footer
# inside the table, "Sales Tax" and "Grand Total", and a third-party vendor beside its label.
GENERIC_LAYOUT = [
    (50, 800, "Acme Robotics"), (400, 800, "PURCHASE ORDER"),
    (50, 786, "500 Market Street, Springfield"),
    (400, 780, "PO Number: AR-1001"),
    (400, 766, "Order Date: Oct 23, 2026"),
    (50, 740, "Bill To:"), (300, 740, "Vendor:"), (350, 740, "Northwind Ltd"),
    (50, 727, "Acme Robotics Inc."),
    (50, 690, "Item"), (120, 690, "Description"), (330, 690, "Qty"), (390, 690, "Unit Price"), (480, 690, "Amount"),
    (50, 670, "WG-10"), (120, 670, "Widget"), (330, 670, "4"), (390, 670, "2.50"), (480, 670, "10.00"),
    (120, 658, "Total protection for your desk"),
    (280, 645, "Page 1 of 1"),
    (50, 630, "WG-20"), (120, 630, "Gadget 500 ml"), (330, 630, "3"), (390, 630, "1.00"), (480, 630, "3.00"),
    (380, 600, "Sub Total"), (480, 600, "13.00"),
    (380, 586, "Sales Tax"), (480, 586, "1.04"),
    (380, 572, "Grand Total"), (480, 572, "$14.04"),
]


class NumberAndLineRulesTests(unittest.TestCase):
    def test_a_wrapped_line_mispositioned_by_pypdf_returns_under_its_row(self):
        fragments = [
            _Cell(39.4, 543.4, "1"), _Cell(0, 0, "Magigoo Pro PC - The 3D printing"),
            _Cell(359.5, 448.9, "adhesive"),  # pypdf reports it ~95 pt too low
            _Cell(542.5, 543.4, "150"),
        ]
        restored = _restore_wrapped_lines(fragments)
        self.assertAlmostEqual(restored[2].y, 543.4 - 11.0)
        self.assertEqual(restored[3], fragments[3])

    def test_a_line_far_from_unrelated_neighbours_stays_where_it_is(self):
        fragments = [_Cell(34, 236, "Delivery address:"), _Cell(34, 141, "Please add"), _Cell(298, 815, "Letterhead")]
        self.assertEqual(_restore_wrapped_lines(fragments), fragments)

    def test_solves_quantity_price_and_amount_from_the_row_numbers(self):
        self.assertEqual(_solve_line([25, 11.9, 297.5]), (25, 11.9, 297.5, 0.0))

    def test_ignores_a_sub_line_number_between_quantity_and_price(self):
        # Rev1 prints "10.00" with a small "1" under the quantity column.
        self.assertEqual(_solve_line([10, 1, 65, 650]), (10, 65, 650, 0.0))

    def test_accepts_a_discount_column_only_when_it_reproduces_the_amount(self):
        self.assertEqual(_solve_line([25, 10, 10, 225]), (25, 10, 225, 10.0))
        self.assertIsNone(_solve_line([25, 10, 10, 260]))

    def test_rejects_rows_whose_numbers_do_not_add_up(self):
        self.assertIsNone(_solve_line([3, 5, 7]))

    def test_parses_both_decimal_conventions(self):
        self.assertEqual(_to_number("1,097.50", "."), 1097.5)
        self.assertEqual(_to_number("150,00", ","), 150.0)
        self.assertEqual(_to_number("1150,00", ","), 1150.0)

    def test_detects_the_decimal_separator_per_document(self):
        self.assertEqual(_detect_decimal(["1,097.50", "297.50", "11.90"]), ".")
        self.assertEqual(_detect_decimal(["150,00", "25,00", "10,0000"]), ",")

    def test_date_order_comes_from_the_document_not_the_locale(self):
        self.assertEqual(_resolve_day_first([(21, 9, 2026)], "EUR"), (True, False))
        self.assertEqual(_resolve_day_first([(10, 23, 2026)], "USD"), (False, False))
        self.assertEqual(_resolve_day_first([(11, 10, 2026)], "EUR"), (True, True))

    def test_item_rows_need_a_number_or_a_sku_not_just_an_address_line(self):
        rows = _layout_rows(_page_fragments(PdfReader(io.BytesIO(make_pdf([(50, 600, "72000 LE MANS")]))).pages[0]))
        self.assertFalse(_is_item_start(rows[0]))


class PurchaseOrderPdfTests(unittest.TestCase):
    def test_reads_header_items_and_totals_from_the_drawn_layout(self):
        result = extract_pdf(make_pdf(SUPPLIER_LAYOUT), "order.pdf")

        self.assertEqual(result["order_number"], "P2624730")
        self.assertEqual(result["client"], "3DMENSIONALS - PONTIALIS GmbH & Co. KG")
        self.assertEqual(result["currency"], "EUR")
        self.assertEqual(result["order_date"], "2026-10-11")  # 11/10 in a EUR document is read day-first
        self.assertEqual(result["subtotal"], 1097.5)
        self.assertEqual(result["total_amount"], 1097.5)
        self.assertEqual(
            [(i["sku_raw"], i["quantity"], i["unit_price"], i["amount"]) for i in result["items"]],
            [("MPP2018", 25, 11.9, 297.5), ("MO2016", 100, 8.0, 800.0)],
        )
        self.assertTrue(result["items"][0]["description"].startswith("MAGIGOO PP Klebestift"))
        self.assertIn("(Printing Adhesive)", result["items"][0]["description"])
        self.assertTrue(any("ambiguous" in warning for warning in result["warnings"]))

    def test_a_line_that_does_not_add_up_is_kept_and_flagged(self):
        layout = [
            (380, 700, "Order No.: PO-77"),
            (50, 600, "1"), (140, 600, "WIDGET"), (400, 600, "3"), (450, 600, "10.00"), (510, 600, "25.00"),
            (380, 480, "Total $25.00"),
        ]
        result = extract_pdf(make_pdf(layout), "order.pdf")

        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["quantity"], 3)
        self.assertTrue(any("does not match the amount" in warning for warning in result["warnings"]))
        self.assertLess(result["confidence"], 0.95)

    def test_reads_a_price_less_order_with_internal_ids_before_the_description(self):
        result = extract_pdf(make_pdf(QUANTITY_ONLY_LAYOUT), "order.pdf")

        self.assertEqual(result["order_number"], "674993")
        self.assertEqual(result["client"], "Example Printers Nordic AB")
        self.assertEqual(result["order_date"], "2026-11-20")
        self.assertEqual(
            [(i["sku_raw"], i["description"], i["quantity"], i["amount"]) for i in result["items"]],
            [
                ("MPC2018", "Magigoo Pro PC - The 3D printing adhesive", 150, 0.0),
                ("MGO2025", "Magigoo Glide Original - 250 ml", 5, 0.0),
            ],
        )
        self.assertEqual(result["total_amount"], 0)  # "Total qty 155,00" is a quantity, not money
        self.assertEqual(result["delivery_address"], "Examplegatan 1\n211 24 MALMO\nSweden")
        self.assertEqual(result["warnings"], ["This purchase order has no prices; only quantities were read."])

    def test_a_total_quantity_that_disagrees_with_the_lines_is_flagged(self):
        layout = [cell if cell[2] != "Total qty 155,00" else (495, 480, "Total qty 160,00") for cell in QUANTITY_ONLY_LAYOUT]
        result = extract_pdf(make_pdf(layout), "order.pdf")

        self.assertTrue(any("total quantity is 160" in warning for warning in result["warnings"]))

    def test_reads_an_unseen_english_layout_from_the_lexicon(self):
        result = extract_pdf(make_pdf(GENERIC_LAYOUT), "order.pdf")

        self.assertEqual(result["order_number"], "AR-1001")
        self.assertEqual(result["order_date"], "2026-10-23")  # a written month is never ambiguous
        self.assertEqual(result["client"], "Acme Robotics Inc.")
        self.assertEqual(result["vendor"], "Northwind Ltd")
        self.assertEqual(result["currency"], "USD")
        self.assertEqual(
            [(i["sku_raw"], i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in result["items"]],
            [("WG-10", "Widget", 4, 2.5, 10.0), ("WG-20", "Gadget 500 ml", 3, 1.0, 3.0)],
        )
        self.assertEqual((result["subtotal"], result["tax_amount"], result["total_amount"]), (13.0, 1.04, 14.04))
        self.assertEqual(result["warnings"], [])
        self.assertIn("PO Number", result["field_sources"]["order_number"])

    def test_a_title_is_never_read_from_the_line_under_it(self):
        layout = [
            (400, 780, "Purchase Order"), (400, 766, "50859 Koeln"),
            (50, 600, "1"), (140, 600, "WIDGET"), (400, 600, "3"), (450, 600, "10.00"), (510, 600, "30.00"),
            (380, 480, "Total 30.00 EUR"),
        ]
        result = extract_pdf(make_pdf(layout), "order.pdf")

        self.assertTrue(result["order_number"].startswith("PDF-"))
        self.assertIn("Order number not found; a temporary number was assigned.", result["warnings"])

    def test_a_document_without_product_lines_says_so(self):
        result = extract_pdf(make_pdf([(50, 600, "Hello, this is a letter without a product table.")]), "letter.pdf")

        self.assertEqual(result["items"], [])
        self.assertTrue(result["warnings"][0].startswith("No product lines were found"))
        self.assertLessEqual(result["confidence"], 0.2)


@unittest.skipUnless(os.environ.get("PACKFLOW_PDF_FIXTURES"), "set PACKFLOW_PDF_FIXTURES to the folder with the reference POs")
class ReferenceDocumentTests(unittest.TestCase):
    """Real supplier documents. They are kept outside the repository because they contain customer data."""

    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["PACKFLOW_PDF_FIXTURES"])

    def read(self, name):
        path = self.folder / name
        if not path.exists():
            self.skipTest(f"{name} is not in PACKFLOW_PDF_FIXTURES")
        return extract_pdf(path.read_bytes(), name)

    def test_3dmensionals_order(self):
        result = self.read("Purchase Order - P2624730.pdf")
        self.assertEqual(result["order_number"], "P2624730")
        self.assertEqual(result["client"], "3DMENSIONALS - PONTIALIS GmbH & Co. KG")
        self.assertEqual([(i["quantity"], i["unit_price"], i["amount"]) for i in result["items"]],
                         [(25, 11.9, 297.5), (100, 8.0, 800.0)])
        self.assertEqual(result["subtotal"], 1097.5)

    def test_hava_order(self):
        result = self.read("Bon de commande - P04486 (1).pdf")
        self.assertEqual(result["order_number"], "P04486")
        self.assertEqual(result["order_date"], "2026-09-21")
        self.assertEqual(result["requested_date"], "2026-10-02")
        self.assertEqual([(i["sku_raw"], i["quantity"], i["unit_price"]) for i in result["items"]],
                         [("MPA2019", 25, 10.0), ("MHT2019", 25, 20.0), ("MO2016", 50, 8.0)])
        self.assertEqual(result["total_amount"], 1150.0)
        self.assertEqual(result["warnings"], [])

    def test_rev1_order(self):
        result = self.read("PO-5042.pdf")
        self.assertEqual(result["order_number"], "PO-5042")
        self.assertEqual(result["terms"], "Pre-Payment Required")
        self.assertEqual([i["quantity"] for i in result["items"]], [10, 2, 2, 2, 5])
        self.assertEqual(result["subtotal"], 975.5)
        self.assertEqual(result["warnings"], [])

    def test_prima_order_without_prices(self):
        result = self.read("PurchaseOrder_DOC-02020_674993.pdf")
        self.assertEqual(result["order_number"], "674993")
        self.assertEqual(result["client"], "Prima Printer Nordic AB")
        self.assertEqual(result["order_date"], "2026-11-20")
        self.assertEqual([i["sku_raw"] for i in result["items"]], [
            "MPC2018", "MPP2018", "MPA2019", "MF2019", "MHT2019", "MPPGF2019",
            "MO2016", "MGK2025", "MGO2025", "MS2025", "MGK2025-SG", "MGPA2025",
        ])
        self.assertEqual([i["quantity"] for i in result["items"]], [150, 150, 1000, 50, 50, 25, 250, 10, 5, 250, 10, 5])
        self.assertEqual(result["items"][5]["description"], "Magigoo Pro PP - GF - The 3D printing adhesive")
        self.assertTrue(result["delivery_address"].startswith("Blid\u00f6gatan 27D"))
        self.assertEqual(result["warnings"], ["This purchase order has no prices; only quantities were read."])

    def test_sample_order_with_codes_instead_of_line_numbers(self):
        result = self.read("sample-po.pdf")
        self.assertEqual(result["order_number"], "EL-88213")
        self.assertEqual(result["client"], "Example Labs B.V.")
        self.assertEqual([(i["sku_raw"], i["description"], i["quantity"], i["amount"]) for i in result["items"]],
                         [("MG-50", "50 ml", 60, 570.0), ("MG-120", "120 ml", 12, 192.0), ("PK-100", "ProKit", 4, 180.0)])
        self.assertEqual(result["subtotal"], 942.0)

    def test_shop_invoice_without_line_dates(self):
        result = self.read("4712_Shopify2060_INV.pdf")
        self.assertEqual((result["order_number"], result["client"], result["terms"]),
                         ("SHOPIFY-2060", "Gabriel Brophy-Maclean", "immediate payment"))
        self.assertEqual([(i["description"], i["quantity"], i["amount"]) for i in result["items"]], [
            ("Magigoo Glide Original 250ml", 1, 69.0), ("Magigoo Glide kit - Supergrip", 1, 95.0), ("Magigoo Glide Kit", 1, 91.0)])
        self.assertEqual((result["subtotal"], result["tax_amount"], result["total_amount"]), (277.5, 0.0, 277.5))
        self.assertEqual(result["warnings"], [])

    def test_invoices_with_a_shipping_line(self):
        expected = {
            "407_AddNorth_INV.pdf": ([("Magigoo Original 50ml", 200, 1600.0)], 1688.0),
            "4704_HAVA3D_INV.pdf": ([("Magigoo Supergrip 50ml", 50, 450.0), ("Magigoo PRO PC", 25, 250.0), ("Magigoo PRO kit", 10, 340.0)], 1127.0),
        }
        for name, (items, subtotal) in expected.items():
            with self.subTest(name=name):
                result = self.read(name)
                self.assertEqual([(i["description"], i["quantity"], i["amount"]) for i in result["items"]], items)
                self.assertEqual(result["subtotal"], subtotal)
                self.assertIn("Not packed (charges, not products): Shipping - Magigoo", result["notes"])
                self.assertEqual(result["warnings"], [])

    def test_quickbooks_invoice_with_activity_and_description_columns(self):
        result = self.read("4718_IGO3D_INV.pdf")
        self.assertEqual(result["order_number"], "2026/12098")
        self.assertEqual(result["notes"], "Invoice 4718")
        self.assertEqual(result["client"], "IGO3D GmbH")
        self.assertEqual(result["terms"], "30 days")
        self.assertEqual([(i["sku_raw"], i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in result["items"]], [
            ("MF2019", "Magigoo Pro Flex", 25, 10.0, 250.0),
            ("MO2016", "Magigoo Original 50ml", 50, 8.0, 400.0),
            ("MPA2019", "Magigoo PRO PA", 30, 10.0, 300.0),
            ("MPP2018", "Magigoo PRO PP", 25, 10.0, 250.0),
            ("MGS2025", "Magigoo Glide Supergrip 250ml", 10, 44.0, 440.0),
            ("MGPP2025", "Magigoo Glide PP 250ml", 10, 54.0, 540.0),
            ("MGPA2025", "Magigoo Glide PA 250ml", 10, 54.0, 540.0),
        ])
        self.assertEqual((result["subtotal"], result["total_amount"]), (2720.0, 2720.0))
        self.assertEqual(result["warnings"], [])


class ShopInvoiceTests(unittest.TestCase):
    """A QuickBooks invoice for an online-shop order: no date in each line (the tax label's first row and
    the amount sit above the product row), a negative discount line, a shipping line, a private customer
    in Alberta ("AB" is not a company) and payment terms written in words."""

    def make(self):
        lines = [
            (31, 800, "Thought3D Ltd"),
            (31, 760, "Tax Invoice"),
            (477, 740, "4721"), (31, 730, "BILL TO"), (207, 730, "SHIP TO"), (410, 730, "INVOICE NO."),
            (477, 726, "30/11/2026"), (31, 716, "Gabriel Brophy-Maclean"), (207, 716, "Gabriel Brophy-Maclean"), (445, 716, "DATE"),
            (477, 712, "30/11/2026"), (31, 702, "146 Clenell Crescent"), (207, 702, "146 Clenell Crescent"), (422, 702, "DUE DATE"),
            (477, 698, "immediate payment"),
            (31, 688, "Fort McMurray AB T9K 1L2"), (207, 688, "Fort McMurray AB T9K 1L2"), (437, 688, "TERMS"),
            (31, 674, "Canada"), (207, 674, "Canada"),
            (306, 640, "PO"), (31, 630, "SHIP VIA"), (306, 626, "Shopify #2060"), (31, 616, "DHL Express"),
            (124, 590, "ACTIVITY"), (213, 590, "DESCRIPTION"), (320, 590, "QTY"), (390, 590, "TAX"), (461, 590, "RATE"), (527, 590, "AMOUNT"),
            (32, 579, "DATE"),
            (391, 569, "21 - Non"), (527, 569, "69.00"),
            (124, 559, "Magigoo Glide"), (213, 559, "MGO2025, EAN:"), (365, 559, "1"), (488, 559, "69.00"),
            (124, 547, "Original 250ml"), (213, 547, "5350583000177,"), (401, 547, "EU Sales"),
            (391, 527, "21 - Non"), (527, 527, "95.00"),
            (124, 517, "Magigoo Glide"), (213, 517, "MGK2025 - SG,"), (365, 517, "1"), (488, 517, "95.00"),
            (124, 505, "kit - Supergrip"), (213, 505, "EAN: 5350583000337,"), (401, 505, "EU Sales"),
            (365, 485, "1"), (391, 485, "21 - Non"), (527, 485, "-25.50"),
            (124, 475, "Discount"), (213, 475, "BLACKFRIDAY10"), (488, 475, "-25.50"),
            (124, 463, "Allowed"), (401, 463, "EU Sales"),
            (365, 443, "1"), (391, 443, "21 - Non"), (527, 443, "48.00"),
            (124, 433, "Shipping -"), (213, 433, "Shipping"), (488, 433, "48.00"),
            (124, 421, "Magigoo"), (401, 421, "EU Sales"),
            (447, 400, "186.50"), (31, 391, "Payment Advice"), (312, 391, "SUBTOTAL"),
            (447, 386, "0.00"), (312, 377, "TAX"),
            (447, 372, "186.50"), (312, 363, "TOTAL"),
            (447, 358, "EUR 186.50"), (312, 349, "BALANCE DUE"),
        ]
        return extract_pdf(make_pdf(lines), "shop-invoice.pdf")

    def test_reads_product_lines_without_a_date_and_leaves_out_charges(self):
        result = self.make()
        self.assertEqual([(i["line_number"], i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in result["items"]],
                         [(1, "Magigoo Glide Original 250ml", 1, 69.0, 69.0), (2, "Magigoo Glide kit - Supergrip", 1, 95.0, 95.0)])
        self.assertIn("Not packed (charges, not products): Discount Allowed -25.50; Shipping - Magigoo 48.00", result["notes"])
        self.assertEqual((result["subtotal"], result["tax_amount"], result["total_amount"]), (186.5, 0.0, 186.5))
        self.assertEqual(result["warnings"], [])  # the charges still count when the lines are checked against the subtotal

    def test_private_customer_shop_order_number_and_terms_in_words(self):
        result = self.make()
        self.assertEqual(result["client"], "Gabriel Brophy-Maclean")
        self.assertEqual(result["order_number"], "SHOPIFY-2060")
        self.assertTrue(result["notes"].startswith("Invoice 4721"))
        self.assertEqual(result["terms"], "immediate payment")


class AddressOnlyTests(unittest.TestCase):
    """Ship To / Bill To keep the postal address only: the company and contact names are left out."""

    def test_names_above_the_street_are_left_out(self):
        self.assertEqual(_address_only("Umicore AG & Co. KG\nFrank Diekmann\nRodenbacher Chaussee 4\n63457 Hanau-Wolfgang\nGermany"),
                         "Rodenbacher Chaussee 4\n63457 Hanau-Wolfgang\nGermany")
        self.assertEqual(_address_only("Frank Diekmann\nJohn-F.-Kennedy-Str. 44\n63457 Hanau"), "John-F.-Kennedy-Str. 44\n63457 Hanau")

    def test_street_without_number_and_brands_with_digits(self):
        self.assertEqual(_address_only("Hava3D\nTREMBLAYE SOLUTION\nRUE HIPPOLYTE FOUCAULT\n72000 LE MANS"), "RUE HIPPOLYTE FOUCAULT\n72000 LE MANS")
        self.assertEqual(_address_only("Rev1 Tech Warehouse\n2901 Auburn Rd"), "2901 Auburn Rd")
        self.assertEqual(_address_only("3D Prima\nPrima Printer Nordic AB\nBlid\u00f6gatan 27D\n211 24 MALM\u00d6"), "Blid\u00f6gatan 27D\n211 24 MALM\u00d6")

    def test_care_of_names_and_their_repeats_are_left_out(self):
        self.assertEqual(_address_only("Pontialis GmbH & Co. KG\nc/o 3Dmensionals\nOttostr. 12\n3Dmensionals\n50859 K\u00f6ln\nGermany"),
                         "Ottostr. 12\n50859 K\u00f6ln\nGermany")

    def test_a_block_with_only_names_is_empty(self):
        self.assertEqual(_address_only("Example Labs B.V."), "")
        self.assertEqual(_address_only(""), "")


class LexiconRuleTests(unittest.TestCase):
    def test_company_suffix_closes_the_name(self):
        lex = lexicon()
        self.assertTrue(lex.has_company_suffix("Add North 3D AB"))
        self.assertTrue(lex.has_company_suffix("3DMENSIONALS - PONTIALIS GmbH & Co. KG"))
        self.assertFalse(lex.has_company_suffix("Fort McMurray AB T9K 1L2"))

    def test_shipping_and_discount_lines_are_not_products(self):
        lex = lexicon()
        self.assertEqual(lex.non_product_kind("Shipping - Magigoo"), "shipping")
        self.assertEqual(lex.non_product_kind("Discount Allowed"), "discount")
        self.assertIsNone(lex.non_product_kind("Magigoo Glide Kit"))


class TwoBaselineInvoiceTests(unittest.TestCase):
    """A QuickBooks-style invoice: values half a line above their labels, two address columns and
    lines that span several visual rows (ACTIVITY | DESCRIPTION | QTY | TAX | RATE | AMOUNT)."""

    def make(self, second_line_amount="540.00"):
        lines = [
            (31, 800, "Thought3D Ltd"),
            (31, 760, "Tax Invoice"),
            (477, 740, "4718"), (31, 730, "BILL TO"), (207, 730, "SHIP TO"), (410, 730, "INVOICE NO."),
            (477, 726, "27/11/2026"), (31, 716, "Acme Labs GmbH"), (207, 716, "Acme Labs GmbH"), (445, 716, "DATE"),
            (477, 712, "27/12/2026"), (31, 702, "Bill Street 1"), (207, 702, "Ship Street 5"), (422, 702, "DUE DATE"),
            (477, 698, "30 days"), (31, 688, "30179 Hannover"), (207, 688, "30179 Hannover"), (437, 688, "TERMS"),
            (31, 674, "DE815420809"), (207, 674, "DE815420809"),
            (31, 660, "Tax Registration No."),
            (306, 640, "PO"), (31, 630, "SHIP VIA"), (306, 626, "2026/12098"), (31, 616, "DHL"),
            (122, 590, "ACTIVITY"), (209, 590, "DESCRIPTION"), (328, 590, "QTY"), (396, 590, "TAX"), (465, 590, "RATE"), (529, 590, "AMOUNT"),
            (32, 579, "DATE"),
            (122, 569, "Magigoo Pro"), (396, 569, "20 - EU"), (529, 569, "250.00"),
            (32, 559, "27/11/2026"), (209, 559, "MF2019,"), (366, 559, "25"), (490, 559, "10.00"),
            (122, 547, "Flex"), (209, 547, "EAN:5350583999983,"), (418, 547, "Sales-"),
            (209, 535, "HTS:3506.99.0000,"), (409, 535, "Reverse"),
            (414, 523, "Charge"),
            (122, 505, "Magigoo Glide"), (396, 505, "20 - EU"), (529, 505, second_line_amount),
            (32, 495, "27/11/2026"), (209, 495, "MGPP2025, EAN:"), (366, 495, "10"), (490, 495, "54.00"),
            (122, 483, "PP 250ml"), (209, 483, "5350583000252,"),
            (447, 450, "790.00"), (31, 441, "Intra-Community Supply"), (312, 441, "SUBTOTAL"),
            (447, 436, "0.00"), (312, 427, "TAX"),
            (447, 422, "790.00"), (312, 413, "TOTAL"),
            (447, 408, "EUR 790.00"), (312, 399, "BALANCE DUE"),
        ]
        return extract_pdf(make_pdf(lines), "invoice.pdf")

    def test_reads_lines_spanning_several_rows_by_column(self):
        result = self.make()
        self.assertEqual(
            [(i["sku_raw"], i["ean"], i["description"], i["quantity"], i["unit_price"], i["amount"], i["tax_label"]) for i in result["items"]],
            [("MF2019", "5350583999983", "Magigoo Pro Flex", 25, 10.0, 250.0, "20 - EU Sales-Reverse Charge"),
             ("MGPP2025", "5350583000252", "Magigoo Glide PP 250ml", 10, 54.0, 540.0, "20 - EU")])
        self.assertEqual(result["warnings"], [])

    def test_reads_values_printed_beside_their_labels_and_two_address_columns(self):
        result = self.make()
        self.assertEqual(result["order_number"], "2026/12098")  # the customer's PO, not the invoice number
        self.assertEqual(result["notes"], "Invoice 4718")
        self.assertEqual(result["order_date"], "2026-11-27")
        self.assertIsNone(result["requested_date"])  # an invoice's due date is a payment date
        self.assertEqual(result["terms"], "30 days")
        self.assertEqual(result["billing_address"], "Bill Street 1\n30179 Hannover")
        self.assertEqual(result["delivery_address"], "Ship Street 5\n30179 Hannover")
        self.assertEqual((result["subtotal"], result["tax_amount"], result["total_amount"]), (790.0, 0.0, 790.0))

    def test_a_line_that_does_not_add_up_is_flagged(self):
        result = self.make(second_line_amount="999.00")
        self.assertEqual(len(result["items"]), 2)
        self.assertIn("Line 2: quantity x price does not match the amount. Check quantity and price.", result["warnings"])


if __name__ == "__main__":
    unittest.main()
