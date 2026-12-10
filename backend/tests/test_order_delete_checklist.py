import tempfile
import unittest
from pathlib import Path

from app import database
from app.main import OrderItemPayload, OrderReviewPayload, create_manual_order, delete_all_orders, delete_order


class OrderDeletionChecklistTests(unittest.TestCase):
    """Deleting a purchase order keeps the shipment checklist consistent with the orders."""

    def setUp(self):
        self.original = database.DB_PATH
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.tmp.name) / "delete.db"
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def order(self, number):
        return create_manual_order(OrderReviewPayload(order_number=number, client="Acme", items=[
            OrderItemPayload(description="Widget", quantity=1)]))["id"]

    def shipment(self, order_id, status):
        now = database.now_iso()
        with database.connect() as db:
            return db.insert_returning_id(
                """INSERT INTO shipments (ship_date, order_id, client, po, pack_status, created_at, updated_at)
                   VALUES (?, ?, 'Acme', 'PO', ?, ?, ?) RETURNING id""", (now[:10], order_id, status, now, now))

    def statuses(self):
        with database.connect() as db:
            return {row["id"]: (row["order_id"], row["pack_status"]) for row in db.execute("SELECT id, order_id, pack_status FROM shipments")}

    def test_deleting_an_order_removes_its_pending_packages_from_the_checklist(self):
        order, other = self.order("PO-DEL-1"), self.order("PO-KEEP-1")
        to_pack, packed = self.shipment(order, "to_pack"), self.shipment(order, "packed")
        shipped, unrelated = self.shipment(order, "picked_up"), self.shipment(other, "to_pack")
        manual = self.shipment(None, "to_pack")  # a shipment logged without an order is not touched

        self.assertEqual(delete_order(order)["removed_shipments"], 2)
        rows = self.statuses()
        self.assertNotIn(to_pack, rows)
        self.assertNotIn(packed, rows)
        self.assertEqual(rows[shipped], (None, "picked_up"))  # already shipped: kept as history
        self.assertEqual(rows[unrelated], (other, "to_pack"))
        self.assertEqual(rows[manual], (None, "to_pack"))

    def test_deleting_all_orders_empties_the_pending_checklist(self):
        order = self.order("PO-DEL-2")
        self.shipment(order, "to_pack")
        shipped = self.shipment(order, "picked_up")
        manual = self.shipment(None, "packed")
        delete_all_orders()
        self.assertEqual(set(self.statuses()), {shipped, manual})


if __name__ == "__main__":
    unittest.main()
