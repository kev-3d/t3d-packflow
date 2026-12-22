import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from app import database, slack_events, slack_outbox
from app.slack_notify import app_link, build_pickup_message, decorate
from app.slack_routes import (
    SlackSettingsUpdate, get_slack_settings, resend_slack_message, send_slack_test, slack_outbox_log, update_slack_settings,
)

SLACK_ENV = {"SLACK_WEBHOOK_URL": "https://hooks.slack.test/x", "SLACK_BOT_TOKEN": "", "SLACK_CHANNEL_ID": "",
             "PACKFLOW_APP_URL": "https://packflow.test", "AUTH_APP_URL": "", "SLACK_APP_URL": "",
             "SLACK_MENTION_USER_IDS": ""}
PACKAGE = {"po": "PO-9", "customer": "Fbrc8", "destination": "DE", "items": 4, "boxes": ["B3"], "carrier": "DHL",
           "tracking": "JD1", "picked_up_at": "2026-12-14T10:00:00+00:00"}


class OutboxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "slack.db"
        database.init_db()
        env = mock.patch.dict(os.environ, SLACK_ENV)
        env.start()
        self.addCleanup(env.stop)
        post = mock.patch("app.slack_outbox.slack_notify.webhook_post", return_value=("sent", None))
        self.post = post.start()
        self.addCleanup(post.stop)

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def row(self, outbox_id=None):
        with database.connect() as db:
            sql = "SELECT * FROM slack_outbox " + ("WHERE id = ?" if outbox_id else "ORDER BY id DESC LIMIT 1")
            return dict(db.execute(sql, (outbox_id,) if outbox_id else ()).fetchone())

    def make_due(self):
        with database.connect() as db:
            db.execute("UPDATE slack_outbox SET next_attempt_at = '2000-01-01T00:00:00+00:00' WHERE status = 'pending'")

    def test_sent_message_is_logged(self):
        self.assertEqual(slack_outbox.enqueue("order_new", {"text": "Hello"}, wait=True), "sent")
        row = self.row()
        self.assertEqual((row["status"], row["attempts"], row["title"]), ("sent", 1, "Hello"))
        self.assertEqual(json.loads(row["payload_json"]), {"text": "Hello"})

    def test_failure_is_retried_then_sent(self):
        self.post.return_value = ("failed", "slack down")
        self.assertEqual(slack_outbox.enqueue("order_new", {"text": "Hi"}, wait=True), "failed")
        row = self.row()
        self.assertEqual((row["status"], row["last_error"]), ("pending", "slack down"))
        self.assertIsNotNone(row["next_attempt_at"])
        self.assertEqual(slack_outbox.retry_due(), 0)  # not due yet
        self.post.return_value = ("sent", None)
        self.make_due()
        self.assertEqual(slack_outbox.retry_due(), 1)
        self.assertEqual(self.row()["status"], "sent")

    def test_gives_up_after_the_last_attempt_and_can_be_resent(self):
        self.post.return_value = ("failed", "down")
        slack_outbox.enqueue("order_new", {"text": "Hi"}, wait=True)
        for _ in range(slack_outbox.MAX_ATTEMPTS - 1):
            self.make_due()
            slack_outbox.retry_due()
        row = self.row()
        self.assertEqual((row["status"], row["attempts"]), ("failed", slack_outbox.MAX_ATTEMPTS))
        self.post.return_value = ("sent", None)
        self.assertEqual(resend_slack_message(row["id"])["status"], "sent")
        with self.assertRaises(HTTPException) as missing:
            resend_slack_message(row["id"] + 99)
        self.assertEqual(missing.exception.status_code, 404)

    def test_switched_off_event_and_missing_configuration_store_nothing(self):
        update_slack_settings(SlackSettingsUpdate(events={"package_packed": False}))
        self.assertEqual(slack_outbox.enqueue("package_packed", {"text": "x"}, wait=True), "skipped")
        self.assertEqual(slack_outbox.enqueue("order_new", {"text": "y"}, wait=True), "sent")  # others stay on
        with mock.patch.dict(os.environ, {"SLACK_WEBHOOK_URL": ""}):
            self.assertEqual(slack_outbox.enqueue("order_new", {"text": "z"}, wait=True), "skipped")
        self.assertEqual([entry["title"] for entry in slack_outbox_log()], ["y"])

    def test_settings_api_and_test_message(self):
        settings = get_slack_settings()
        self.assertEqual(settings["mode"], "webhook")
        self.assertTrue(all(settings["events"].values()))
        with self.assertRaises(HTTPException):
            update_slack_settings(SlackSettingsUpdate(events={"nope": True}))
        update_slack_settings(SlackSettingsUpdate(events={key: False for key in slack_outbox.EVENTS}))
        self.assertEqual(send_slack_test()["status"], "sent")  # the test ignores switched-off events
        self.assertEqual(self.row()["event"], "test")
        with mock.patch.dict(os.environ, {"SLACK_WEBHOOK_URL": ""}), self.assertRaises(HTTPException):
            send_slack_test()

    def test_order_saved_has_link_and_author(self):
        order = {"id": 12, "order_number": "PO-12", "client": "Acme",
                 "plan": {"result": {"boxes": [], "box_count": 0, "unit_count": 0}}}
        self.assertEqual(slack_events.order_saved(order, actor="Ana"), "sent")
        body = str(self.post.call_args.args[0]["blocks"])
        self.assertIn("Saved by *Ana*", body)
        self.assertIn("https://packflow.test/?order=12", body)
        slack_events.order_saved(order, ["*Client:* A → B"], actor="Ana")
        body = str(self.post.call_args.args[0]["blocks"])
        self.assertIn("Updated by *Ana*", body)
        self.assertEqual(self.row()["event"], "order_updated")


