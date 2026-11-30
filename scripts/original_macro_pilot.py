"""P8: owner-authorized seven-day, original public numeric macro pilot.

No cron, no FRED or other market providers, no public numerical output.
"""
import argparse
import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import requests

from scripts import original_macro_integration as m, original_macro_storage as s
from scripts.drive_storage import Drive, StorageError, require, oauth, digest, MIME_FOLDER
from scripts.partition_store import PartitionStore, SCHEMA, JSON, GZIP, json_bytes, pack, unpack
from scripts.original_macro_replay import ReadOnlyDrive

APPROVAL="APPROVE_PRIVATE_MACRO_PILOT_V1"
SOURCE="ORIGINAL_PUBLIC_NUMERIC"
PREFIX="p8_original_macro_pilot_v1_"
POLICY="ONE_IMMUTABLE_CAPTURE_PER_UTC_DAY"
DURATION=7
RIGHTS={
    "BLS": {"source":m.SOURCES["BLS"],"basis":"PUBLIC_DOMAIN_NUMERIC",
            "references":["https://www.bls.gov/opub/copyright-information.htm",
                          "https://www.bls.gov/developers/termsOfService.htm"],
            "notice":"BLS.gov cannot vouch for the data or analyses derived from these data after the data have been retrieved from BLS.gov."},
    "BEA": {"source":m.SOURCES["BEA"],"basis":"PUBLIC_DOMAIN_NUMERIC",
            "references":["https://www.bea.gov/help/faq/147",
                          "https://apps.bea.gov/api/_pdf/bea_api_tos.pdf"],
            "notice":"This product uses the Bureau of Economic Analysis (BEA) Data API but is not endorsed or certified by BEA."},
    "TREASURY": {"source":m.SOURCES["TREASURY"],"basis":"CC0_PUBLISHED_YIELD_CURVES",
                 "references":["https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates",
                               "https://catalog.data.gov/dataset/daily-treasury-real-yield-curve-rates"],
                 "notice":"Source: U.S. Department of the Treasury. Spreads are independently calculated, not official Treasury series."},
    "FED": {"source":m.SOURCES["FED"],"basis":"BOARD_PUBLIC_DOMAIN_NUMERIC",
            "references":["https://www.federalreserve.gov/disclaimer.htm",
                          "https://www.federalreserve.gov/releases/h41/current/"],
            "notice":"Source: Board of Governors of the Federal Reserve System, H.4.1."}
}

def gate(start, now, approval):
    require(approval==APPROVAL,"P8_OWNER_APPROVAL_REQUIRED")
    require(now.tzinfo is not None and now.utcoffset()==timedelta(0),"P8_CLOCK")
    end=start+timedelta(days=DURATION)
    require(start<=now.date()<end,"P8_OUTSIDE_CAMPAIGN")
    return end

def registry_value(start):
    return {"schema":s.FORMAT,"source":SOURCE,"row_schema":m.SCHEMA,
            "calendar":"UTC","policy":POLICY,"start_inclusive":start.isoformat(),
            "end_exclusive":(start+timedelta(days=DURATION)).isoformat(),
            "registry":s.registry_value()["registry"],"rights_review_date":"2026-11-30",
            "rights":RIGHTS,"historical_pit":False}

