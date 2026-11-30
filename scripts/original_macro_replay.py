"""P7C: fresh-process, read-only replay of P7B's accepted synthetic vintages."""
import json
import os
import re
from datetime import timedelta
from decimal import Decimal

import requests

from scripts import original_macro_storage as s
from scripts.drive_storage import Drive, StorageError, require, oauth, MIME_FOLDER, digest
from scripts.partition_store import PartitionStore, SCHEMA, JSON, GZIP, json_bytes
from scripts.integration_audit import fingerprint

BASELINE_FIRST = "e545aa8487188562a72a5a868ffeab221143ff102133f24a37d3ff48e56d1ca8"
DAYS = (s.FIRST, s.FIRST+timedelta(days=1))
NAMES = {s.REGISTRY, *(d.isoformat()+".json.gz" for d in DAYS)}

class ReadOnlyDrive(Drive):
    def request(self,method,url,**kwargs):
        require(method=="GET" and url.startswith("https://www.googleapis.com/drive/v3/"),
                "P7C_TRANSPORT_FORBIDDEN")
        return super().request(method,url,**kwargs)

class Reader:
    def __init__(self,store):
        self.store=store
        self.root=store.root
        self.folder_id=None
        self.initial=None
        self.verified={}

    def folder(self,parent,name):
        require(parent==self.root and name==s.FOLDER,"P7C_SCOPE")
        meta=self.store.lookup(parent,name)
        require(meta is not None,"P7C_MISSING_FOLDER")
        checked=self.store.drive.private(meta["id"])
        self.store.verify_meta(checked,parent,name,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
        require(checked["id"]==meta["id"],"P7C_FOLDER_IDENTITY")
        if self.folder_id is not None:
            require(self.folder_id==meta["id"],"P7C_FOLDER_CHANGED")
            return self.folder_id
        self.folder_id=meta["id"]
        self.initial=self.snapshot()
        return self.folder_id

    def snapshot(self):
        items=self.store.children(self.folder_id)
        names=[x["name"] for x in items]
        require(len(names)==len(set(names)) and set(names)==NAMES,"P7C_INVENTORY")
        return {x["name"]:fingerprint(x) for x in items}

    def children(self,folder):
        require(folder==self.folder_id,"P7C_SCOPE")
        items=self.store.children(folder)
        require(len(items)==len(self.initial) and
                {x["name"]:fingerprint(x) for x in items}==self.initial,"P7C_INVENTORY_CHANGED")
        return items

    def lookup(self,folder,name):
        require(folder==self.folder_id and name in NAMES,"P7C_SCOPE")
        item=self.store.lookup(folder,name)
        require(item is not None and fingerprint(item)==self.initial[name],"P7C_OBJECT_CHANGED")
        return item

    def read(self,folder,name,mime,meta=None):
        current=self.lookup(folder,name)
        require(meta is None or fingerprint(meta)==fingerprint(current),"P7C_OBJECT_CHANGED")
        verified,data=self.store.read(folder,name,mime,current)
        require(fingerprint(verified)==self.initial[name],"P7C_OBJECT_CHANGED")
        self.verified[name]=fingerprint(verified)
        return verified,data

    def write(self,*args,**kwargs):
        raise StorageError("P7C_WRITE_FORBIDDEN")

    def finish(self):
        require(set(self.verified)==NAMES,"P7C_READ_COVERAGE")
        self.folder(self.root,s.FOLDER)
        require(self.snapshot()==self.initial,"P7C_INVENTORY_CHANGED")
        self.store.drive.verify_root(self.root,self.store.parent)
        objects=[self.verified[n] for n in sorted(NAMES)]
        return {"objects_verified":len(objects),
                "bytes_verified":sum(x["size"] for x in objects),
                "manifest_sha256":digest(json_bytes(objects))}

def no_fetch(*args,**kwargs):
    raise StorageError("P7C_FETCH_FORBIDDEN")

def inspect(store):
    rd=Reader(store)
    folder=s.registry(rd)
    require(s.inventory(rd,folder)==list(DAYS),"P7C_VINTAGE_DAYS")
    # Independently check the accepted fixture's values, exact first-observed
    # timestamps and scope; do not regenerate via the writer's fake callback.
    for day in DAYS:
        obj=s.read(rd,folder,day)
        require(len(obj["rows"])==26,"P7C_ROWS")
        for row in obj["rows"]:
            expected=Decimal("101.25") if day==DAYS[1] and row["series"]=="DPCERG" else Decimal("100")
            require(Decimal(row["value"])==expected,"P7C_VALUE_BASELINE")
            expected_period="2020-01-01" if row["frequency"] in ("MONTHLY","QUARTERLY") else "2020-01-08"
            require(row["period_date"]==expected_period and
                    row["observed_at_utc"]==day.isoformat()+"T00:00:00+00:00",
                    "P7C_TIME_BASELINE")
    counts=s.audit(rd,folder)
    require(counts["first_observed_sha256"]==BASELINE_FIRST and
            (counts["vintages"],counts["observations"],counts["unique_periods"],
             counts["revisions"],counts["unchanged_observations"],counts["absent_from_next_capture"])==
            (2,52,26,1,25,0),"P7C_ACCEPTED_BASELINE")
    return rd,folder,{**counts,**rd.finish()}

def replay(store):
    rd,folder,before=inspect(store)
    for day in DAYS:
        require(s.collect(rd,folder,day,no_fetch)=={"outcome":"unchanged","rows":26},
                "P7C_REPLAY_OUTCOME")
    _,_,after=inspect(store)
    require(before==after,"P7C_MANIFEST_CHANGED")
    return {"status":"PASS","scope":"P7B_EXISTING_SYNTHETIC_VINTAGES",
            **after,"baseline_manifest_sha256":before["manifest_sha256"],
            "writes":0,"provider_fetches":0,"market_data_written":False,
            "production_schedule":"NOT_ENABLED"}

def main():
    report={"mode":"p7c_restart_replay","production_schedule":"NOT_ENABLED","market_data_written":False}
    try:
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),
                                 os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report.update(replay(store))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