class MessageExtrasTest(unittest.TestCase):
    def test_link_needs_an_app_url(self):
        with mock.patch.dict(os.environ, {"SLACK_APP_URL": "", "PACKFLOW_APP_URL": "", "AUTH_APP_URL": ""}):
            self.assertIsNone(app_link(order=1))
        with mock.patch.dict(os.environ, {"SLACK_APP_URL": "", "PACKFLOW_APP_URL": "", "AUTH_APP_URL": "http://localhost:5173/"}):
            self.assertEqual(app_link(page="checklist"), "http://localhost:5173/?page=checklist")
        with mock.patch.dict(os.environ, {"SLACK_APP_URL": "", "PACKFLOW_APP_URL": "", "AUTH_APP_URL": "https://a.test, http://b.test"}):
            self.assertEqual(app_link(order=3), "https://a.test/?order=3")

    def test_decorate_adds_byline_and_button_only_when_given(self):
        plain = decorate({"text": "t", "blocks": []})
        self.assertEqual(plain["blocks"], [])
        full = decorate({"text": "t", "blocks": []}, "Packed by *Ana*", "https://x.test/?page=checklist", "Open Checklist")
        self.assertEqual(full["blocks"][0]["type"], "context")
        self.assertEqual(full["blocks"][1]["elements"][0]["url"], "https://x.test/?page=checklist")

    def test_pickup_message(self):
        message = build_pickup_message(PACKAGE, {"status": "sent", "recipients": ["ops@fbrc8.com"]})
        self.assertIn("PO-9 picked up", message["text"])
        body = str(message["blocks"])
        for expected in ["Fbrc8", "DHL · JD1", "14/12/2026", "Sent to ops@fbrc8.com"]:
            self.assertIn(expected, body)
        self.assertIn("Not sent", str(build_pickup_message(PACKAGE)["blocks"]))
        self.assertIn("Could not be sent", str(build_pickup_message(PACKAGE, {"status": "failed"})["blocks"]))


if __name__ == "__main__":
    unittest.main()