def existing_folder(store,start):
    name=PREFIX+start.isoformat()
    found=store.lookup(store.root,name)
    if found is None:
        return None
    meta=store.drive.private(found["id"])
    store.verify_meta(meta,store.root,name,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
    require(meta["id"]==found["id"],"P8_FOLDER_IDENTITY")
    return meta["id"]

def ensure_registry(store,folder,start,create=False):
    raw=json_bytes(registry_value(start))
    old=store.lookup(folder,s.REGISTRY)
    if old is None:
        require(create and not store.children(folder),"P8_MISSING_REGISTRY")
        store.write(folder,s.REGISTRY,JSON,raw,{"kind":"registry"})
    else:
        meta,data=store.read(folder,s.REGISTRY,JSON,old)
        require(data==raw and meta["appProperties"]==
                {"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
                "P8_REGISTRY_MISMATCH")

def validate(value,day):
    count=s.validate(value,day,source=SOURCE)
    rows=value["rows"]
    lookup={s.row_key(r):Decimal(r["value"]) for r in rows}
    for code,(a,b) in m.treasury.SPREADS.items():
        pa={d for p,c,d in lookup if p=="TREASURY" and c==a}
        pb={d for p,c,d in lookup if p=="TREASURY" and c==b}
        pd={d for p,c,d in lookup if p=="TREASURY" and c==code}
        require(pd==pa & pb,"P8_SPREAD_COVERAGE")
        for d in pd:
            require(lookup["TREASURY",code,d]==lookup["TREASURY",a,d]-lookup["TREASURY",b,d],
                    "P8_SPREAD_VALUE")
    return count

def props(day,count):
    return {"kind":"p8_original_macro","day":day.isoformat(),"rows":str(count),"state":"sealed"}

def read(store,folder,day):
    name=day.isoformat()+".json.gz"
    meta=store.lookup(folder,name)
    if meta is None:
        return None
    verified,data=store.read(folder,name,GZIP,meta)
    raw=unpack(data); value=json.loads(raw)
    count=validate(value,day)
    require(raw==json_bytes(value) and verified["appProperties"]==
            {"mic_schema":SCHEMA,"sha256":digest(data),**props(day,count)},
            "P8_PARTITION_CONTRACT")
    return value

def inventory(store,folder,start):
    days=s.inventory(store,folder)
    require(len(days)<=DURATION and all(start<=d<start+timedelta(days=DURATION) for d in days),
            "P8_INVENTORY_RANGE")
    return days

def collect(store,start,approval,fetch,clock=lambda:datetime.now(timezone.utc)):
    now=clock()
    end=gate(start,now,approval)
    day=now.date()
    folder=existing_folder(store,start)
    if folder is not None:
        ensure_registry(store,folder,start)
        days=inventory(store,folder,start)
        # Read and verify every already-sealed capture, not just today's.
        existing={d:read(store,folder,d) for d in days}
        require(all(v is not None for v in existing.values()),"P8_MISSING_PARTITION")
        require(not days or day>=days[-1],"P8_CLOCK_REGRESSION")
        if day in existing:
            return {"status":"PASS","outcome":"unchanged","observations":len(existing[day]["rows"]),
                    "captured_days":len(days),"missing_days_through_today":(day-start).days+1-len(days),
                    "market_data_written":False}
    else:
        days=[]
    quality,rows=fetch()
    require(quality.get("status")=="PASS" and quality.get("native_series")==23 and
            quality.get("normalized_series")==26 and quality.get("observations")==len(rows),
            "P8_SOURCE_NOT_READY")
    value={"schema":s.FORMAT,"source":SOURCE,"capture_day":day.isoformat(),
           "rows":sorted(rows,key=s.row_key)}
    count=validate(value,day)
    final=clock()
    gate(start,final,approval)
    require(final.date()==day and final>=now,"P8_CAPTURE_CROSSED_DAY")
    require(all(now<=s.instant(r["observed_at_utc"])<=final for r in rows),"P8_CAPTURE_TIME")
    data=pack(json_bytes(value))
    store.check_budget(len(data)+len(json_bytes(registry_value(start))))
    # No Drive object is created before the complete validated batch and gates.
    if folder is None:
        folder=store.folder(store.root,PREFIX+start.isoformat())
        ensure_registry(store,folder,start,create=True)
    require(inventory(store,folder,start)==days,"P8_CONCURRENT_CHANGE")
    # Recheck authorization window immediately before writing.
    current=clock()
    gate(start,current,approval)
    require(current.date()==day,"P8_CAPTURE_CROSSED_DAY")
    outcome=store.write(folder,day.isoformat()+".json.gz",GZIP,data,props(day,count))
    require(outcome=="created","P8_CREATE_OUTCOME")
    return {"status":"PASS","outcome":outcome,"observations":count,
            "captured_days":len(days)+1,"missing_days_through_today":(day-start).days-len(days),
            "market_data_written":True,"capture_day":day.isoformat(),"end_exclusive":end.isoformat()}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["preflight","collect"])
    parser.add_argument("--start",default="")
    args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED",
            "scope":"ORIGINAL_MACRO_ONLY","market_data_written":False}
    try:
        approval=os.environ.get("MIC_PILOT_APPROVAL","")
        if args.mode=="collect":
            start=s.day_of(args.start)
            gate(start,datetime.now(timezone.utc),approval)
        with requests.Session() as storage:
            klass=ReadOnlyDrive if args.mode=="preflight" else Drive
            store=PartitionStore(klass(storage,oauth(storage)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            store.check_budget(0)
            if args.mode=="preflight":
                report.update(status="PASS",rights_scope=sorted(RIGHTS),
                              owner_approval="REQUIRED_FOR_COLLECTION",writes=0)
            else:
                with requests.Session() as market:
                    report.update(collect(store,start,approval,
                                          lambda:m.run(market,os.environ.get("BEA_API_KEY"))))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
        if args.mode=="collect":
            report["write_outcome"]="UNKNOWN_IF_STARTED"
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
