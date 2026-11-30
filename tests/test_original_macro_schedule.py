import unittest
from datetime import datetime,timezone,timedelta
from scripts import original_macro_schedule as s

class PilotScheduleTests(unittest.TestCase):
    def at(self,y,m,d,h=22):
        return datetime(y,m,d,h,17,tzinfo=timezone.utc)
    def test_first_day_already_captured(self):
        self.assertEqual(s.action(self.at(2026,11,30)),"skip")
    def test_six_daily_captures(self):
        for day in range(1,7):
            self.assertEqual(s.action(self.at(2026,12,day)),"collect")
    def test_final_audit_only(self):
        self.assertEqual(s.action(self.at(2026,12,7)),"audit")
    def test_expired_and_next_year_skip(self):
        for now in (self.at(2026,12,8),self.at(2027,12,1),self.at(2025,12,5),
                    self.at(2026,11,29)):
            self.assertEqual(s.action(now),"skip")
    def test_utc_only(self):
        for now in (datetime(2026,12,1),datetime(2026,12,1,tzinfo=timezone(timedelta(hours=1)))):
            with self.assertRaisesRegex(ValueError,"CLOCK"):
                s.action(now)
