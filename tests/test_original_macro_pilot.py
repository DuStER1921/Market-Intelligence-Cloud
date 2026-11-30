import copy
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock
from scripts import original_macro_pilot as p, original_macro_storage as s
from scripts.drive_storage import StorageError, MIME_FOLDER
from scripts.partition_store import SCHEMA
from test_production_collectors import MemoryStore, FOLDER

START=s.FIRST
NOW=datetime(2020,1,9,0,0,tzinfo=timezone.utc)

class PilotStore(MemoryStore):
    def __init__(self):
        super().__init__()
        self.created=False
        self.drive=Mock()
        self.meta={"id":FOLDER,"parents":[self.root],"name":p.PREFIX+START.isoformat(),
                   "mimeType":MIME_FOLDER,"appProperties":{"mic_schema":SCHEMA,"kind":"dataset"}}
        self.drive.private.return_value=self.meta
        self.check_budget=Mock()
    def verify_meta(self,meta,parent,name,mime,props=None):
        super().verify_meta(meta,parent,name,mime)
        if props is not None and meta["appProperties"]!=props:
            raise StorageError("META")
        return meta
    def folder(self,parent,name):
        self.created=True
        return FOLDER
    def lookup(self,parent,name):
        if parent==self.root and name==self.meta["name"]:
            return copy.deepcopy(self.meta) if self.created else None
        return super().lookup(parent,name)

def batch(day=START):
    rows=s.fake(day)
    for row in rows:
        if row["derived"]:
            row["value"]="0"
    return {"status":"PASS","native_series":23,"normalized_series":26,"observations":len(rows)},rows

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.store=PilotStore()
    def run_pilot(self,fetch=batch,approval=p.APPROVAL,now=NOW):
        return p.collect(self.store,START,approval,fetch,lambda:now)
    def test_gate_before_any_write_or_fetch(self):
        f=Mock(side_effect=AssertionError)
        for approval,now in (("",NOW),(p.APPROVAL,NOW-timedelta(days=1)),
                             (p.APPROVAL,NOW+timedelta(days=7))):
            with self.assertRaises(StorageError):
                self.run_pilot(f,approval,now)
        f.assert_not_called()
        self.assertFalse(self.store.created)
        self.assertEqual(self.store.writes,0)
    def test_complete_and_same_day_replay(self):
        q=self.run_pilot()
        self.assertEqual((q["outcome"],q["observations"],self.store.writes),("created",26,2))
        fetch=Mock(side_effect=AssertionError)
        q=self.run_pilot(fetch)
        fetch.assert_not_called()
        self.assertEqual((q["outcome"],self.store.writes),("unchanged",2))
    def test_partial_no_folder(self):
        with self.assertRaisesRegex(StorageError,"P8_SOURCE_NOT_READY"):
            self.run_pilot(lambda:({"status":"NOT_READY"},[]))
        self.assertFalse(self.store.created)
        self.assertEqual(self.store.writes,0)
    def test_bad_spread_no_folder(self):
        def bad():
            q,rows=batch()
            next(r for r in rows if r["derived"])["value"]="1"
            return q,rows
        with self.assertRaisesRegex(StorageError,"P8_SPREAD_VALUE"):
            self.run_pilot(bad)
        self.assertFalse(self.store.created)
    def test_missing_days_counted(self):
        self.run_pilot()
        day=START+timedelta(days=2)
        q=self.run_pilot(lambda:batch(day),now=NOW+timedelta(days=2))
        self.assertEqual((q["captured_days"],q["missing_days_through_today"]),(2,1))
    def test_separate_registry(self):
        self.assertNotEqual(p.registry_value(START),s.registry_value())
        self.assertEqual(set(p.RIGHTS),{"BLS","BEA","FED","TREASURY"})
    def test_stale_observation_rejected(self):
        def bad():
            q,rows=batch()
            for row in rows:
                row["observed_at_utc"]=(NOW+timedelta(seconds=1)).isoformat()
            return q,rows
        with self.assertRaisesRegex(StorageError,"P8_CAPTURE_TIME"):
            self.run_pilot(bad)
        self.assertFalse(self.store.created)
    def test_cross_midnight_no_folder(self):
        clock=Mock(side_effect=[NOW,NOW+timedelta(days=1)])
        with self.assertRaisesRegex(StorageError,"P8_CAPTURE_CROSSED_DAY"):
            p.collect(self.store,START,p.APPROVAL,batch,clock)
        self.assertFalse(self.store.created)
    def test_budget_before_creation(self):
        self.store.check_budget.side_effect=StorageError("PROJECT_BYTE_CAP")
        with self.assertRaisesRegex(StorageError,"PROJECT_BYTE_CAP"):
            self.run_pilot()
        self.assertFalse(self.store.created)
