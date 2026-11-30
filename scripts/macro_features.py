"""Read-only macro features from accepted P8 snapshots; no trading signal or public values."""
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, localcontext

import requests

from scripts import original_macro_pilot as p, original_macro_storage as s
from scripts.original_macro_pilot_audit import Reader, coverage
from scripts.original_macro_replay import ReadOnlyDrive
from scripts.drive_storage import StorageError, require, oauth
from scripts.partition_store import PartitionStore

UTC=timezone.utc
START=date(2026,11,30)
MONTHLY_RATES={
    "cpi_yoy_pct":("BLS","CUSR0000SA0",12),
    "core_cpi_yoy_pct":("BLS","CUSR0000SA0L1E",12),
    "pce_yoy_pct":("BEA","DPCERG",12),
    "core_pce_yoy_pct":("BEA","DPCCRG",12),
    "pce_mom_pct":("BEA","DPCERG",1),
    "core_pce_mom_pct":("BEA","DPCCRG",1),
    "real_disposable_income_mom_pct":("BEA","A067RX",1),
}

def shift_month(day,n):
    month=day.year*12+day.month-1+n
    return date(month//12,month%12+1,1)

def features(snapshots,asof):
    require(asof.tzinfo is not None and asof.utcoffset()==timedelta(0),"FEATURE_CLOCK")
    available=[]
    for snapshot in snapshots:
        day=s.day_of(snapshot["capture_day"])
        p.validate(snapshot,day)
        ready=max(s.instant(row["observed_at_utc"]) for row in snapshot["rows"])
        if ready<=asof:
            available.append((day,ready,snapshot["rows"]))
    require(bool(available),"FEATURE_NO_CAPTURE_AS_OF")
    require(len({d for d,_,_ in available})==len(available),"FEATURE_DUPLICATE_CAPTURE")
    available.sort(key=lambda x:x[0])
    day,ready,rows=available[-1]
    current={}
    for row in rows:
        current.setdefault((row["provider"],row["series"]),{})[s.day_of(row["period_date"])]=row
    output={}
    def emit(name,unit,operands,fn,reason="EXACT_PERIOD_UNAVAILABLE"):
        if any(x is None for x in operands):
            output[name]={"status":"UNAVAILABLE","reason":reason,"unit":unit}
            return
        vals=[Decimal(x["value"]) for x in operands]
        with localcontext() as ctx:
            ctx.prec=34
            v=fn(*vals)
        if v is None:
            output[name]={"status":"UNAVAILABLE","reason":"INVALID_DENOMINATOR","unit":unit}
            return
        output[name]={"status":"AVAILABLE","value":format(v,"f"),"unit":unit,
                      "inputs":[{"provider":x["provider"],"series":x["series"],
                                 "period_date":x["period_date"],"observed_at_utc":x["observed_at_utc"]}
                                for x in operands],
                      "period_date":operands[0]["period_date"],
                      "available_at_utc":max(s.instant(x["observed_at_utc"]) for x in operands).isoformat()}
    def latest(provider,code):
        series=current[provider,code]
        return series[max(series)]
    def pair(provider,code,months):
        last=latest(provider,code)
        return [last,current[provider,code].get(shift_month(s.day_of(last["period_date"]),-months))]
    def pct(a,b):
        return (a/b-1)*100 if b>0 else None
    for name,(provider,code,lag) in MONTHLY_RATES.items():
        emit(name,"PERCENT",pair(provider,code,lag),pct)
    emit("real_gdp_qoq_annualized_pct","PERCENT",pair("BEA","A191RX",3),
         lambda a,b:((a/b)**4-1)*100 if b>0 else None)
    emit("payrolls_mom_thousand_jobs","THOUSAND_JOBS",pair("BLS","CES0000000001",1),lambda a,b:a-b)
    emit("unemployment_mom_pp","PERCENTAGE_POINTS",pair("BLS","LNS14000000",1),lambda a,b:a-b)
    emit("unemployment_pct","PERCENT",[latest("BLS","LNS14000000")],lambda a:a)
    for code in ("BC_2YEAR","BC_10YEAR","TC_10YEAR",*p.m.treasury.SPREADS):
        unit=p.m.REGISTRY["TREASURY"][code][2]
        emit(code.lower(),unit,[latest("TREASURY",code)],lambda a:a)
    # Exact 7-day Fed change requires a separately captured previous Wednesday.
    for code in sorted(p.m.REGISTRY["FED"]):
        last=latest("FED",code)
        emit("fed_"+code+"_million_usd","MILLION_USD",[last],lambda a:a)
        target=(s.day_of(last["period_date"])-timedelta(days=7)).isoformat()
        prev=next((r for _,_,batch in reversed(available[:-1]) for r in batch
                   if r["provider"]=="FED" and r["series"]==code and r["period_date"]==target),None)
        emit("fed_"+code+"_wow_million_usd","MILLION_USD",[last,prev],lambda a,b:a-b)
    return {"capture_day":day.isoformat(),"capture_available_at":ready.isoformat(),
            "as_of_utc":asof.isoformat(),"historical_pit":False,
            "interpretation":"LATEST_REVISED_HISTORY_AS_CAPTURED_NOT_ORIGINAL_RELEASE_VINTAGES",
            "features":output}

def load(store,asof):
    folder=p.existing_folder(store,START)
    require(folder is not None,"FEATURE_MISSING_FOLDER")
    reader=Reader(store,START,folder)
    p.ensure_registry(reader,folder,START)
    days=p.inventory(reader,folder,START)
    coverage(START,datetime.now(UTC),days)
    snapshots=[p.read(reader,folder,d) for d in days]
    require(all(x is not None for x in snapshots),"FEATURE_MISSING_SNAPSHOT")
    report=features(snapshots,asof)
    return report,reader.finish()

def main():
    summary={"mode":"macro_features_read_only","market_data_written":False,"provider_fetches":0}
    try:
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report,manifest=load(store,datetime.now(UTC))
        fs=report["features"]
        summary.update(status="PASS",capture_day=report["capture_day"],
                       capture_available_at=report["capture_available_at"],historical_pit=False,
                       feature_count=len(fs),available=sum(x["status"]=="AVAILABLE" for x in fs.values()),
                       unavailable=[k for k,v in fs.items() if v["status"]!="AVAILABLE"],
                       **manifest)
    except Exception as exc:
        summary.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            summary["reason"]=str(exc)
    print(json.dumps(summary,indent=2,allow_nan=False))
    return 0 if summary["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
