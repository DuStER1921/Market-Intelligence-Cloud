"""P7B: isolated synthetic original-macro immutable vintage storage.

Real data collection is deliberately not exposed by this module.
"""
import argparse
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import requests

from scripts import original_macro_integration as m
from scripts.drive_storage import Drive, StorageError, oauth, require, digest
from scripts.partition_store import PartitionStore, GZIP, JSON, SCHEMA, pack, unpack, json_bytes

FOLDER = "p7b_original_macro_synthetic_v1"
REGISTRY = "registry.json"
FORMAT = "mic-original-macro-vintage-v1"
FIRST = date(2020, 1, 9)
FIELDS = {"schema","provider","series","concept","frequency","unit","period_date",
          "value","observed_at_utc","release_date","vintage","derived"}
MAX_ROWS = 10000
MAX_VINTAGES = 32
UTC = timezone.utc

def registry_value():
    return {"schema": FORMAT, "source": "SYNTHETIC_ONLY",
            "row_schema": m.SCHEMA, "calendar": "UTC",
            "policy": "ONE_IMMUTABLE_CAPTURE_PER_UTC_DAY",
            "registry": {p: {k:list(v) for k,v in specs.items()}
                         for p,specs in m.REGISTRY.items()}}

def registry(store):
    folder = store.folder(store.root, FOLDER)
    raw = json_bytes(registry_value())
    existing = store.lookup(folder, REGISTRY)
    if existing:
        meta, data = store.read(folder, REGISTRY, JSON, existing)
        require(data == raw and meta["appProperties"] ==
                {"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
                "P7B_REGISTRY_MISMATCH")
    else:
        require(not store.children(folder), "P7B_MISSING_REGISTRY")
        store.write(folder, REGISTRY, JSON, raw, {"kind":"registry"})
    return folder

def day_of(value):
    require(isinstance(value,str), "P7B_DATE")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise StorageError("P7B_DATE") from None
    require(day.isoformat()==value, "P7B_DATE")
    return day

def instant(value):
    require(isinstance(value,str), "P7B_TIME")
    try:
        t = datetime.fromisoformat(value)
    except ValueError:
        raise StorageError("P7B_TIME") from None
    require(t.tzinfo is not None and t.utcoffset()==timedelta(0) and t.isoformat()==value,
            "P7B_TIME")
    return t

def row_key(row):
    return row["provider"], row["series"], row["period_date"]

def validate(value, day, *, source="SYNTHETIC_ONLY"):
    require(isinstance(value,dict) and set(value)=={"schema","source","capture_day","rows"}
            and value["schema"]==FORMAT and value["source"]==source
            and value["capture_day"]==day.isoformat(), "P7B_IDENTITY")
    rows = value["rows"]
    require(isinstance(rows,list) and 0<len(rows)<=MAX_ROWS, "P7B_ROW_COUNT")
    seen=set(); covered=set(); timestamps={}; fed_periods=set(); fed_releases=set()
    for row in rows:
        require(isinstance(row,dict) and set(row)==FIELDS, "P7B_ROW_FIELDS")
        provider, code = row["provider"], row["series"]
        require(isinstance(provider,str) and isinstance(code,str) and
                provider in m.REGISTRY and code in m.REGISTRY[provider], "P7B_SERIES")
        concept,freq,unit=m.REGISTRY[provider][code]
        require((row["schema"],row["concept"],row["frequency"],row["unit"])==
                (m.SCHEMA,concept,freq,unit), "P7B_METADATA")
        require(type(row["derived"]) is bool and row["derived"]==
                (provider=="TREASURY" and code in m.treasury.SPREADS), "P7B_DERIVED")
        period=day_of(row["period_date"]); observed=instant(row["observed_at_utc"])
        require(observed.date()==day and period<=day, "P7B_CAPTURE_DAY")
        require(provider not in timestamps or timestamps[provider]==observed, "P7B_SOURCE_TIMESTAMP")
        timestamps[provider]=observed
        require((freq!="MONTHLY" or period.day==1) and
                (freq!="QUARTERLY" or (period.day==1 and period.month in (1,4,7,10))) and
                (freq!="WEEKLY_WEDNESDAY" or period.weekday()==2) and
                (freq!="DAILY_OBSERVED" or period.weekday()<5), "P7B_PERIOD")
        require(row["vintage"]==(m.CURRENT if provider=="FED" else m.LATEST),"P7B_VINTAGE")
        if provider=="FED":
            release=day_of(row["release_date"])
            require(release<=day and 1<=(release-period).days<=3, "P7B_RELEASE")
            fed_periods.add(period); fed_releases.add(release)
        else:
            require(row["release_date"] is None,"P7B_RELEASE")
        v=row["value"]
        require(isinstance(v,str) and len(v)<=80 and
                re.fullmatch(r"[+-]?\d+(?:\.\d+)?",v) is not None,"P7B_VALUE")
        require(Decimal(v).is_finite(),"P7B_VALUE")
        if provider in ("BLS","FED","BEA"):
            require(Decimal(v)>=0 and (provider!="BEA" or Decimal(v)>0),"P7B_VALUE_DOMAIN")
        key=row_key(row)
        require(key not in seen,"P7B_DUPLICATE")
        seen.add(key); covered.add((provider,code))
    require(covered=={(p,c) for p, specs in m.REGISTRY.items() for c in specs},"P7B_COVERAGE")
    require(len(fed_periods)==len(fed_releases)==1,"P7B_FED_ALIGNMENT")
    require(rows==sorted(rows,key=row_key),"P7B_ORDER")
    return len(rows)

def props(day,count):
    return {"kind":"p7b_synthetic_original_macro","day":day.isoformat(),
            "rows":str(count),"state":"sealed"}

def read(store,folder,day):
    name=day.isoformat()+".json.gz"
    existing=store.lookup(folder,name)
    if existing is None:
        return None
    meta,data=store.read(folder,name,GZIP,existing)
    raw=unpack(data); value=json.loads(raw)
    count=validate(value,day)
    require(raw==json_bytes(value) and meta["appProperties"]==
            {"mic_schema":SCHEMA,"sha256":digest(data),**props(day,count)},
            "P7B_PARTITION_CONTRACT")
    return value

def inventory(store,folder):
    children=store.children(folder)
    names=[x["name"] for x in children]
    require(len(names)==len(set(names)) and REGISTRY in names,"P7B_INVENTORY")
    days=[]
    for name in names:
        if name==REGISTRY:
            continue
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json\.gz",name) is not None,
                "P7B_UNKNOWN_OBJECT")
        days.append(day_of(name[:-8]))
    require(len(days)<=MAX_VINTAGES,"P7B_VINTAGE_CAP")
    return sorted(days)

