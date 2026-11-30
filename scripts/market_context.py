"""Build a private derived report from already-authorized macro/news snapshots."""
import json
import os
import re
from datetime import datetime,timedelta,timezone
from decimal import Decimal

import requests
from scripts import macro_features as m,official_news_storage as n,official_news_replay as a
from scripts.drive_storage import Drive,StorageError,require,oauth,digest
from scripts.partition_store import PartitionStore,SCHEMA,JSON,json_bytes
from scripts.original_macro_replay import ReadOnlyDrive
from scripts.integration_audit import fingerprint

UTC=timezone.utc
FORMAT="mic-private-market-context-v1"
FOLDER="market_context_private_v1"
NAME="latest.json"
REG={"schema":FORMAT,"scope":"DERIVED_PRIVATE_MACRO_AND_OFFICIAL_NEWS_ONLY",
     "policy":"REPLACEABLE_REPORT_NOT_RAW_DATA","filename":NAME}
NEWS_DAYS=8
NEWS_LIMIT=100

def utc(value):
    t=datetime.fromisoformat(value)
    require(t.tzinfo is not None and t.utcoffset()==timedelta(0),"CONTEXT_CLOCK")
    return t

def news_context(journals,asof):
    first={};last_poll=None;current={}
    for day,obj in sorted(journals.items()):
        n.p.news_validate(obj,day)
        for poll in obj["polls"]:
            observed=[n.p.timestamp(rec["observed_at"]) for rec in poll["sources"].values()]
            ready=max(observed)
            if ready>asof:
                continue
            latest={}
            for source,rec in poll["sources"].items():
                stamp=rec["observed_at"]
                for key in rec["versions"]:
                    event=obj["events"][key]
                    n.validate_metadata(event,n.p.timestamp(stamp))
                    first.setdefault(key,stamp)
                    # Preserve conflicting published timestamps as distinct versions.
                    latest[key]={**event,"first_observed_in_window_utc":first[key],
                                 "observed_at_utc":stamp}
            current=latest
            last_poll=(poll["slot"],ready)
    if last_poll is None:
        return {"status":"UNAVAILABLE","reason":"NO_COMPLETE_POLL_AS_OF","entries":[]}
    slot,ready=last_poll
    entries=sorted(current.values(),key=lambda x:(x["published"] or "",x["source"],x["url"]),reverse=True)
    return {"status":"AVAILABLE" if asof-ready<=timedelta(minutes=30) else "STALE",
            "latest_poll_slot":slot,"latest_observed_at":ready.isoformat(),
            "complete_sources":len(n.n.RIGHTS),"latest_poll_versions":len(entries),
            "unique_versions_in_observed_window":len(first),"window_days":NEWS_DAYS,
            "displayed_entries":min(len(entries),NEWS_LIMIT),"entries":entries[:NEWS_LIMIT],
            "interpretation":"Rolling feed metadata; first seen is not publication time or complete news history."}

