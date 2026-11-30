"""P5B offline storage, timestamp and historical-vintage contracts."""
import copy
import json
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock, patch
import requests
from scripts import macro_news_probe as m
from scripts import macro_news_collector as c
from scripts.drive_storage import StorageError
from test_production_collectors import MemoryStore

DAY=date(2020,1,2)
NOW=datetime(2020,1,2,0,1,tzinfo=timezone.utc)

class P5BTests(unittest.TestCase):
    def setUp(self):
        self.store=MemoryStore()
        self.macro="macro"
        self.news="news"

    def test_macro_replay_does_not_fetch(self):
        a=c.collect_macro(self.store,self.macro,DAY,c.fake_macro)
        before=self.store.writes
        fetch=Mock(side_effect=AssertionError)
        b=c.collect_macro(self.store,self.macro,DAY,fetch)
        fetch.assert_not_called()
        self.assertEqual((a["observations"],b["outcome"]),(36,"unchanged"))
        self.assertEqual(self.store.writes,before)

    def test_macro_missing_series_no_write(self):
        bad=c.fake_macro(DAY);del bad["GDPC1"]
        with self.assertRaisesRegex(StorageError,"P5_MACRO_COVERAGE"):
            c.collect_macro(self.store,self.macro,DAY,lambda _:bad)
        self.assertEqual(self.store.writes,0)

    def test_macro_wrong_observation_day_no_write(self):
        bad=c.fake_macro(DAY);bad["GDPC1"]["observed_at"]=NOW.isoformat()
        with self.assertRaisesRegex(StorageError,"P5_MACRO_CAPTURE_DAY"):
            c.collect_macro(self.store,self.macro,DAY,lambda _:bad)
        self.assertEqual(self.store.writes,0)

    def test_macro_keeps_missing_and_original_values(self):
        batch=c.fake_macro(DAY)
        r=batch["DFF"]["response"]
        r["observations"].insert(0,{**r["observations"][0],"date":"2019-12-30","value":"."})
        r["count"]=3
        r["observations"][1]["value"]="100.000"
        result=c.collect_macro(self.store,self.macro,DAY,lambda _:batch)
        _,stored,_=c.partition_read(self.store,self.macro,"macro",DAY)
        self.assertEqual(stored["series"],batch)
        self.assertEqual(result["missing_values"],1)

    def test_macro_distinct_vintages_do_not_overwrite(self):
        c.collect_macro(self.store,self.macro,DAY,c.fake_macro)
        c.collect_macro(self.store,self.macro,DAY+timedelta(days=1),c.fake_macro)
        self.assertEqual(self.store.writes,2)
        self.assertEqual(len(self.store.children(self.macro)),2)

    def test_news_replay_and_missing_slot(self):
        a=c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW))
        later=NOW+timedelta(seconds=2*c.SLOT)
        b=c.collect_news(self.store,self.news,later,lambda:c.fake_news(later))
        before=self.store.writes
        fetch=Mock(side_effect=AssertionError)
        replay=c.collect_news(self.store,self.news,later,fetch)
        fetch.assert_not_called()
        self.assertEqual((a["new_versions"],b["new_versions"],b["missing_slots_since_midnight"]),(4,0,1))
        self.assertEqual((replay["outcome"],self.store.writes),("unchanged",before))

    def test_news_revision_preserves_original(self):
        c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW))
        later=NOW+timedelta(seconds=c.SLOT)
        b=c.collect_news(self.store,self.news,later,lambda:c.fake_news(later,True))
        _,journal,_=c.partition_read(self.store,self.news,"news",DAY)
        titles={r["title"] for r in journal["events"].values() if r["source"]=="BEA"}
        self.assertEqual(titles,{"Synthetic release","Synthetic revised"})
        self.assertEqual(b["new_versions"],1)

    def test_news_stable_ids_across_utc_days(self):
        c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW))
        later=NOW+timedelta(days=1)
        c.collect_news(self.store,self.news,later,lambda:c.fake_news(later))
        _,a,_=c.partition_read(self.store,self.news,"news",DAY)
        _,b,_=c.partition_read(self.store,self.news,"news",DAY+timedelta(days=1))
        self.assertEqual(set(a["events"]),set(b["events"]))

    def test_news_missing_feed_no_write(self):
        bad=c.fake_news(NOW);del bad["ECB"]
        with self.assertRaisesRegex(StorageError,"P5_NEWS_COVERAGE"):
            c.collect_news(self.store,self.news,NOW,lambda:bad)
        self.assertEqual(self.store.writes,0)

    def test_news_cross_slot_no_write(self):
        with self.assertRaisesRegex(StorageError,"P5_NEWS_CAPTURE_SLOT"):
            c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW+timedelta(seconds=c.SLOT)))
        self.assertEqual(self.store.writes,0)

    def test_news_unknown_publication_not_fabricated(self):
        c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW))
        _,journal,_=c.partition_read(self.store,self.news,"news",DAY)
        self.assertTrue(all(x["published"] is None for x in journal["events"].values()))
        self.assertTrue(all(x["observed_at"]==NOW.isoformat() for x in journal["polls"][0]["sources"].values()))

    def test_news_failed_update_recovers_without_duplicate(self):
        c.collect_news(self.store,self.news,NOW,lambda:c.fake_news(NOW))
        later=NOW+timedelta(seconds=c.SLOT)
        self.store.crash=True
        with self.assertRaises(requests.Timeout):
            c.collect_news(self.store,self.news,later,lambda:c.fake_news(later,True))
        before=self.store.writes
        r=c.collect_news(self.store,self.news,later,Mock(side_effect=AssertionError))
        self.assertEqual((r["versions"],r["polls"],self.store.writes),(5,2,before))

    def test_integrity_failure_blocks_macro_replay(self):
        c.collect_macro(self.store,self.macro,DAY,c.fake_macro)
        key=(self.macro,DAY.isoformat()+".json.gz")
        meta,data=self.store.files[key]
        self.store.files[key]=(meta,data+b"corrupt")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            c.collect_macro(self.store,self.macro,DAY,c.fake_macro)

    def test_historical_probe_comparison_numeric_not_format(self):
        a=c.fake_macro(DAY);b=copy.deepcopy(a)
        b["CPIAUCSL"]["response"]["observations"][0]["value"]="100.0"
        b["CPIAUCSL"]["response"]["observations"][1]["value"]="101"
        q=c.revision_summary(a,b)
        self.assertEqual(q["CPIAUCSL"],{"common_numeric_observations":2,"revised_values":1})

    def test_historical_staleness_not_live_qualification(self):
        body=c.fake_macro(DAY)["DFF"]["response"]
        body["observations"][0]["date"]="2019-08-01"
        body["observations"][1]["date"]="2019-08-02"
        with self.assertRaisesRegex(m.ContractError,"FRED_STALE_SERIES"):
            m.fred_api_rows(json.dumps(body).encode(),"DFF",DAY,date(2019,1,1))
        q=m.fred_api_rows(json.dumps(body).encode(),"DFF",DAY,date(2019,1,1),require_fresh=False)
        self.assertEqual(q["freshness_policy"],"HISTORICAL_NOT_GATED")

    def test_historical_probe_only_six_requests(self):
        fake=c.fake_macro(DAY)
        subset={k:fake[k] for k in c.HISTORICAL}
        with patch.object(c,"fred_capture",return_value=subset) as fetch:
            result=c.vintage_probe(Mock(),"a"*32,NOW)
        self.assertEqual(fetch.call_count,2)
        self.assertTrue(all(x.args[3]==c.HISTORICAL and x.kwargs["require_fresh"] is False for x in fetch.call_args_list))
        self.assertEqual(result["intraday_publication_time"],"NOT_PROVEN")

    def test_synthetic_replay(self):
        with patch.object(self.store,"folder",side_effect=lambda parent,name:name):
            a=c.synthetic(self.store)
            before=self.store.writes
            b=c.synthetic(self.store)
            self.assertEqual(a,b)
            self.assertEqual((a["macro_observations"],a["news_versions"],a["news_polls"]),(72,5,3))
            self.assertEqual(self.store.writes,before)

    def test_capture_only_after_valid_response(self):
        capture={}
        day=DAY
        raw=json.dumps(c.fake_macro(day)["DFF"]["response"]).encode()
        with patch.object(m,"fetch",return_value=raw):
            q,h=m.fred_api_probe(Mock(),day,"a"*32,series_ids=("DFF",),capture=capture)
        self.assertEqual(q["DFF"]["status"],"PASS")
        self.assertEqual(capture["DFF"]["response"],json.loads(raw))
        self.assertIn("observed_at",capture["DFF"])

if __name__=="__main__":
    unittest.main()
