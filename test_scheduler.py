import unittest
from datetime import datetime, timedelta, timezone

import scheduler


class SchedulerTests(unittest.TestCase):
    def test_schedule_uses_four_daily_times(self):
        local_timezone = timezone(timedelta(hours=5, minutes=30))
        hours = [0, 6, 12, 18]

        midnight = datetime(2026, 12, 12, 0, 0, tzinfo=local_timezone)
        six_am = datetime(2026, 12, 12, 6, 0, tzinfo=local_timezone)
        noon = datetime(2026, 12, 12, 12, 0, tzinfo=local_timezone)
        six_pm = datetime(2026, 12, 12, 18, 0, tzinfo=local_timezone)
        before_midnight = datetime(2026, 12, 12, 23, 59, tzinfo=local_timezone)

        self.assertEqual(scheduler.next_run(midnight, hours).hour, 6)
        self.assertEqual(scheduler.next_run(six_am, hours).hour, 12)
        self.assertEqual(scheduler.next_run(noon, hours).hour, 18)
        self.assertEqual(scheduler.next_run(six_pm, hours).hour, 0)
        self.assertEqual(scheduler.next_run(six_pm, hours).date().day, 13)
        self.assertEqual(scheduler.next_run(before_midnight, hours).hour, 0)
        self.assertEqual(scheduler.next_run(before_midnight, hours).date().day, 13)

    def test_parse_hours_rejects_invalid_times(self):
        with self.assertRaises(ValueError):
            scheduler.parse_hours("8,24")
        self.assertEqual(scheduler.parse_hours("18,8,8"), [8, 18])


if __name__ == "__main__":
    unittest.main()