def read_news(store,asof):
    folder=a.folder_identity(store,False)
    names=[n.p.REGISTRY]+[(asof.date()-timedelta(days=i)).isoformat()+".json.gz" for i in range(NEWS_DAYS)]
    def inventory():
        out={}
        for name in names:
            meta=store.lookup(folder,name)
            if meta is not None:
                out[name]=fingerprint(meta)
        return out
    initial=inventory()
    require(n.p.REGISTRY in initial,"CONTEXT_NEWS_REGISTRY_MISSING")
    reader=a.Reader(store,folder,set(initial))
    require(reader.initial==initial,"CONTEXT_NEWS_CHANGED")
    meta,raw=reader.read(folder,n.p.REGISTRY,JSON)
    require(raw==json_bytes(n.registry_value(False)) and
            meta["appProperties"]=={"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
            "CONTEXT_NEWS_REGISTRY")
    journals={}
    for name in sorted(set(initial)-{n.p.REGISTRY}):
        day=n.p.calendar_day(name[:-8])
        journal=n.RestrictedJournal(reader,folder,day)
        _,obj,_=n.p.partition_read(journal,folder,"news",day)
        require(obj is not None,"CONTEXT_NEWS_DAY_MISSING")
        journals[day]=obj
    result=news_context(journals,asof)
    manifest=reader.finish()
    require(inventory()==initial and a.folder_identity(store,False)==folder,"CONTEXT_NEWS_CHANGED")
    store.drive.verify_root(store.root,store.parent)
    return result,manifest

def compose(macro,macro_manifest,news,news_manifest,asof):
    require(asof.tzinfo is not None and asof.utcoffset()==timedelta(0),"CONTEXT_CLOCK")
    ready=utc(macro["capture_available_at"])
    require(ready<=asof,"CONTEXT_MACRO_FUTURE")
    require(macro["historical_pit"] is False,"CONTEXT_MACRO_VINTAGE")
    if news["status"]!="UNAVAILABLE":
        require(utc(news["latest_observed_at"])<=asof,"CONTEXT_NEWS_FUTURE")
    for metric in macro["features"].values():
        if metric["status"]=="AVAILABLE":
            require(utc(metric["available_at_utc"])<=asof and Decimal(metric["value"]).is_finite(),
                    "CONTEXT_METRIC_INVALID")
    return {"schema":FORMAT,"generated_at_utc":asof.isoformat(),"scope":"PRIVATE_RESEARCH_ONLY",
            "macro":{**macro,"status":"AVAILABLE" if asof-ready<=timedelta(hours=36) else "STALE",
                     "input_manifest":macro_manifest},
            "news":{**news,"input_manifest":news_manifest},
            "crypto":{"status":"BLOCKED","reason":"PROVIDER_USAGE_RIGHTS_UNRESOLVED"},
            "stocks":{"status":"BLOCKED","reason":"PROVIDER_USAGE_RIGHTS_UNRESOLVED"},
            "dex":{"status":"BLOCKED","reason":"PROVIDER_USAGE_RIGHTS_UNRESOLVED"},
            "risk_regime":{"status":"UNAVAILABLE","reason":"NO_VALIDATED_CROSS_ASSET_MODEL"},
            "historical_pit":False,"trade_signals":False}

def output_registry(store,folder):
    raw=json_bytes(REG)
    old=store.lookup(folder,n.p.REGISTRY)
    if old is None:
        require(not store.children(folder),"CONTEXT_REGISTRY_MISSING")
        store.write(folder,n.p.REGISTRY,JSON,raw,{"kind":"registry"})
    else:
        meta,data=store.read(folder,n.p.REGISTRY,JSON,old)
        require(data==raw and meta["appProperties"]==
                {"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
                "CONTEXT_REGISTRY_MISMATCH")

def publish(store,report):
    require(report["schema"]==FORMAT and report["scope"]=="PRIVATE_RESEARCH_ONLY","CONTEXT_SCHEMA")
    raw=json_bytes(report)
    store.check_budget(len(raw)+len(json_bytes(REG)))
    folder=store.folder(store.root,FOLDER)
    output_registry(store,folder)
    children=[x["name"] for x in store.children(folder)]
    require(len(children)==len(set(children)) and set(children)<={n.p.REGISTRY,NAME},"CONTEXT_OUTPUT_SCOPE")
    old=store.lookup(folder,NAME)
    if old is not None:
        verified,prior=store.read(folder,NAME,JSON,old)
        prior=json.loads(prior)
        require(prior["schema"]==FORMAT and prior["scope"]=="PRIVATE_RESEARCH_ONLY" and
                verified["appProperties"]=={"mic_schema":SCHEMA,"sha256":digest(json_bytes(prior)),
                                            "kind":"derived_context","state":"open"} and
                utc(prior["generated_at_utc"])<=utc(report["generated_at_utc"]),"CONTEXT_OUTPUT_REGRESSION")
        old=verified
    return store.write(folder,NAME,JSON,raw,{"kind":"derived_context","state":"open"},old)

def main():
    result={"mode":"private_context","status":"FAIL","provider_fetches":0,"public_market_values":False}
    try:
        asof=datetime.now(UTC)
        def storage(session,klass):
            return PartitionStore(klass(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                  os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
        with requests.Session() as session:
            reader=storage(session,ReadOnlyDrive)
            macro,mm=m.load(reader,asof)
            news,nm=read_news(reader,asof)
        report=compose(macro,mm,news,nm,asof)
        with requests.Session() as session:
            outcome=publish(storage(session,Drive),report)
        result.update(status="PASS",outcome=outcome,macro_features=len(macro["features"]),
                      macro_available=sum(v["status"]=="AVAILABLE" for v in macro["features"].values()),
                      news_status=news["status"],news_entries=len(news["entries"]),
                      report_sha256=digest(json_bytes(report)),report_bytes=len(json_bytes(report)),
                      raw_data_written=False,private_report_written=outcome!="unchanged")
    except Exception as exc:
        result.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            result["reason"]=str(exc)
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0 if result["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
