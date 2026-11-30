"""P8 independent read-only coverage and integrity audit of real pilot captures."""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import requests

from scripts import original_macro_pilot as p, original_macro_storage as s
from scripts.drive_storage import StorageError, require, oauth, digest
from scripts.partition_store import PartitionStore, json_bytes
from scripts.original_macro_replay import ReadOnlyDrive
from scripts.integration_audit import fingerprint

def coverage(start, now, days):
    require(now.tzinfo is not None and now.utcoffset()==timedelta(0),"P8_AUDIT_CLOCK")
    end=start+timedelta(days=p.DURATION)
    campaign=[start+timedelta(days=i) for i in range(p.DURATION)]
    require(len(days)==len(set(days)) and set(days)<=set(campaign)
            and all(d<=now.date() for d in days),"P8_AUDIT_DATE_RANGE")
    missing=[d for d in campaign if d<now.date() and d not in days]
    pending=[d for d in campaign if d>=now.date() and d not in days]
    phase="NOT_STARTED" if now.date()<start else ("EXPIRED" if now.date()>=end else "ACTIVE")
    acceptance=("PASS" if phase=="EXPIRED" and len(days)==p.DURATION else
                "INCOMPLETE" if phase=="EXPIRED" else "PENDING")
    return {"start_inclusive":start.isoformat(),"end_exclusive":end.isoformat(),
            "campaign_phase":phase,"expected_days":p.DURATION,"captured_days":len(days),
            "captured_dates":[d.isoformat() for d in sorted(days)],
            "missing_completed_dates":[d.isoformat() for d in missing],
            "pending_dates":[d.isoformat() for d in pending],
            "pilot_acceptance":acceptance}

class Reader:
    """Freeze exact folder inventory and validate each independently retrieved object."""
    def __init__(self,store,start,folder):
        self.store=store
        self.start=start
        self.folder_id=folder
        self.initial=self.snapshot()
        self.verified={}

    def snapshot(self):
        items=self.store.children(self.folder_id)
        names=[x["name"] for x in items]
        require(len(names)==len(set(names)) and len(names)<=p.DURATION+1,
                "P8_AUDIT_INVENTORY")
        return {x["name"]:fingerprint(x) for x in items}

    def children(self,folder):
        require(folder==self.folder_id,"P8_AUDIT_SCOPE")
        items=self.store.children(folder)
        require(len(items)==len(self.initial) and
                {x["name"]:fingerprint(x) for x in items}==self.initial,
                "P8_AUDIT_INVENTORY_CHANGED")
        return items

    def lookup(self,folder,name):
        require(folder==self.folder_id,"P8_AUDIT_SCOPE")
        meta=self.store.lookup(folder,name)
        require(name in self.initial and meta is not None and
                fingerprint(meta)==self.initial[name],"P8_AUDIT_OBJECT_CHANGED")
        return meta

    def read(self,folder,name,mime,meta=None):
        current=self.lookup(folder,name)
        require(meta is None or fingerprint(meta)==fingerprint(current),
                "P8_AUDIT_OBJECT_CHANGED")
        verified,data=self.store.read(folder,name,mime,current)
        require(fingerprint(verified)==self.initial[name],"P8_AUDIT_OBJECT_CHANGED")
        self.verified[name]=fingerprint(verified)
        return verified,data

    def write(self,*args,**kwargs):
        raise StorageError("P8_AUDIT_WRITE_FORBIDDEN")

    def finish(self):
        require(set(self.verified)==set(self.initial),"P8_AUDIT_READ_COVERAGE")
        require(p.existing_folder(self.store,self.start)==self.folder_id and
                self.snapshot()==self.initial,"P8_AUDIT_INVENTORY_CHANGED")
        self.store.drive.verify_root(self.store.root,self.store.parent)
        objects=[self.verified[n] for n in sorted(self.verified)]
        return {"objects_verified":len(objects),"bytes_verified":sum(x["size"] for x in objects),
                "manifest_sha256":digest(json_bytes(objects))}

def audit(store,start,now,require_today=False,expected_manifest=None):
    folder=p.existing_folder(store,start)
    if folder is None:
        require(not require_today and expected_manifest is None,"P8_AUDIT_MISSING_FOLDER")
        store.drive.verify_root(store.root,store.parent)
        return {"status":"NO_DATA",**coverage(start,now,[]),"objects_verified":0,
                "observations":0,"writes":0,"provider_fetches":0}
    rd=Reader(store,start,folder)
    p.ensure_registry(rd,folder,start)
    days=p.inventory(rd,folder,start)
    result=coverage(start,now,days)
    require(not require_today or now.date() in days,"P8_AUDIT_TODAY_MISSING")
    require(bool(days),"P8_AUDIT_NO_CAPTURES")
    first={};latest={};count=0;revisions=0;unchanged=0;absent=0;previous=set()
    by_provider={name:0 for name in sorted(p.RIGHTS)}
    for day in days:
        snapshot=p.read(rd,folder,day)
        require(snapshot is not None,"P8_AUDIT_CAPTURE_MISSING")
        current=set()
        for row in snapshot["rows"]:
            key=s.row_key(row); stamp=s.instant(row["observed_at_utc"])
            require(stamp<=now,"P8_AUDIT_FUTURE_OBSERVATION")
            value=Decimal(row["value"])
            current.add(key);count+=1;by_provider[row["provider"]]+=1
            if key not in first:
                first[key]=stamp.isoformat()
            elif latest[key]==value:
                unchanged+=1
            else:
                revisions+=1
            latest[key]=value
        absent+=len(previous-current)
        previous=current
    require(count==len(first)+revisions+unchanged,"P8_AUDIT_ACCOUNTING")
    manifest=rd.finish()
    if expected_manifest is not None:
        require(manifest["manifest_sha256"]==expected_manifest,"P8_AUDIT_BASELINE_MISMATCH")
    return {"status":"PASS",**result,**manifest,"observations":count,
            "observations_by_provider":by_provider,"unique_periods":len(first),
            "numeric_revisions":revisions,"unchanged_observations":unchanged,
            "absent_from_next_capture":absent,
            "first_observed_sha256":digest(json_bytes([[*k,first[k]] for k in sorted(first)])),
            "writes":0,"provider_fetches":0,"historical_pit":False}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--start",required=True)
    parser.add_argument("--require-today",action="store_true")
    parser.add_argument("--expected-manifest",default=None)
    args=parser.parse_args()
    report={"mode":"p8_independent_audit","production_schedule":"NOT_ENABLED",
            "market_data_written":False}
    try:
        start=s.day_of(args.start)
        if args.expected_manifest is not None:
            require(re.fullmatch(r"[a-f0-9]{64}",args.expected_manifest) is not None,
                    "P8_AUDIT_EXPECTED_MANIFEST")
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),
                                 os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report.update(audit(store,start,datetime.now(timezone.utc),
                                args.require_today,args.expected_manifest))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" and report["pilot_acceptance"]!="INCOMPLETE" else 1

if __name__=="__main__":
    raise SystemExit(main())
