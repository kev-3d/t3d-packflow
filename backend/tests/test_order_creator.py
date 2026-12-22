import tempfile
import unittest
from pathlib import Path

from app import database
from app.auth import User
from app.main import (
    EmailOrderPayload, OrderItemPayload, OrderReviewPayload, create_email_order, create_manual_order,
    delete_order, list_orders,
)


class OrderCreatorTests(unittest.TestCase):
    """Each purchase order records when it was created and by which signed-in user."""

    def setUp(self):
        self.original = database.DB_PATH
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        database.DB_PATH = Path(self.tmp.name) / "creator.db"
        database.init_db()
        with database.connect() as db:
            self.user_id = db.insert_returning_id(
                """INSERT INTO users (email, full_name, role, is_active, created_at, updated_at)
                   VALUES ('ana@example.com', 'Ana Lopez', 'user', 1, 'now', 'now') RETURNING id""")
        self.user = User(id=self.user_id, email="ana@example.com", full_name="Ana Lopez", role="user")

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def listed(self, order_id):
        return next(order for order in list_orders() if order["id"] == order_id)

    def test_manual_and_email_orders_record_the_session_user_and_time(self):
        manual = create_manual_order(OrderReviewPayload(order_number="PO-WHO-1", client="Acme", items=[
            OrderItemPayload(description="Widget", quantity=1)]), user=self.user)
        email = create_email_order(EmailOrderPayload(text="Hi,\nPlease send:\nMagigoo Pro PP - 15 pcs\nThanks"), user=self.user)
        for order_id in (manual["id"], email["id"]):
            row = self.listed(order_id)
            self.assertEqual(row["created_by"], "Ana Lopez")
            self.assertEqual(row["created_by_user_id"], self.user_id)
            self.assertRegex(row["created_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")  # date and time

    def test_the_email_is_used_when_the_user_has_no_name(self):
        nameless = User(id=self.user_id, email="ana@example.com", full_name=" ", role="user")
        order = create_manual_order(OrderReviewPayload(order_number="PO-WHO-2", client="Acme", items=[
            OrderItemPayload(description="Widget", quantity=1)]), user=nameless)
        self.assertEqual(self.listed(order["id"])["created_by"], "ana@example.com")

    def test_orders_created_without_a_session_keep_an_empty_creator(self):
        order = create_manual_order(OrderReviewPayload(order_number="PO-WHO-3", client="Acme", items=[
            OrderItemPayload(description="Widget", quantity=1)]))
        self.assertEqual(self.listed(order["id"])["created_by"], "")

    def test_the_creator_name_survives_when_the_account_is_removed(self):
        order = create_manual_order(OrderReviewPayload(order_number="PO-WHO-4", client="Acme", items=[
            OrderItemPayload(description="Widget", quantity=1)]), user=self.user)
        with database.connect() as db:
            db.execute("DELETE FROM users WHERE id = ?", (self.user_id,))
        row = self.listed(order["id"])
        self.assertEqual((row["created_by"], row["created_by_user_id"]), ("Ana Lopez", None))
        delete_order(order["id"])


if __name__ == "__main__":
    unittest.main()