def collect(store,folder,day,fetch):
    days=inventory(store,folder)
    require(not days or day>=days[-1] or day in days,"P7B_CLOCK_REGRESSION")
    existing=read(store,folder,day)
    if existing is not None:
        return {"outcome":"unchanged","rows":len(existing["rows"])}
    require(len(days)<MAX_VINTAGES,"P7B_VINTAGE_CAP")
    rows=fetch(day)
    require(isinstance(rows,list),"P7B_ROW_COUNT")
    value={"schema":FORMAT,"source":"SYNTHETIC_ONLY","capture_day":day.isoformat(),
           "rows":rows}
    count=validate(value,day)
    outcome=store.write(folder,day.isoformat()+".json.gz",GZIP,
                        pack(json_bytes(value)),props(day,count))
    require(outcome=="created","P7B_CREATE_OUTCOME")
    return {"outcome":outcome,"rows":count}

def audit(store,folder):
    days=inventory(store,folder)
    require(bool(days),"P7B_NO_VINTAGES")
    latest={}; first={}; changes=0; new=0; repeats=0; missing=0; count=0
    previous=set()
    for day in days:
        snapshot=read(store,folder,day)
        require(snapshot is not None,"P7B_VINTAGE_MISSING")
        current=set()
        for row in snapshot["rows"]:
            key=row_key(row); current.add(key); count+=1
            val=Decimal(row["value"])
            if key not in latest:
                first[key]=row["observed_at_utc"]; new+=1
            elif latest[key]!=val:
                changes+=1
            else:
                repeats+=1
            latest[key]=val
        missing+=len(previous-current)
        previous=current
    return {"vintages":len(days),"observations":count,"unique_periods":len(first),
            "new_periods":new,"revisions":changes,"unchanged_observations":repeats,
            "absent_from_next_capture":missing,
            "first_observed_keys":len(first),
            "first_observed_sha256":digest(json_bytes([[*k,first[k]] for k in sorted(first)])),
            "vintage_days":[d.isoformat() for d in days]}

def fake(day):
    rows=[]
    for provider,specs in m.REGISTRY.items():
        for code,(concept,freq,unit) in specs.items():
            period=date(2020,1,1) if freq in ("MONTHLY","QUARTERLY") else date(2020,1,8)
            value="101.25" if code=="DPCERG" and day>FIRST else "100.0"
            rows.append({"schema":m.SCHEMA,"provider":provider,"series":code,
                         "concept":concept,"frequency":freq,"unit":unit,
                         "period_date":period.isoformat(),"value":value,
                         "observed_at_utc":datetime.combine(day,datetime.min.time(),UTC).isoformat(),
                         "release_date":"2020-01-09" if provider=="FED" else None,
                         "vintage":m.CURRENT if provider=="FED" else m.LATEST,
                         "derived":provider=="TREASURY" and code in m.treasury.SPREADS})
    return sorted(rows,key=row_key)

def synthetic(store):
    folder=registry(store)
    for day in (FIRST,FIRST+timedelta(days=1)):
        collect(store,folder,day,fake)
    before=audit(store,folder)
    def forbidden(_):
        raise StorageError("P7B_REPLAY_FETCH_FORBIDDEN")
    for day in (FIRST,FIRST+timedelta(days=1)):
        require(collect(store,folder,day,forbidden)["outcome"]=="unchanged","P7B_REPLAY")
    after=audit(store,folder)
    require(before==after and after["vintages"]==2 and after["observations"]==52 and
            after["unique_periods"]==26 and after["revisions"]==1 and
            after["unchanged_observations"]==25,"P7B_SYNTHETIC_CONTRACT")
    return {"status":"PASS",**after,"replay_fetches":0,"replay_writes":0,
            "integrity":"PASS","privacy":"PASS","market_data_written":False,
            "real_collection":"HARD_BLOCKED_NOT_IMPLEMENTED"}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["synthetic"])
    args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED","market_data_written":False}
    try:
        with requests.Session() as session:
            store=PartitionStore(Drive(session,oauth(session)),
                                 os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            store.check_budget(0)
            report.update(synthetic(store))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
        report["synthetic_write_outcome"]="UNKNOWN_IF_STARTED"
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
