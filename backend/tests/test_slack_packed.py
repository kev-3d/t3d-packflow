import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from app import checklist_routes, database
from app.checklist_routes import ChecklistAction, update_checklist
from app.slack_notify import build_packed_message, notify_package_packed
from tests.test_checklist import ChecklistTest

PACKAGE = {
    "po": "PO-123", "customer": "Fbrc8 LLC", "destination": "DE", "items": 5, "boxes": ["B3", "B5"],
    "carrier": "DHL", "tracking": "JD0123", "pickup_date": "2026-11-30", "pickup_slot": "morning",
}
REAL_ANNOUNCE = checklist_routes._announce_packed  # captured before the tests patch it
CLEAN_ENV = {"SLACK_WEBHOOK_URL": "", "SLACK_BOT_TOKEN": "", "SLACK_CHANNEL_ID": ""}


class PackedMessageTest(unittest.TestCase):
    def test_message_says_packed_and_ready_for_pickup(self):
        message = build_packed_message(PACKAGE)
        self.assertIn("PO-123 packed", message["text"])
        self.assertIn("ready for pickup", message["text"])
        body = str(message["blocks"])
        for expected in ["Fbrc8 LLC", "B3, B5", "DHL · JD0123", "30/11/2026 · Morning"]:
            self.assertIn(expected, body)

    def test_message_without_pickup_or_boxes(self):
        body = str(build_packed_message({"po": "PO-1"})["blocks"])
        self.assertIn("Not scheduled yet", body)

    def test_webhook_is_used(self):
        sender = mock.Mock(return_value={"ok": True})
        with mock.patch.dict(os.environ, {**CLEAN_ENV, "SLACK_WEBHOOK_URL": "https://hooks.slack.test/x"}):
            self.assertEqual(notify_package_packed(PACKAGE, sender), "sent")
        self.assertEqual(sender.call_args.args[0], "https://hooks.slack.test/x")

    def test_skipped_without_configuration(self):
        sender = mock.Mock()
        with mock.patch.dict(os.environ, CLEAN_ENV):
            self.assertEqual(notify_package_packed(PACKAGE, sender), "skipped")
        sender.assert_not_called()

    def test_slack_errors_never_raise(self):
        env = {**CLEAN_ENV, "SLACK_WEBHOOK_URL": "https://hooks.slack.test/x"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(notify_package_packed(PACKAGE, mock.Mock(side_effect=OSError("down"))), "failed")
            self.assertEqual(notify_package_packed(PACKAGE, mock.Mock(return_value={"ok": False, "error": "x"})), "failed")


class PackedRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "test.db"
        database.init_db()
        _, self.shipment_id = ChecklistTest.finished_order(self)
        patcher = mock.patch.object(checklist_routes, "_announce_packed")
        self.announce = patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        database.DB_PATH = self.original
        self.tmp.cleanup()

    def act(self, action):
        return update_checklist(self.shipment_id, ChecklistAction(action=action))

    def test_pack_announces_once_with_the_package(self):
        package = self.act("pack")
        self.announce.assert_called_once_with(package, "")  # no signed-in user in tests
        self.assertEqual(package["status"], "packed")
        with self.assertRaises(HTTPException) as repeated:  # second click / drag: refused, no second message
            self.act("pack")
        self.assertEqual(repeated.exception.status_code, 409)
        self.announce.assert_called_once()

    def test_other_actions_do_not_announce(self):
        self.act("pack")
        self.announce.reset_mock()
        self.act("unpack")
        update_checklist(self.shipment_id, ChecklistAction(action="assign_pickup", pickup_date="2026-12-01", pickup_slot="morning"))
        self.act("pack")  # packing again after an undo does announce
        self.assertEqual(self.announce.call_count, 1)
        self.announce.reset_mock()
        self.act("pick_up")
        self.announce.assert_not_called()

    def test_announce_goes_through_the_slack_events(self):
        with mock.patch.object(checklist_routes.slack_events, "package_packed") as packed:
            REAL_ANNOUNCE(PACKAGE, "Ana")  # the unpatched helper
        packed.assert_called_once_with(PACKAGE, "Ana")


if __name__ == "__main__":
    unittest.main()
