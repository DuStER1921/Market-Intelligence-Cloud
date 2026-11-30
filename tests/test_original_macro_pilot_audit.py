import copy
import json
import unittest
from datetime import timedelta
from unittest.mock import Mock
from scripts import original_macro_pilot as p, original_macro_pilot_audit as a
from scripts.drive_storage import StorageError, digest
from scripts.partition_store import unpack,pack,json_bytes
from test_original_macro_pilot import PilotStore,START,NOW,batch
from test_production_collectors import FOLDER,PARENT

class PilotAuditTests(unittest.TestCase):
    def setUp(self):
        self.store=PilotStore()
        self.store.parent=PARENT
    def add(self,offset=0):
        now=NOW+timedelta(days=offset)
        p.collect(self.store,START,p.APPROVAL,lambda:batch(now.date()),lambda:now)
    def fresh(self):
        reader=PilotStore()
        reader.parent=PARENT
        reader.created=self.store.created
        reader.files=copy.deepcopy(self.store.files)
        reader.write=Mock(side_effect=AssertionError("write forbidden"))
        return reader
    def test_missing_folder(self):
        q=a.audit(self.store,START,NOW)
        self.assertEqual((q["status"],q["captured_days"]),("NO_DATA",0))
        with self.assertRaisesRegex(StorageError,"P8_AUDIT_MISSING_FOLDER"):
            a.audit(self.store,START,NOW,True)
    def test_first_capture_fresh_process(self):
        self.add()
        reader=self.fresh()
        q=a.audit(reader,START,NOW,True)
        self.assertEqual((q["status"],q["observations"],q["objects_verified"]),("PASS",26,2))
        self.assertEqual((q["pilot_acceptance"],q["missing_completed_dates"]),("PENDING",[]))
        self.assertEqual(a.audit(reader,START,NOW,True,q["manifest_sha256"]),q)
        reader.write.assert_not_called()
    def test_gap_not_filled(self):
        self.add();self.add(2)
        q=a.audit(self.fresh(),START,NOW+timedelta(days=2),True)
        self.assertEqual(q["missing_completed_dates"],[(START+timedelta(days=1)).isoformat()])
        self.assertEqual((q["numeric_revisions"],q["unchanged_observations"]),(1,25))
    def test_expired_incomplete(self):
        self.add()
        q=a.audit(self.fresh(),START,NOW+timedelta(days=7))
        self.assertEqual((q["campaign_phase"],q["pilot_acceptance"]),("EXPIRED","INCOMPLETE"))
        self.assertEqual(len(q["missing_completed_dates"]),6)
    def test_expired_full(self):
        for i in range(7):
            self.add(i)
        q=a.audit(self.fresh(),START,NOW+timedelta(days=7))
        self.assertEqual((q["pilot_acceptance"],q["captured_days"]),("PASS",7))
        self.assertEqual(q["observations"],182)
    def test_future_capture(self):
        self.add(1)
        with self.assertRaisesRegex(StorageError,"P8_AUDIT_DATE_RANGE"):
            a.audit(self.fresh(),START,NOW)
    def test_wrong_manifest(self):
        self.add()
        with self.assertRaisesRegex(StorageError,"P8_AUDIT_BASELINE_MISMATCH"):
            a.audit(self.fresh(),START,NOW,expected_manifest="0"*64)
    def test_corrupt_capture(self):
        self.add()
        key=(FOLDER,START.isoformat()+".json.gz")
        meta,data=self.store.files[key]
        self.store.files[key]=(meta,data+b"x")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            a.audit(self.fresh(),START,NOW)
    def test_future_observation_in_capture(self):
        self.add()
        key=(FOLDER,START.isoformat()+".json.gz")
        meta,data=self.store.files[key]
        obj=json.loads(unpack(data))
        for row in obj["rows"]:
            row["observed_at_utc"]=(NOW+timedelta(seconds=1)).isoformat()
        data=pack(json_bytes(obj))
        meta["size"]=str(len(data));meta["appProperties"]["sha256"]=digest(data)
        self.store.files[key]=(meta,data)
        with self.assertRaisesRegex(StorageError,"P8_AUDIT_FUTURE_OBSERVATION"):
            a.audit(self.fresh(),START,NOW)
    def test_inventory_change(self):
        self.add()
        reader=self.fresh()
        rd=a.Reader(reader,START,FOLDER)
        reader.files[(FOLDER,START.isoformat()+".json.gz")][0]["id"]="changed"
        with self.assertRaisesRegex(StorageError,"P8_AUDIT_INVENTORY_CHANGED"):
            rd.children(FOLDER)
