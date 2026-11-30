"""P6A integration checks with prior synthetic fixtures and mutation denial."""
import copy
import unittest
from unittest.mock import Mock
from scripts import integration_audit as a
from scripts.drive_storage import StorageError, require, MIME_FOLDER
from scripts.partition_store import SCHEMA, JSON, GZIP, json_bytes, pack
from test_production_collectors import MemoryStore

class FixtureStore(MemoryStore):
    parent="parent"
    def __init__(self):
        super().__init__()
        self.drive=Mock()
        self.drive.private.side_effect=lambda ident:copy.deepcopy(self.folders[ident])
        self.folders={}
    def folder(self,parent,name):
        if name not in self.folders:
            self.folders[name]={"id":name,"name":name,"parents":[parent],"mimeType":MIME_FOLDER,
                                "appProperties":{"mic_schema":SCHEMA,"kind":"dataset"}}
        return name
    def lookup(self,parent,name):
        if parent==self.root:
            return copy.deepcopy(self.folders.get(name))
        return super().lookup(parent,name)
    def verify_meta(self,meta,parent,name,mime,props=None):
        super().verify_meta(meta,parent,name,mime)
        require(props is None or meta["appProperties"]==props,"METADATA")
        return meta

def fixture():
    st=FixtureStore()
    a.b.synthetic_acceptance(st)
    a.s.synthetic(st)
    a.d.synthetic(st)
    a.m.synthetic(st)
    return st

class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed=fixture()
    def setUp(self):
        self.store=copy.deepcopy(self.seed)
        self.store.drive.private.side_effect=lambda ident:copy.deepcopy(self.store.folders[ident])
    def test_full_audit_and_stable_manifest(self):
        before=self.store.writes
        x=a.audit(self.store);y=a.audit(self.store)
        self.assertEqual(x,y)
        self.assertEqual((x["datasets"],x["registries"],x["partitions"],x["objects_verified"]),(8,8,14,22))
        self.assertEqual(self.store.writes,before)
    def test_deleted_tail_detected_without_repair(self):
        del self.store.files[(a.b.SYNTH_FOLDER,"2020-01-02.csv.gz")]
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"AUDIT_INVENTORY_MISMATCH"):
            a.audit(self.store)
        self.assertEqual(self.store.writes,before)
    def test_deleted_old_partition_detected(self):
        del self.store.files[(a.b.SYNTH_FOLDER,"2020-01-01.csv.gz")]
        with self.assertRaisesRegex(StorageError,"AUDIT_INVENTORY_MISMATCH"):
            a.audit(self.store)
    def test_corrupt_old_partition_detected(self):
        k=(a.b.SYNTH_FOLDER,"2020-01-01.csv.gz")
        meta,data=self.store.files[k]
        self.store.files[k]=(meta,data+b"broken")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            a.audit(self.store)
    def test_extra_partition_detected(self):
        self.store.write(a.b.SYNTH_FOLDER,"unexpected.json",JSON,json_bytes({}),{"kind":"extra"})
        with self.assertRaisesRegex(StorageError,"AUDIT_INVENTORY_MISMATCH"):
            a.audit(self.store)
    def test_missing_folder_does_not_create(self):
        del self.store.folders[a.b.SYNTH_FOLDER]
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"AUDIT_MISSING_DATASET"):
            a.audit(self.store)
        self.assertEqual(self.store.writes,before)
    def test_write_and_production_folder_forbidden(self):
        reader=a.ReadOnlyAudit(self.store)
        with self.assertRaisesRegex(StorageError,"AUDIT_WRITE_FORBIDDEN"):
            reader.write(None)
        with self.assertRaisesRegex(StorageError,"AUDIT_SCOPE"):
            reader.folder(reader.root,"binance_spot_5m_v1")
    def test_registry_wrong_source_rejected(self):
        key=(a.b.SYNTH_FOLDER,a.REG)
        meta,_=self.store.files[key]
        value=a.b.registry_value(a.b.SYMBOLS,a.START*1000,"WRONG")
        raw=json_bytes(value)
        meta["appProperties"]["sha256"]=a.hashlib.sha256(raw).hexdigest()
        meta["size"]=str(len(raw))
        self.store.files[key]=(meta,raw)
        with self.assertRaisesRegex(StorageError,"AUDIT_REGISTRY_MISMATCH"):
            a.audit(self.store)
    def test_changed_inventory_during_audit(self):
        original=self.store.children
        calls={}
        def children(folder):
            rows=original(folder)
            calls[folder]=calls.get(folder,0)+1
            if folder==a.b.SYNTH_FOLDER and calls[folder]>1:
                return rows[:-1]
            return rows
        self.store.children=children
        with self.assertRaisesRegex(StorageError,"AUDIT_INVENTORY_CHANGED"):
            a.audit(self.store)
    def test_no_partial_coverage_pass(self):
        reader=a.ReadOnlyAudit(self.store)
        reader.folder(reader.root,a.b.SYNTH_FOLDER)
        with self.assertRaisesRegex(StorageError,"AUDIT_DATASET_COVERAGE"):
            reader.finish()

if __name__=="__main__":
    unittest.main()
