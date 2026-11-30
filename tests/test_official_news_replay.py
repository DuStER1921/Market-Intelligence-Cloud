import copy
import unittest
from datetime import timedelta
from unittest.mock import Mock
from scripts import official_news_replay as a, official_news_storage as s
from scripts.drive_storage import StorageError,MIME_FOLDER
from scripts.partition_store import SCHEMA
from test_production_collectors import MemoryStore,FOLDER,PARENT

class Durable(MemoryStore):
    parent=PARENT
    def __init__(self):
        super().__init__()
        self.drive=Mock()
        self.meta={"id":FOLDER,"parents":[self.root],"name":s.SYNTH,"mimeType":MIME_FOLDER,
                   "appProperties":{"mic_schema":SCHEMA,"kind":"dataset"}}
        self.drive.private.return_value=self.meta
    def lookup(self,parent,name):
        if parent==self.root and name==self.meta["name"]:
            return copy.deepcopy(self.meta)
        return super().lookup(parent,name)
    def verify_meta(self,meta,parent,name,mime,props=None):
        super().verify_meta(meta,parent,name,mime)
        if props is not None and meta["appProperties"]!=props:
            raise StorageError("META")
        return meta

class NewsReplayTests(unittest.TestCase):
    def setUp(self):
        writer=Durable()
        s.synthetic(writer)
        self.reader=Durable()
        self.reader.files=copy.deepcopy(writer.files)
        self.reader.write=Mock(side_effect=AssertionError)
        self.slot=s.p.slot_at(s.NOW)+3*s.p.SLOT
        self.now=s.NOW+timedelta(hours=2)
    def test_independent_replay(self):
        q=a.audit(self.reader,True,self.slot,self.now)
        self.assertEqual((q["versions"],q["polls"],q["objects_verified"]),(5,3,2))
        self.assertEqual(q["missing_slots_between_first_and_last"],1)
        self.assertEqual(a.audit(self.reader,True,self.slot,self.now),q)
        self.reader.write.assert_not_called()
    def test_missing_registry(self):
        del self.reader.files[(FOLDER,s.p.REGISTRY)]
        with self.assertRaisesRegex(StorageError,"SYNTHETIC_INVENTORY"):
            a.audit(self.reader,True,self.slot,self.now)
    def test_corruption(self):
        key=(FOLDER,s.NOW.date().isoformat()+".json.gz")
        meta,data=self.reader.files[key]
        self.reader.files[key]=(meta,data+b"x")
        with self.assertRaisesRegex(StorageError,"OBJECT_INTEGRITY_FAIL"):
            a.audit(self.reader,True,self.slot,self.now)
    def test_future_time(self):
        with self.assertRaisesRegex(StorageError,"FUTURE_SLOT"):
            a.audit(self.reader,True,self.slot,s.NOW)
    def test_wrong_slot(self):
        with self.assertRaisesRegex(StorageError,"SYNTHETIC_SLOT"):
            a.audit(self.reader,True,self.slot-s.p.SLOT,self.now)
    def test_real_selected_day(self):
        writer=Durable()
        writer.meta["name"]=s.REAL
        folder=s.registry(writer,False)
        s.collect(writer,folder,s.NOW,lambda:s.fake(s.NOW))
        self.reader.meta["name"]=s.REAL
        self.reader.files=copy.deepcopy(writer.files)
        q=a.audit(self.reader,False,s.p.slot_at(s.NOW),self.now)
        self.assertEqual((q["scope"],q["versions"],q["polls"]),("REAL_SELECTED_UTC_DAY",4,1))
        with self.assertRaisesRegex(StorageError,"LATEST_SLOT"):
            a.audit(self.reader,False,s.p.slot_at(s.NOW)+s.p.SLOT,self.now)
    def test_readonly_write_denied(self):
        rd=a.Reader(self.reader,FOLDER,{s.p.REGISTRY})
        with self.assertRaisesRegex(StorageError,"WRITE_FORBIDDEN"):
            rd.write(None)
