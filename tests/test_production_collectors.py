"""Offline safety/contract tests; no network, secrets, or real market data."""
import copy
import json
import unittest
from unittest.mock import Mock, patch
import requests
from scripts import binance_collector as c
from scripts import partition_store as p
from scripts import drive_storage as d

START=1_577_836_800_000
SYMS=("BTCUSDT","ETHUSDT")
ROOT="rootABC12345"
PARENT="parentABC12345"
FOLDER="folderABC12345"
STEP=c.STEP
DAY=c.DAY

class MemoryStore:
    root=ROOT
    def __init__(self):
        self.files={}
        self.writes=0
        self.crash=False
    def folder(self,parent,name):
        return FOLDER
    def lookup(self,parent,name):
        obj=self.files.get((parent,name))
        return copy.deepcopy(obj[0]) if obj else None
    def children(self,parent):
        return [copy.deepcopy(m) for (f,_),(m,_) in self.files.items() if f==parent]
    def verify_meta(self,meta,parent,name,mime):
        d.require(meta["parents"]==[parent] and meta["name"]==name and meta["mimeType"]==mime,"METADATA")
        return meta
    def read(self,parent,name,mime,meta=None):
        m,data=self.files[(parent,name)]
        d.require(d.digest(data)==m["appProperties"]["sha256"],"OBJECT_INTEGRITY_FAIL")
        return copy.deepcopy(m),data
    def write(self,parent,name,mime,data,extra,previous=None):
        key=(parent,name)
        old=self.files.get(key)
        props={"mic_schema":p.SCHEMA,"sha256":d.digest(data),**extra}
        if old:
            if old[1]==data and old[0]["appProperties"]==props:
                return "unchanged"
            d.require(previous==old[0] and old[0]["appProperties"].get("state")=="open","IMMUTABLE")
        self.writes+=1
        self.files[key]=({"name":name,"id":old[0]["id"] if old else "synthetic"+str(self.writes),
                         "parents":[parent],"mimeType":mime,"size":str(len(data)),"appProperties":props},data)
        if self.crash:
            self.crash=False
            raise requests.Timeout()
        return "updated" if old else "created"

