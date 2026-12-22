import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from app import database, digests, slack_outbox
from app.slack_routes import DigestScheduleUpdate, SlackSettingsUpdate, get_slack_settings, update_slack_settings

SLACK_ENV = {"SLACK_WEBHOOK_URL": "https://hooks.slack.test/x", "SLACK_BOT_TOKEN": "", "SLACK_CHANNEL_ID": "",
             "PACKFLOW_APP_URL": "https://packflow.test", "AUTH_APP_URL": "", "SLACK_APP_URL": "",
             "SLACK_MENTION_USER_IDS": "", "PACKFLOW_TIMEZONE": "America/New_York"}
NY = ZoneInfo("America/New_York")


def utc(text):
    """Local New York time 'YYYY-MM-DD HH:MM' -> stored UTC ISO text."""
    return datetime.fromisoformat(text).replace(tzinfo=NY).astimezone(timezone.utc).isoformat(timespec="seconds")


class PeriodTest(unittest.TestCase):
    def test_daily_covers_yesterday_and_monday_covers_the_weekend(self):
        tuesday = digests.period_for("daily", date(2026, 12, 15))
        self.assertEqual((tuesday.start, tuesday.end), (date(2026, 12, 14), date(2026, 12, 15)))
        monday = digests.period_for("daily", date(2026, 12, 14))
        self.assertEqual((monday.start, monday.end), (date(2026, 12, 11), date(2026, 12, 14)))

    def test_weekly_is_last_monday_to_sunday(self):
        period = digests.period_for("weekly", date(2026, 12, 14))
        self.assertEqual((period.start, period.end), (date(2026, 12, 7), date(2026, 12, 14)))
        self.assertEqual(period.previous().start, date(2026, 11, 30))

    def test_monthly_crosses_the_year(self):
        period = digests.period_for("monthly", date(2027, 1, 1))
        self.assertEqual((period.start, period.end), (date(2026, 12, 1), date(2027, 1, 1)))
        self.assertEqual(period.label, "December 2026")
        self.assertEqual(period.previous().start, date(2026, 11, 1))

    def test_due_days_and_hour(self):
        monday_8 = datetime(2026, 12, 14, 8, 0, tzinfo=NY)
        self.assertTrue(all(digests.is_due(kind, monday_8, 8) for kind in ("daily", "weekly")))
        self.assertFalse(digests.is_due("monthly", monday_8, 8))
        self.assertFalse(digests.is_due("daily", monday_8.replace(hour=7), 8))
        self.assertFalse(digests.is_due("daily", datetime(2026, 12, 12, 9, tzinfo=NY), 8))  # Saturday
        self.assertTrue(digests.is_due("monthly", datetime(2027, 1, 1, 9, tzinfo=NY), 8))


class DigestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.original = database.DB_PATH
        database.DB_PATH = Path(self.tmp.name) / "digests.db"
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

    def shipment(self, po, status, packed_at=None, picked_up_at=None, pickup_date=None, forwarder="DHL"):
        with database.connect() as db:
            now = database.now_iso()
            return db.insert_returning_id(
                """INSERT INTO shipments (ship_date, client, po, destination, forwarder, pack_status, packed_at,
                       picked_up_at, pickup_date, created_at, updated_at)
                   VALUES ('2026-12-01', 'Fbrc8', ?, 'DE', ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                (po, forwarder, status, packed_at, picked_up_at, pickup_date, now, now))

    def test_daily_counts_by_local_day_and_lists_pending_overdue_first(self):
        self.shipment("PO-IN", "packed", packed_at=utc("2026-12-14 23:30"), pickup_date="2026-12-16")  # late Monday NY = Tuesday UTC
        self.shipment("PO-OUT", "packed", packed_at=utc("2026-12-15 00:10"))  # today, not yesterday
        self.shipment("PO-LATE", "packed", packed_at=utc("2026-12-10 10:00"), pickup_date="2026-12-11")
        self.shipment("PO-GONE", "picked_up", packed_at=utc("2026-12-14 09:00"), picked_up_at=utc("2026-12-14 15:00"))
        self.shipment("PO-NEW", "to_pack")
        today = date(2026, 12, 15)
        data = digests.collect(digests.period_for("daily", today), NY, today)
        self.assertEqual(sorted(row["po"] for row in data["packed"]), ["PO-GONE", "PO-IN"])
        self.assertEqual([row["po"] for row in data["picked_up"]], ["PO-GONE"])
        self.assertEqual([row["po"] for row in data["pending"]], ["PO-LATE", "PO-IN", "PO-OUT"])
        self.assertEqual((data["overdue"], data["unscheduled"], data["to_pack"]), (1, 1, 1))
        text = str(digests.build_message(data)["blocks"])
        self.assertIn("PO-LATE", text)
        self.assertIn("overdue", text)

    def test_weekly_compares_with_the_previous_week(self):
        self.shipment("A", "picked_up", packed_at=utc("2026-12-08 09:00"), picked_up_at=utc("2026-12-09 09:00"), forwarder="FedEx")
        self.shipment("B", "picked_up", packed_at=utc("2026-12-01 09:00"), picked_up_at=utc("2026-12-01 13:00"))
        today = date(2026, 12, 14)
        data = digests.collect(digests.period_for("weekly", today), NY, today)
        self.assertEqual((len(data["packed"]), len(data["picked_up"])), (1, 1))
        self.assertEqual(data["previous"], {"packed": 1, "picked_up": 1})
        self.assertEqual(data["average_hours_to_pickup"], 24.0)
        self.assertEqual(data["by_carrier"], [("FedEx", 1)])

    def test_send_due_sends_each_digest_once_per_period(self):
        self.shipment("PO-1", "packed", packed_at=utc("2026-12-11 10:00"))
        monday = datetime(2026, 12, 14, 8, 5, tzinfo=NY)
        self.assertEqual(digests.send_due(monday.replace(hour=7)), [])  # before the hour
        self.assertEqual(digests.send_due(monday), ["daily", "weekly"])
        self.assertEqual(digests.send_due(monday.replace(hour=15)), [])  # later the same day: already sent
        self.assertEqual(self.post.call_count, 2)
        with database.connect() as db:
            runs = {row["kind"]: dict(row) for row in db.execute("SELECT * FROM digest_runs")}
        self.assertEqual(runs["daily"]["period_start"], "2026-12-11")
        self.assertEqual(runs["weekly"]["outbox_status"], "sent")

    def test_switched_off_digest_is_not_sent_nor_recorded(self):
        slack_outbox.save_event_settings({"digest_weekly": False})
        self.assertEqual(digests.send_due(datetime(2026, 12, 14, 9, tzinfo=NY)), ["daily"])
        with database.connect() as db:
            self.assertEqual([row["kind"] for row in db.execute("SELECT kind FROM digest_runs")], ["daily"])

    def test_nothing_is_sent_without_slack(self):
        with mock.patch.dict(os.environ, {"SLACK_WEBHOOK_URL": ""}):
            self.assertEqual(digests.send_due(datetime(2026, 12, 14, 9, tzinfo=NY)), [])

    def test_schedule_settings(self):
        self.assertEqual(get_slack_settings()["digests"], {"timezone": "America/New_York", "hour": 8})
        saved = update_slack_settings(SlackSettingsUpdate(digests=DigestScheduleUpdate(timezone="Europe/Berlin", hour=7)))
        self.assertEqual(saved["digests"], {"timezone": "Europe/Berlin", "hour": 7})
        for bad in (DigestScheduleUpdate(timezone="Mars/Base"), DigestScheduleUpdate(hour=24)):
            with self.assertRaises(HTTPException) as refused:
                update_slack_settings(SlackSettingsUpdate(digests=bad))
            self.assertEqual(refused.exception.status_code, 422)

    def test_preview_does_not_send(self):
        result = digests.preview("daily", date(2026, 12, 15))
        self.assertEqual(result["data"]["period"]["start"], "2026-12-14")
        self.assertIn("Daily summary", result["message"]["text"])
        self.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
