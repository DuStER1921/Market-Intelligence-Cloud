"""P3 offline contracts; synthetic storage only, no credentials or provider calls."""
import unittest
from unittest.mock import patch
import pandas as pd
from scripts import stock_collector as s
from scripts.drive_storage import StorageError
from test_production_collectors import MemoryStore, FOLDER

NOW=pd.Timestamp("2026-11-28T12:00:00Z")
EARLY=pd.Timestamp("2026-11-27T15:02:00Z")
START="2026-11-25"
FRIDAY="2026-11-27"

class StockCollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal=s.calendar(NOW)

    def test_fixed_universe(self):
        self.assertEqual((len(s.INTRADAY),len(s.DAILY),len(set(s.DAILY))),(12,27,27))

    def test_holiday_and_early_close(self):
        days=s.available_sessions(self.cal,"intraday",NOW,START)
        self.assertEqual([s.session_name(d) for d in days],[START,FRIDAY])
        regular,complete=s.grid(self.cal,START,"intraday",NOW)
        early,early_complete=s.grid(self.cal,FRIDAY,"intraday",NOW)
        self.assertEqual((len(regular),len(early),complete,early_complete),(78,42,True,True))

    def test_delayed_partial_session(self):
        grid,complete=s.grid(self.cal,FRIDAY,"intraday",EARLY)
        self.assertEqual(len(grid),3)
        self.assertEqual(s.iso(grid[-1]),"2026-11-27T14:40:00+00:00")
        self.assertFalse(complete)

    def test_last_bar_after_close(self):
        g,complete=s.grid(self.cal,FRIDAY,"intraday",pd.Timestamp("2026-11-27T18:16:59Z"))
        self.assertEqual(len(g),41)
        self.assertFalse(complete)
        g,complete=s.grid(self.cal,FRIDAY,"intraday",pd.Timestamp("2026-11-27T18:17:00Z"))
        self.assertEqual(len(g),42)
        self.assertTrue(complete)

    def test_daily_waits_next_ny_date(self):
        self.assertEqual(len(s.grid(self.cal,FRIDAY,"daily",pd.Timestamp("2026-11-28T04:59:59Z"))[0]),0)
        self.assertEqual(len(s.grid(self.cal,FRIDAY,"daily",pd.Timestamp("2026-11-28T05:00:00Z"))[0]),1)

    def test_dst(self):
        a,_=s.grid(self.cal,"2026-03-06","intraday",NOW)
        b,_=s.grid(self.cal,"2026-03-09","intraday",NOW)
        self.assertEqual((a[0].hour,b[0].hour),(14,13))

    def test_preopen_uses_prior_completed_session(self):
        d=s.available_sessions(self.cal,"intraday",pd.Timestamp("2026-11-30T14:45:00Z"))
        self.assertEqual(s.session_name(d[-1]),FRIDAY)

    def test_synthetic_full_and_replay(self):
        store=MemoryStore()
        # Each dataset must have a separate folder, as on real Drive.
        with patch.object(store,"folder",side_effect=lambda parent,name:name):
            report=s.synthetic(store)
            self.assertEqual(report["datasets"]["intraday"]["rows"],1440)
            self.assertEqual(report["datasets"]["daily"]["rows"],54)
            before=store.writes
            self.assertEqual(s.synthetic(store)["status"],"PASS")
            self.assertEqual(store.writes,before)

    def test_append_preserves_observation_and_seals(self):
        store=MemoryStore()
        a=s.collect(store,FOLDER,"intraday",self.cal,EARLY,"SYNTHETIC",s.fake_fetch,START)
        self.assertEqual(a["new_rows"],12*81)
        b=s.collect(store,FOLDER,"intraday",self.cal,NOW,"SYNTHETIC",s.fake_fetch,START)
        self.assertEqual((b["updated"],b["new_rows"]),(1,12*39))
        m=store.lookup(FOLDER,s.session_file(FRIDAY))
        self.assertEqual(m["appProperties"]["state"],"sealed")
        self.assertEqual(s.collect(store,FOLDER,"intraday",self.cal,NOW,"SYNTHETIC",s.fake_fetch,START)["new_rows"],0)

    def test_revision_fails_without_write(self):
        store=MemoryStore()
        s.collect(store,FOLDER,"intraday",self.cal,EARLY,"SYNTHETIC",s.fake_fetch,START)
        before=store.writes
        def changed(*args):
            rows=s.fake_fetch(*args)
            r=list(rows[0]);r[6]="100";rows[0]=tuple(r)
            return rows
        with self.assertRaisesRegex(StorageError,"STOCK_PROVIDER_REVISION_CONFLICT"):
            s.collect(store,FOLDER,"intraday",self.cal,NOW,"SYNTHETIC",changed,START)
        self.assertEqual(store.writes,before)

    def test_missing_bar_fails(self):
        store=MemoryStore()
        with self.assertRaisesRegex(StorageError,"STOCK_ROW_COUNT"):
            s.collect(store,FOLDER,"intraday",self.cal,EARLY,"SYNTHETIC",
                      lambda *a:s.fake_fetch(*a)[:-1],START)
        self.assertEqual(store.writes,1) # registry only

    def test_missing_historical_session_fails(self):
        store=MemoryStore()
        s.collect(store,FOLDER,"daily",self.cal,NOW,"SYNTHETIC",s.fake_fetch,START)
        del store.files[(FOLDER,s.session_file(START))]
        with self.assertRaisesRegex(StorageError,"STOCK_HISTORICAL_GAP"):
            s.collect(store,FOLDER,"daily",self.cal,NOW,"SYNTHETIC",s.fake_fetch,START)

    def test_invalid_trade_count(self):
        bar={"o":10,"h":12,"l":9,"c":11,"v":100,"vw":10,"n":-1}
        with self.assertRaisesRegex(StorageError,"INVALID_TRADE_COUNT"):
            s.canonical_bar(bar)

    def test_daily_raw_and_adjusted_separate(self):
        expected,_=s.grid(self.cal,FRIDAY,"daily",NOW)
        rows=s.fake_fetch("daily",s.DAILY,FRIDAY,expected,None,self.cal)
        self.assertEqual((rows[0][6],rows[0][7],rows[0][10]),("101","1000","99"))
        s.validate_rows(rows,s.DAILY,FRIDAY,expected,"daily",self.cal)

    def test_probe_uses_sip_raw_and_all_no_fallback(self):
        expected,_=s.grid(self.cal,FRIDAY,"daily",NOW)
        raw={k:[{"t":s.iso(expected[0]),"o":10,"h":12,"l":9,"c":11,"v":100,"vw":10,"n":3}] for k in s.DAILY}
        adj={k:[{"t":s.iso(expected[0]),"c":9}] for k in s.DAILY}
        with patch.object(s.alpaca,"fetch_bars",side_effect=[(raw,1),(adj,1)]) as get:
            rows=s.fetch_real("daily",s.DAILY,FRIDAY,expected,{"test":"test"},self.cal)
        self.assertEqual(len(rows),27)
        self.assertEqual([x.args[1:3] for x in get.call_args_list],[("sip","1Day"),("sip","1Day")])
        self.assertEqual([x.args[5] for x in get.call_args_list],["raw","all"])

if __name__=="__main__":
    unittest.main()