class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.s=MemoryStore()
        c.registry(self.s,FOLDER,SYMS,START,"SYNTHETIC")
    def run_to(self,end,fetch=c.synthetic_fetch):
        return c.collect_until(self.s,FOLDER,SYMS,START,end,fetch)
    def latest(self):
        meta,data=self.s.files[(FOLDER,c.day_name(START))]
        return c.decode(data,SYMS,START,int(meta["appProperties"]["end"]))
    def test_initial_and_replay(self):
        r=self.run_to(START+3*STEP)
        self.assertEqual((r["status"],r["created"],r["new_rows"]),("PASS",1,6))
        before=self.s.writes
        self.assertEqual(self.run_to(START+3*STEP)["new_rows"],0)
        self.assertEqual(self.s.writes,before)
    def test_append_keeps_first_observation(self):
        self.run_to(START+3*STEP)
        first=self.latest()
        r=self.run_to(START+6*STEP)
        self.assertEqual((r["updated"],r["new_rows"]),(1,6))
        second=self.latest()
        self.assertEqual(second[:3],first[:3])
        self.assertEqual(second[6:9],first[3:])
    def test_gap_backfill_crosses_midnight(self):
        self.run_to(START+STEP)
        r=self.run_to(START+DAY+3*STEP)
        self.assertEqual((r["updated"],r["created"],r["status"]),(1,1,"PASS"))
        parts=c.inventory(self.s,FOLDER,START,SYMS)
        self.assertEqual(len(parts),2)
        self.assertEqual(parts[START][0]["appProperties"]["state"],"sealed")
        self.assertEqual(parts[START+DAY][1],START+DAY+3*STEP)
    def test_no_write_on_missing_bar(self):
        def missing(symbols,a,b):
            return c.synthetic_fetch(symbols,a,b)[:-1]
        before=self.s.writes
        with self.assertRaises(d.StorageError):
            self.run_to(START+3*STEP,missing)
        self.assertEqual(self.s.writes,before)
    def test_no_write_on_revision_conflict(self):
        self.run_to(START+3*STEP)
        def changed(symbols,a,b):
            rows=c.synthetic_fetch(symbols,a,b)
            row=list(rows[0]);row[6]="10.5";rows[0]=tuple(row)
            return rows
        before=self.s.writes
        with self.assertRaisesRegex(d.StorageError,"PROVIDER_REVISION_CONFLICT"):
            self.run_to(START+4*STEP,changed)
        self.assertEqual(self.s.writes,before)
    def test_ambiguous_create_recovered_without_duplicate(self):
        self.s.crash=True
        with self.assertRaises(requests.Timeout):
            self.run_to(START+3*STEP)
        before=self.s.writes
        self.assertEqual(self.run_to(START+3*STEP)["new_rows"],0)
        self.assertEqual(self.s.writes,before)
    def test_ambiguous_update_recovered(self):
        self.run_to(START+3*STEP)
        self.s.crash=True
        with self.assertRaises(requests.Timeout):
            self.run_to(START+6*STEP)
        before=self.s.writes
        self.assertEqual(self.run_to(START+6*STEP)["new_rows"],0)
        self.assertEqual(self.s.writes,before)
    def test_catchup_is_bounded(self):
        r=self.run_to(START+4*DAY)
        self.assertEqual((r["status"],r["partitions_processed"],r["backlog_bars_per_symbol"]),("CATCHUP_REQUIRED",3,288))
        self.assertEqual(self.run_to(START+4*DAY)["status"],"PASS")
    def test_historical_hole_fails_closed(self):
        self.run_to(START+3*DAY)
        del self.s.files[(FOLDER,c.day_name(START+DAY))]
        with self.assertRaisesRegex(d.StorageError,"HISTORICAL_PARTITION_GAP"):
            self.run_to(START+3*DAY)
    def test_corrupt_latest_stops(self):
        self.run_to(START+STEP)
        key=(FOLDER,c.day_name(START))
        meta,data=self.s.files[key]
        self.s.files[key]=(meta,data+b"corrupt")
        with self.assertRaisesRegex(d.StorageError,"OBJECT_INTEGRITY_FAIL"):
            self.run_to(START+2*STEP)
    def test_registry_is_immutable(self):
        with self.assertRaisesRegex(d.StorageError,"REGISTRY_MISMATCH"):
            c.registry(self.s,FOLDER,("SOLUSDT",),START,"SYNTHETIC")
    def test_clock_regression(self):
        self.run_to(START+3*STEP)
        with self.assertRaisesRegex(d.StorageError,"CUTOFF_BEHIND_DURABLE_DATA"):
            self.run_to(START+STEP)
    def test_invalid_ohlc_and_future_observation(self):
        rows=c.synthetic_fetch(SYMS,START,START+STEP)
        x=list(rows[0]);x[4]="1";rows[0]=tuple(x)
        with self.assertRaises(ValueError):
            c.validate_rows(rows,SYMS,START,START+STEP)
        rows=c.synthetic_fetch(SYMS,START,START+STEP)
        x=list(rows[0]);x[12]=str(START);rows[0]=tuple(x)
        with self.assertRaises(d.StorageError):
            c.validate_rows(rows,SYMS,START,START+STEP)
    def test_exact_decimal_not_rounded(self):
        s="12345678901234567890123456789.123456789"
        self.assertEqual(c.decimal_string(s),s)
    def test_fetch_stops_after_provider_refusal(self):
        with patch.object(c,"public_get",side_effect=requests.HTTPError(response=Mock(status_code=429))) as get:
            with self.assertRaises(requests.HTTPError):
                c.binance_fetch(Mock(),SYMS,START,START+STEP)
            get.assert_called_once()
    def test_synthetic_end_to_end_replay(self):
        store=MemoryStore()
        result=c.synthetic_acceptance(store)
        self.assertEqual(result["rows"],27*291)
        before=store.writes
        self.assertEqual(c.synthetic_acceptance(store)["status"],"PASS")
        self.assertEqual(store.writes,before)

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.drive=Mock(spec=d.Drive)
        self.s=p.PartitionStore(self.drive,ROOT,PARENT)
        self.drive.list.return_value=[]
        self.drive.private.return_value={"parents":[ROOT],"mimeType":d.MIME_FOLDER,
                                         "appProperties":{"mic_schema":p.SCHEMA,"kind":"dataset"}}
    def test_deterministic_compression(self):
        self.assertEqual(p.pack(b"abc"),p.pack(b"abc"))
        self.assertEqual(p.unpack(p.pack(b"abc")),b"abc")
    def test_gzip_bomb_limit(self):
        import gzip
        with self.assertRaisesRegex(d.StorageError,"RAW_SIZE_CAP"):
            p.unpack(gzip.compress(b"x"*(p.MAX_RAW+1)))
    def test_bad_gzip(self):
        with self.assertRaises(d.StorageError):
            p.unpack(b"not gzip")
    def test_quota_fail_closed(self):
        self.drive.json.return_value={"storageQuota":{"limit":"15000000000","usage":"14000000000"}}
        with self.assertRaisesRegex(d.StorageError,"ACCOUNT_FREE_RESERVE"):
            self.s.check_budget(1)
    def test_project_cap(self):
        self.drive.json.return_value={"storageQuota":{"limit":"15000000000","usage":"0"}}
        with patch.object(self.s,"project_bytes",return_value=p.PROJECT_CAP):
            with self.assertRaisesRegex(d.StorageError,"PROJECT_BYTE_CAP"):
                self.s.check_budget(1)
    def test_missing_quota_fails_closed(self):
        self.drive.json.return_value={"storageQuota":{"usage":"0"}}
        with self.assertRaises(d.StorageError):
            self.s.check_budget(1)
    def test_duplicate_name(self):
        self.drive.list.return_value=[{"id":"one"},{"id":"two"}]
        with self.assertRaisesRegex(d.StorageError,"DUPLICATE_OBJECT"):
            self.s.lookup(ROOT,"sample.csv.gz")
    def test_wrong_parent_or_sharing_blocks(self):
        meta={"parents":[ROOT],"name":"x.csv.gz","mimeType":p.GZIP,
              "ownedByMe":True,"shared":True,"trashed":False}
        with self.assertRaisesRegex(d.StorageError,"OBJECT_METADATA_MISMATCH"):
            self.s.verify_meta(meta,ROOT,"x.csv.gz",p.GZIP)
    def test_sealed_partition_cannot_update(self):
        old={"id":"fileABC12345","appProperties":{"state":"sealed"}}
        with patch.object(self.s,"lookup",return_value=old),patch.object(self.s,"read",return_value=(old,b"old")):
            with self.assertRaisesRegex(d.StorageError,"IMMUTABLE_OBJECT"):
                self.s.write(FOLDER,"day.csv.gz",p.GZIP,b"new",{"state":"open"},old)
        self.drive.request.assert_not_called()
    def test_multipart_update_exact_upload_endpoint(self):
        file_id="fileABC12345"
        data=p.pack(b"new data")
        old={"id":file_id,"appProperties":{"state":"open"}}
        props={"mic_schema":p.SCHEMA,"sha256":d.digest(data),"state":"sealed"}
        new={"id":file_id,"appProperties":props}
        response=Mock(status_code=200)
        response.json.return_value={"id":file_id}
        self.drive.request.return_value=response
        with patch.object(self.s,"lookup",side_effect=[old,new]), \
             patch.object(self.s,"read",side_effect=[(old,b"old"),(new,data)]), \
             patch.object(self.s,"check_budget"):
            self.assertEqual(self.s.write(FOLDER,"day.csv.gz",p.GZIP,data,{"state":"sealed"},old),"updated")
        self.drive.request.assert_called_once()
        args,kwargs=self.drive.request.call_args
        self.assertEqual(args,("PATCH","https://www.googleapis.com/upload/drive/v3/files/"+file_id))
        self.assertEqual(kwargs["params"],{"uploadType":"multipart","fields":d.FIELDS})
        self.assertTrue(kwargs["headers"]["Content-Type"].startswith("multipart/related; boundary="))
        self.assertIn(data,kwargs["data"])
        self.assertIn(d.digest(data).encode(),kwargs["data"])

    def test_multipart_update_http_failure_stops_without_retry(self):
        old={"id":"fileABC12345","appProperties":{"state":"open"}}
        self.drive.request.return_value=Mock(status_code=404)
        with patch.object(self.s,"lookup",return_value=old), \
             patch.object(self.s,"read",return_value=(old,b"old")) as read, \
             patch.object(self.s,"check_budget"):
            with self.assertRaisesRegex(d.StorageError,"^PARTITION_UPDATE_HTTP_404$"):
                self.s.write(FOLDER,"day.csv.gz",p.GZIP,p.pack(b"new"),{"state":"open"},old)
        self.drive.request.assert_called_once()
        read.assert_called_once()
        self.drive.create.assert_not_called()

    def test_incomplete_drive_listing_rejected(self):
        real=d.Drive(Mock(),"test-token")
        with patch.object(real,"json",return_value={"files":[],"incompleteSearch":True}):
            with self.assertRaisesRegex(d.StorageError,"INVALID_LIST_RESPONSE"):
                real.list("trashed = false")
    def test_unsafe_names(self):
        for n in ("../bad","x' or true",".."):
            with self.assertRaises(d.StorageError):
                p.safe_name(n)

if __name__=="__main__":
    unittest.main()
