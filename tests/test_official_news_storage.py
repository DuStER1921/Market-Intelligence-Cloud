import json
import unittest
from datetime import timedelta
from unittest.mock import Mock,patch
import requests
from scripts import official_news_storage as s
from scripts.drive_storage import StorageError,digest
from scripts.partition_store import pack,unpack,json_bytes
from test_production_collectors import MemoryStore

class OfficialNewsStorageTests(unittest.TestCase):
    def setUp(self):
        self.store=MemoryStore()
        self.folder=s.registry(self.store,True)

    def collect(self,now=s.NOW,fetch=None):
        return s.collect(self.store,self.folder,now,fetch or (lambda:s.fake(now)))

    def test_synthetic_replay(self):
        a=s.synthetic(self.store)
        before=self.store.writes
        self.assertEqual(a,s.synthetic(self.store))
        self.assertEqual(self.store.writes,before)

    def test_reject_external_before_partition_write(self):
        def bad():
            rows=s.fake(s.NOW)
            rows["ECB"][0]["url"]="https://example.org/press/pr/date/x"
            return rows
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"FIRST_PARTY_SCOPE"):
            self.collect(fetch=bad)
        self.assertEqual(self.store.writes,before)

    def test_reject_noncanonical_ecb(self):
        def bad():
            rows=s.fake(s.NOW)
            rows["ECB"][0]["url"]=rows["ECB"][0]["url"].replace(".eu/press",".eu//press")
            return rows
        with self.assertRaisesRegex(StorageError,"FIRST_PARTY_SCOPE"):
            self.collect(fetch=bad)

    def test_partial_batch_no_write(self):
        def bad():
            rows=s.fake(s.NOW);del rows["ECB"];return rows
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"P5_NEWS_COVERAGE"):
            self.collect(fetch=bad)
        self.assertEqual(self.store.writes,before)

    def test_reject_rehashed_out_of_scope_history(self):
        self.collect()
        key=(self.folder,s.NOW.date().isoformat()+".json.gz")
        meta,data=self.store.files[key]
        obj=json.loads(unpack(data))
        old=next(k for k,v in obj["events"].items() if v["source"]=="ECB")
        event=obj["events"].pop(old);event["url"]="https://example.org/x"
        new=s.p.news_version(event);obj["events"][new]=event
        obj["polls"][0]["sources"]["ECB"]["versions"]=[new]
        data=pack(json_bytes(obj));meta["size"]=str(len(data));meta["appProperties"]["sha256"]=digest(data)
        self.store.files[key]=(meta,data)
        with self.assertRaisesRegex(StorageError,"FIRST_PARTY_SCOPE"):
            self.collect(fetch=s.no_fetch)

    def test_ambiguous_update_recovery(self):
        self.collect()
        later=s.NOW+timedelta(seconds=s.p.SLOT)
        self.store.crash=True
        with self.assertRaises(requests.Timeout):
            self.collect(later)
        before=self.store.writes
        q=self.collect(later,s.no_fetch)
        self.assertEqual((q["outcome"],self.store.writes),("unchanged",before))

    def test_separate_registry(self):
        self.assertNotEqual(s.registry_value(True),s.registry_value(False))
        self.assertEqual(set(s.registry_value(False)["rights"]),set(s.n.RIGHTS))

    def test_capture_stops_on_failed_source(self):
        with patch.object(s.n.m,"fetch",return_value=b"fixture"), \
             patch.object(s.n,"select",return_value=([],{"status":"FAIL"})) as select:
            with self.assertRaisesRegex(StorageError,"SOURCE_NOT_READY"):
                s.capture(Mock(),lambda:s.NOW)
            select.assert_called_once()
