import os
import unittest
from datetime import date
from unittest import mock

from app.priority import business_days_until, suggestion
from app.slack_notify import build_message

# Wednesday 2026-12-16.
TODAY = date(2026, 12, 16)


class PrioritySuggestionTests(unittest.TestCase):
    def test_business_days_skip_weekends(self):
        self.assertEqual(business_days_until(date(2026, 12, 18), TODAY), 2)   # Friday
        self.assertEqual(business_days_until(date(2026, 12, 21), TODAY), 3)   # next Monday
        self.assertEqual(business_days_until(TODAY, TODAY), 0)
        self.assertEqual(business_days_until(date(2026, 12, 15), TODAY), -1)

    def test_suggests_high_for_a_close_or_overdue_requested_date(self):
        order = {"priority": "medium", "status": "needs_review", "requested_date": "2026-12-21"}
        self.assertEqual(suggestion(order, TODAY), "high")
        self.assertEqual(suggestion({**order, "requested_date": "2026-12-10"}, TODAY), "high")

    def test_no_suggestion_when_far_missing_high_or_done(self):
        order = {"priority": "medium", "status": "needs_review", "requested_date": "2026-12-22"}
        self.assertIsNone(suggestion(order, TODAY))                                   # 4 business days
        self.assertIsNone(suggestion({**order, "requested_date": None}, TODAY))
        self.assertIsNone(suggestion({**order, "requested_date": "not a date"}, TODAY))
        close = {**order, "requested_date": "2026-12-17"}
        self.assertIsNone(suggestion({**close, "priority": "high"}, TODAY))
        self.assertIsNone(suggestion({**close, "status": "shipped"}, TODAY))

    def test_threshold_comes_from_the_environment(self):
        order = {"priority": "low", "status": "ready", "requested_date": "2026-12-22"}
        with mock.patch.dict(os.environ, {"PRIORITY_SUGGEST_DAYS": "5"}):
            self.assertEqual(suggestion(order, TODAY), "high")


class SlackPriorityTests(unittest.TestCase):
    def order(self, priority):
        return {"order_number": "PO-1", "client": "QA", "priority": priority,
                "plan": {"result": {"boxes": [], "box_count": 0}}}

    def title(self, message):
        return message["blocks"][0]["text"]["text"]

    def test_high_orders_are_flagged_in_slack(self):
        self.assertTrue(self.title(build_message(self.order("high"))).startswith("[HIGH]"))
        self.assertNotIn("[HIGH]", self.title(build_message(self.order("medium"))))


if __name__ == "__main__":
    unittest.main()
