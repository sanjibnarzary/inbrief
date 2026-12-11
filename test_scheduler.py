import unittest
from datetime import datetime, timedelta, timezone

import scheduler


class SchedulerTests(unittest.TestCase):
    def test_schedule_uses_eight_am_and_six_pm(self):
        local_timezone = timezone(timedelta(hours=5, minutes=30))
        morning = datetime(2026, 12, 11, 7, 59, tzinfo=local_timezone)
        evening = datetime(2026, 12, 11, 8, 0, tzinfo=local_timezone)
        overnight = datetime(2026, 12, 11, 18, 0, tzinfo=local_timezone)

        self.assertEqual(scheduler.next_run(morning, [8, 18]).hour, 8)
        self.assertEqual(scheduler.next_run(evening, [8, 18]).hour, 18)
        self.assertEqual(scheduler.next_run(overnight, [8, 18]).hour, 8)
        self.assertEqual(scheduler.next_run(overnight, [8, 18]).date().day, 12)

    def test_parse_hours_rejects_invalid_times(self):
        with self.assertRaises(ValueError):
            scheduler.parse_hours("8,24")
        self.assertEqual(scheduler.parse_hours("18,8,8"), [8, 18])


if __name__ == "__main__":
    unittest.main()
