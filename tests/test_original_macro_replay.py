import copy
import unittest
from unittest.mock import Mock
from scripts import original_macro_storage as s
from scripts import original_macro_replay as r
from scripts.drive_storage import StorageError, MIME_FOLDER, digest
from scripts.partition_store import SCHEMA, pack, unpack, json_bytes
from test_production_collectors import MemoryStore, FOLDER, PARENT

class DurableMemory(MemoryStore):
    parent=PARENT
    def __init__(self):
        super().__init__()
        self.drive=Mock()
        self.meta={"id":FOLDER,"parents":[self.root],"name":s.FOLDER,"mimeType":MIME_FOLDER,
                   "appProperties":{"mic_schema":SCHEMA,"kind":"dataset"}}
        self.drive.private.return_value=self.meta
    def lookup(self,parent,name):
        if parent==self.root and name==s.FOLDER:
            return copy.deepcopy(self.meta)
        return super().lookup(parent,name)
    def verify_meta(self,meta,parent,name,mime,props=None):
        super().verify_meta(meta,parent,name,mime)
        if props is not None and meta["appProperties"]!=props:
            raise StorageError("META")
        return meta

class OriginalReplayTests(unittest.TestCase):
    def setUp(self):
        writer=DurableMemory()
        s.synthetic(writer)
        self.reader=DurableMemory()
        self.reader.files=copy.deepcopy(writer.files)

    def test_fresh_reader(self):
        q=r.replay(self.reader)
        self.assertEqual((q["observations"],q["revisions"],q["objects_verified"]),(52,1,3))
        self.assertEqual(q["first_observed_sha256"],r.BASELINE_FIRST)
        self.assertEqual(q["manifest_sha256"],q["baseline_manifest_sha256"])
        self.assertEqual(self.reader.writes,0)

    def test_missing_partition(self):
        del self.reader.files[(FOLDER,"2020-01-10.json.gz")]
        with self.assertRaisesRegex(StorageError,"P7C_INVENTORY"):
            r.replay(self.reader)
        self.assertEqual(self.reader.writes,0)

    def test_corrupt_payload(self):
        key=(FOLDER,"2020-01-10.json.gz")
        meta,data=self.reader.files[key]
        self.reader.files[key]=(meta,data+b"x")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            r.replay(self.reader)

    def test_validly_rehashed_wrong_value(self):
        import json
        key=(FOLDER,"2020-01-10.json.gz")
        meta,data=self.reader.files[key]
        obj=json.loads(unpack(data))
        obj["rows"][0]["value"]="102"
        new=pack(json_bytes(obj))
        meta["size"]=str(len(new));meta["appProperties"]["sha256"]=digest(new)
        self.reader.files[key]=(meta,new)
        with self.assertRaisesRegex(StorageError,"P7C_VALUE_BASELINE"):
            r.replay(self.reader)

    def test_extra_object(self):
        meta,data=copy.deepcopy(self.reader.files[(FOLDER,"2020-01-10.json.gz")])
        meta["name"]="extra.json.gz"
        self.reader.files[(FOLDER,"extra.json.gz")]=(meta,data)
        with self.assertRaisesRegex(StorageError,"P7C_INVENTORY"):
            r.replay(self.reader)

    def test_read_only_transport(self):
        session=Mock()
        drive=r.ReadOnlyDrive(session,"fake")
        for method,url in (("POST","https://www.googleapis.com/drive/v3/files"),
                           ("PATCH","https://www.googleapis.com/drive/v3/files/abc"),
                           ("GET","https://example.org/")):
            with self.assertRaisesRegex(StorageError,"P7C_TRANSPORT_FORBIDDEN"):
                drive.request(method,url)
        session.request.assert_not_called()

    def test_write_and_fetch_guards(self):
        rd=r.Reader(self.reader)
        with self.assertRaisesRegex(StorageError,"P7C_WRITE_FORBIDDEN"):
            rd.write(None)
        with self.assertRaisesRegex(StorageError,"P7C_FETCH_FORBIDDEN"):
            r.no_fetch(None)

    def test_changed_inventory_after_read(self):
        rd,folder,_=r.inspect(self.reader)
        self.reader.files[(folder,"2020-01-10.json.gz")][0]["id"]="changed"
        with self.assertRaises(StorageError):
            rd.finish()
