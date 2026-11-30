import unittest
from datetime import datetime,timedelta,timezone
from scripts import official_news_schedule as n

class NewsScheduleTests(unittest.TestCase):
    def test_all_seven_days(self):
        for i in range(7):
            now=datetime.combine(n.START+timedelta(days=i),datetime.min.time(),n.UTC)
            self.assertEqual(n.action(now,"schedule",n.COLLECT_CRON),"collect")
    def test_expiry_and_next_year(self):
        for now in (datetime(2026,12,8,tzinfo=n.UTC),datetime(2027,12,1,tzinfo=n.UTC),
                    datetime(2026,11,30,tzinfo=n.UTC)):
            self.assertEqual(n.action(now,"schedule",n.COLLECT_CRON),"skip")
    def test_audit_only_expiry(self):
        now=datetime(2026,12,8,1,17,tzinfo=n.UTC)
        self.assertEqual(n.action(now,"schedule",n.AUDIT_CRON),"audit")
        self.assertEqual(n.action(now-timedelta(days=1),"schedule",n.AUDIT_CRON),"skip")
    def test_push_and_unknown_event(self):
        now=datetime(2026,12,1,tzinfo=n.UTC)
        self.assertEqual(n.action(now,"push",None),"verify")
        self.assertEqual(n.action(now,"workflow_dispatch",n.COLLECT_CRON),"skip")
    def test_slot_boundary(self):
        now=datetime(2026,12,1,0,14,59,tzinfo=n.UTC)
        n.gate(now,"collect",n.slot(now))
        with self.assertRaisesRegex(ValueError,"OUTSIDE_WINDOW"):
            n.gate(now+timedelta(seconds=1),"collect",n.slot(now))
    def test_full_coverage(self):
        first=datetime(2026,12,1,tzinfo=n.UTC)
        days={n.START+timedelta(days=i):[n.slot(first)+i*86400+j*900 for j in range(96)] for i in range(7)}
        self.assertEqual(n.coverage(days)["pilot_acceptance"],"PASS")
        days[n.START].pop()
        q=n.coverage(days)
        self.assertEqual((q["captured_slots"],q["missing_slots"],q["pilot_acceptance"]),(671,1,"INCOMPLETE"))
    def test_duplicate_or_outside_slot_rejected(self):
        t=n.slot(datetime(2026,12,1,tzinfo=n.UTC))
        for values in ([t,t],[t-900]):
            with self.assertRaisesRegex(ValueError,"SLOT_IDENTITY"):
                n.coverage({n.START:values})
    def test_empty_campaign(self):
        q=n.coverage({})
        self.assertEqual((q["captured_slots"],q["missing_slots"]),(0,672))
