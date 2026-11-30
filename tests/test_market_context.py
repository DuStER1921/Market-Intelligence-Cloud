import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import Mock
from scripts import market_context as c,official_news_storage as n
from scripts import macro_features as m
from scripts.drive_storage import StorageError
from scripts.partition_store import unpack
from test_production_collectors import MemoryStore
from test_macro_features import snapshot,NOW
from test_official_news_replay import Durable

def macro():
    return m.features([snapshot()],NOW)

def journal():
    w=MemoryStore()
    folder=n.registry(w,True)
    n.collect(w,folder,n.NOW,lambda:n.fake(n.NOW))
    n.collect(w,folder,n.NOW+timedelta(minutes=15),lambda:n.fake(n.NOW+timedelta(minutes=15),True))
    return json.loads(unpack(w.files[(folder,n.NOW.date().isoformat()+".json.gz")][1]))

def report():
    return c.compose(macro(),{},{"status":"UNAVAILABLE","entries":[]},{},NOW)

class MarketContextTests(unittest.TestCase):
    def test_no_future_news_poll(self):
        q=c.news_context({n.NOW.date():journal()},n.NOW)
        self.assertEqual(q["latest_poll_versions"],4)
        self.assertEqual(q["unique_versions_in_observed_window"],4)
        self.assertFalse(any(x["title"]=="Synthetic revised" for x in q["entries"]))
    def test_revision_and_first_observation(self):
        q=c.news_context({n.NOW.date():journal()},n.NOW+timedelta(minutes=16))
        self.assertEqual((q["latest_poll_versions"],q["unique_versions_in_observed_window"]),(4,5))
        fed=next(x for x in q["entries"] if x["source"]=="FED_MONETARY")
        self.assertEqual(fed["first_observed_in_window_utc"],n.NOW.isoformat())
    def test_stale_news(self):
        self.assertEqual(c.news_context({n.NOW.date():journal()},n.NOW+timedelta(hours=1))["status"],"STALE")
    def test_no_news_not_neutral(self):
        self.assertEqual(c.news_context({},NOW)["status"],"UNAVAILABLE")
    def test_scope_and_no_fake_market_data(self):
        q=report()
        self.assertEqual(q["crypto"]["status"],"BLOCKED")
        self.assertEqual(q["stocks"]["status"],"BLOCKED")
        self.assertFalse(q["trade_signals"])
        self.assertFalse(q["historical_pit"])
    def test_future_macro_rejected(self):
        with self.assertRaisesRegex(StorageError,"MACRO_FUTURE"):
            c.compose(macro(),{},{"status":"UNAVAILABLE","entries":[]},{},NOW-timedelta(seconds=1))
    def test_real_news_readonly_reconstruction(self):
        w=Durable()
        w.meta["name"]=n.REAL
        folder=n.registry(w,False)
        n.collect(w,folder,n.NOW,lambda:n.fake(n.NOW))
        w.write=Mock(side_effect=AssertionError)
        q,manifest=c.read_news(w,n.NOW)
        self.assertEqual((q["latest_poll_versions"],manifest["objects_verified"]),(4,2))
        w.write.assert_not_called()
    def test_publish_idempotency_and_regression(self):
        w=MemoryStore();w.check_budget=Mock()
        q=report()
        self.assertEqual(c.publish(w,q),"created")
        self.assertEqual(c.publish(w,q),"unchanged")
        later={**q,"generated_at_utc":(NOW+timedelta(seconds=1)).isoformat()}
        self.assertEqual(c.publish(w,later),"updated")
        with self.assertRaisesRegex(StorageError,"OUTPUT_REGRESSION"):
            c.publish(w,q)
