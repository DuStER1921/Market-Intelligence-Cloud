"""P6B: restart replay against independently audited durable synthetic data."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
import pandas as pd
import requests
from scripts import integration_audit as a
from scripts.drive_storage import Drive, StorageError, oauth, require
from scripts.partition_store import PartitionStore

# Accepted P6A evidence, not recomputed as a moving reference.
BASELINE="594b7fa9ac727df4f4a7ec73777822a18c9c93e16c7ac5e24209f2381c18da66"

class ReadOnlyDrive(Drive):
    def request(self,method,url,**kwargs):
        require(method=="GET","P6B_DRIVE_MUTATION_FORBIDDEN")
        return super().request(method,url,**kwargs)

def no_fetch(*args,**kwargs):
    raise StorageError("P6B_REPLAY_FETCH_FORBIDDEN")

def check_result(result):
    require(result["status"]=="PASS","P6B_REPLAY_STATUS")
    if "outcome" in result:
        require(result["outcome"]=="unchanged","P6B_REPLAY_WRITE")
    else:
        require(all(result[k]==0 for k in ("created","updated","new_rows")),"P6B_REPLAY_WRITE")
    require(result.get("new_versions",0)==0,"P6B_REPLAY_NEW_VERSIONS")
    return {"status":"PASS","writes":0,"provider_fetches":0}

def replay(store,expected=BASELINE):
    before=a.audit(store)
    require(before["manifest_sha256"]==expected,"P6B_BASELINE_MISMATCH")
    # Fresh reader, reconstruct solely from durable partitions. All writes and
    # provider fetches forbidden, even if collector logic unexpectedly requests them.
    rd=a.ReadOnlyAudit(store);results={}
    def folder(name):
        return rd.folder(rd.root,name)
    b,s,d,m=a.b,a.s,a.d,a.m
    start=a.START*1000
    results["binance"]=check_result(b.collect_until(rd,folder(b.SYNTH_FOLDER),b.SYMBOLS,
                                     start,start+b.DAY+3*b.STEP,no_fetch))
    final=pd.Timestamp("2026-11-28T12:00:00Z");cal=s.calendar(final)
    for kind in ("intraday","daily"):
        results["stock_"+kind]=check_result(s.collect(rd,folder("p3_stock_synthetic_"+kind+"_v1"),
                              kind,cal,final,"SYNTHETIC",no_fetch,"2026-11-25"))
    results["dex_bars"]=check_result(d.collect_bars(rd,folder("p4_synthetic_bars_v1"),
                                   a.START,a.START+d.DAY+3*d.STEP,no_fetch))
    chain=folder("p4_synthetic_chain_v1")
    for day in (a.START,a.START+d.DAY):
        results["chain"]=check_result(d.collect_chain(rd,chain,day+60,no_fetch))
    results["dex_snapshots"]=check_result(d.collect_snapshots(rd,folder("p4_synthetic_snapshots_v1"),
                                             a.START+2*d.SLOT+60,no_fetch))
    macro=m.registry(rd,"macro",True)
    for day in (a.DAY,a.DAY+timedelta(days=1)):
        results["macro"]=check_result(m.collect_macro(rd,macro,day,no_fetch))
    news=m.registry(rd,"news",True)
    now=datetime(2020,1,2,0,1,tzinfo=timezone.utc)+timedelta(seconds=3*m.SLOT)
    results["news"]=check_result(m.collect_news(rd,news,now,no_fetch))
    require(len(results)==8,"P6B_REPLAY_COVERAGE")
    after=a.audit(store)
    require(after==before,"P6B_MANIFEST_CHANGED")
    return {"status":"PASS","scope":"EXISTING_SYNTHETIC_DATA_RESTART_REPLAY",
            "datasets_replayed":len(results),"objects_verified":after["objects_verified"],
            "baseline_manifest_sha256":expected,"final_manifest_sha256":after["manifest_sha256"],
            "replays":results,"writes":0,"provider_fetches":0,"market_data_written":False,
            "production_schedule":"NOT_ENABLED"}

def main():
    report={"mode":"restart_replay","production_schedule":"NOT_ENABLED","market_data_written":False}
    try:
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report.update(replay(store))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__,writes=0)
        if isinstance(exc,StorageError) and len(exc.args)==1 and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc.args[0])):
            report["reason"]=exc.args[0]
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
