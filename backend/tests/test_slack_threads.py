"""Phase 2: one Slack thread per order (bot token), mentions, and the webhook as backup."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import database, slack_events, slack_outbox
from app.slack_routes import SlackMentionsUpdate, SlackSettingsUpdate, get_slack_settings, update_slack_settings

HELLUI = "U0CL691LJ6M"
BOT_ENV = {"SLACK_BOT_TOKEN": "xoxb-test", "SLACK_CHANNEL_ID": "C0TEST", "SLACK_WEBHOOK_URL": "https://hooks.slack.test/x",
           "SLACK_MENTION_USER_IDS": HELLUI, "SLACK_APP_URL": "https://optimuspack.test"}


class FakeSlack:
    """Stands in for the Slack Web API: records calls, hands out message timestamps."""

    def __init__(self):
        self.calls, self.errors, self.counter = [], [], 0

    def __call__(self, method, payload, sender=None):
        self.calls.append((method, payload))
        if self.errors:
            return "failed", self.errors.pop(0), {"ok": False}
        self.counter += 1
        return "sent", None, {"ok": True, "ts": f"{self.counter}.000", "channel": payload.get("channel")}

    def posts(self):
        return [payload for method, payload in self.calls if method == "chat.postMessage"]

    def updates(self):
        return [payload for method, payload in self.calls if method == "chat.update"]


class ThreadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "threads.db"
        database.init_db()
        with database.connect() as db:
            self.order_id = db.execute("SELECT id FROM orders ORDER BY id LIMIT 1").fetchone()["id"]
        self.order = {"id": self.order_id, "order_number": "PO-T1", "client": "Acme",
                      "plan": {"result": {"boxes": [], "box_count": 1, "unit_count": 6}}}
        self.package = {"order_id": self.order_id, "po": "PO-T1", "customer": "Acme", "destination": "DE",
                        "items": 6, "boxes": ["B3"], "carrier": "DHL", "tracking": "JD1"}
        env = mock.patch.dict(os.environ, BOT_ENV)
        env.start()
        self.addCleanup(env.stop)
        self.slack = FakeSlack()
        for target, value in (("app.slack_outbox.slack_notify.bot_call", self.slack),
                              ("app.slack_outbox.slack_notify.webhook_post", mock.Mock(return_value=("sent", None)))):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Background sends run inline, so the tests see their result.
        inline = mock.patch("app.slack_outbox.threading.Thread",
                            side_effect=lambda target, args, daemon: mock.Mock(start=lambda: target(*args)))
        inline.start()
        self.addCleanup(inline.stop)

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def last_row(self):
        with database.connect() as db:
            return dict(db.execute("SELECT * FROM slack_outbox ORDER BY id DESC LIMIT 1").fetchone())

    def make_due(self):
        with database.connect() as db:
            db.execute("UPDATE slack_outbox SET next_attempt_at = '2000-01-01T00:00:00+00:00' WHERE status = 'pending'")

    def test_order_life_cycle_stays_in_one_thread(self):
        self.assertEqual(slack_events.order_saved(self.order, actor="Ana"), "sent")
        root = self.slack.posts()[0]
        self.assertNotIn("thread_ts", root)
        self.assertIn(f"<@{HELLUI}>", json.dumps(root))  # Hellui is told about the new order
        thread = slack_outbox.thread_of(self.order_id)
        self.assertEqual((thread["channel"], thread["ts"]), ("C0TEST", "1.000"))

        slack_events.package_packed(self.package, "Hellui")
        reply = self.slack.posts()[1]
        self.assertEqual(reply["thread_ts"], "1.000")
        self.assertNotIn(f"<@{HELLUI}>", json.dumps(reply))  # no mention on "packed" by default
        update = self.slack.updates()[-1]
        self.assertEqual((update["ts"], update["text"]), ("1.000", "✅ Order PO-T1 packed — ready for pickup"))

        slack_events.package_picked_up(self.package, {"status": "sent", "recipients": ["a@b.c"]}, "Hellui")
        self.assertEqual(self.slack.posts()[2]["thread_ts"], "1.000")
        self.assertEqual(self.slack.updates()[-1]["text"], "🚚 Order PO-T1 picked up — on its way")
        self.assertEqual(slack_outbox.thread_of(self.order_id)["status_title"], "🚚 Order PO-T1 picked up — on its way")
        self.assertEqual(self.last_row()["via"], "bot")

    def test_update_replies_with_changes_and_refreshes_the_first_message(self):
        slack_events.order_saved(self.order)
        changed = {**self.order, "plan": {"result": {"boxes": [], "box_count": 2, "unit_count": 9}}}
        self.assertEqual(slack_events.order_saved(changed, ["➕ Added 3 × Mug"], actor="Ana"), "sent")
        reply = self.slack.posts()[1]
        self.assertEqual(reply["thread_ts"], "1.000")
        self.assertIn("Added 3 × Mug", json.dumps(reply, ensure_ascii=False))
        update = self.slack.updates()[-1]
        self.assertEqual(update["text"], "🔄 Order PO-T1 updated — ready to pack")
        self.assertIn("*Units:*\\n9", json.dumps(update))  # the first message shows the current plan
        self.assertIn("Last updated by *Ana*", json.dumps(update))

    def test_reply_waits_for_the_first_message(self):
        self.slack.errors = ["ratelimited"]  # the "ready to pack" message fails once
        self.assertEqual(slack_events.order_saved(self.order), "failed")
        waiting = slack_outbox.enqueue("package_packed", {"text": "packed"}, wait=True,
                                       order_id=self.order_id, thread_role="reply")
        self.assertEqual(waiting, "waiting")
        self.assertEqual(self.last_row()["attempts"], 0)
        self.make_due()
        self.assertEqual(slack_outbox.retry_due(), 2)  # first message, then the reply
        posts = self.slack.posts()
        self.assertNotIn("thread_ts", posts[1])
        self.assertEqual(posts[2]["thread_ts"], "1.000")

    def test_order_saved_before_threads_starts_its_thread_with_the_next_event(self):
        slack_events.package_packed(self.package)
        self.assertNotIn("thread_ts", self.slack.posts()[0])
        self.assertEqual(slack_outbox.thread_of(self.order_id)["ts"], "1.000")
        slack_events.package_picked_up(self.package)
        self.assertEqual(self.slack.posts()[1]["thread_ts"], "1.000")

    def test_webhook_is_the_backup(self):
        self.slack.errors = ["not_in_channel"]  # a retry would not fix it: webhook now
        self.assertEqual(slack_events.order_saved(self.order), "sent")
        row = self.last_row()
        self.assertEqual(row["via"], "webhook")
        self.assertIn("not_in_channel", row["last_error"])
        self.assertIsNone(slack_outbox.thread_of(self.order_id))

    def test_temporary_bot_errors_retry_before_using_the_webhook(self):
        self.slack.errors = ["ratelimited"] * slack_outbox.MAX_ATTEMPTS
        self.assertEqual(slack_events.order_saved(self.order), "failed")
        self.assertEqual(self.last_row()["status"], "pending")
        for _ in range(slack_outbox.MAX_ATTEMPTS - 1):
            self.make_due()
            slack_outbox.retry_due()
        row = self.last_row()
        self.assertEqual((row["status"], row["via"]), ("sent", "webhook"))

    def test_mention_settings(self):
        settings = get_slack_settings()
        self.assertEqual(settings["mode"], "bot")
        self.assertTrue(settings["webhook_backup"])
        self.assertEqual(settings["mentions"]["user_ids"], [HELLUI])
        from fastapi import HTTPException
        with self.assertRaises(HTTPException):
            update_slack_settings(SlackSettingsUpdate(mentions=SlackMentionsUpdate(user_ids=["hellui"])))
        update_slack_settings(SlackSettingsUpdate(mentions=SlackMentionsUpdate(events={"order_new": False})))
        slack_events.order_saved(self.order)
        self.assertNotIn("<@", json.dumps(self.slack.posts()[-1]))
        update_slack_settings(SlackSettingsUpdate(mentions=SlackMentionsUpdate(user_ids=[], events={"order_new": True})))
        self.assertEqual(get_slack_settings()["mentions"]["user_ids"], [])  # saved list wins over the .env default


if __name__ == "__main__":
    unittest.main()
