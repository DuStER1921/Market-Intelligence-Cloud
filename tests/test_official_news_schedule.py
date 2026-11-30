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

    def test_wrong_day_bucket_rejected(self):
        t=n.slot(datetime(2026,12,1,tzinfo=n.UTC))
        with self.assertRaisesRegex(ValueError,"SLOT_IDENTITY"):
            n.coverage({n.START+timedelta(days=1):[t]})

class NewsFinalAuditTests(unittest.TestCase):
    def test_actual_multiday_journal_and_missing_days(self):
        from scripts import official_news_storage as s
        from test_official_news_replay import Durable
        from unittest.mock import Mock
        writer=Durable()
        writer.meta["name"]=s.REAL
        folder=s.registry(writer,False)
        for offset in (0,2):
            when=datetime.combine(n.START+timedelta(days=offset),datetime.min.time(),n.UTC)+timedelta(minutes=1)
            s.collect(writer,folder,when,lambda:s.fake(when,offset==2))
        writer.write=Mock(side_effect=AssertionError)
        q=n.final_audit(writer,datetime(2026,12,8,1,17,tzinfo=n.UTC))
        self.assertEqual((q["captured_slots"],q["missing_slots"],q["pilot_acceptance"]),(2,670,"INCOMPLETE"))
        self.assertEqual((q["objects_verified"],q["unique_versions"],q["unique_source_urls"],q["daily_version_sum"]),(3,5,4,8))
        self.assertEqual(q["writes"],0)
        writer.write.assert_not_called()
