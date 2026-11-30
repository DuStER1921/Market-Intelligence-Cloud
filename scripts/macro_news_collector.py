"""P5B: private core macro vintages and official RSS observation journal."""
import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import requests
from scripts import macro_news_probe as m
from scripts.drive_storage import Drive, StorageError, oauth, require
from scripts.partition_store import PartitionStore, GZIP, JSON, SCHEMA, pack, unpack, json_bytes

UTC=timezone.utc
CHICAGO=ZoneInfo("America/Chicago")
SLOT=900
APPROVAL="PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1"
REGISTRY="registry.json"
HISTORICAL=("CPIAUCSL","PAYEMS","GDPC1")
KINDS=("macro","news")
MODES=("synthetic","vintage_probe","collect_macro","collect_news")

def iso(value):
    return m.aware(value).isoformat()

def timestamp(value):
    require(isinstance(value,str),"P5_TIME")
    t=datetime.fromisoformat(value)
    require(t.tzinfo is not None and t.utcoffset()==timedelta(0) and iso(t)==value,"P5_TIME")
    return t

def calendar_day(value):
    require(isinstance(value,str),"P5_DATE")
    day=date.fromisoformat(value)
    require(day.isoformat()==value,"P5_DATE")
    return day

def slot_at(now):
    return int(m.aware(now).timestamp())//SLOT*SLOT

def slot_day(slot):
    return datetime.fromtimestamp(slot,UTC).date()

def registry(store,kind,synthetic=False):
    require(kind in KINDS,"P5_KIND")
    folder=store.folder(store.root,("p5_synthetic_" if synthetic else "p5_core_")+kind+"_v1")
    value={"schema":"mic-p5-"+kind+"-v1","source":"SYNTHETIC" if synthetic else
           ("FRED_API_V1" if kind=="macro" else "OFFICIAL_RSS"),
           "universe":list(m.SERIES) if kind=="macro" else list(m.CORE_FEEDS),
           "calendar":"America/Chicago" if kind=="macro" else "UTC",
           "policy":"ONE_OBSERVED_VINTAGE_PER_DATE" if kind=="macro" else "15_MINUTE_OBSERVED_POLLS"}
    old=store.lookup(folder,REGISTRY)
    if old:
        meta,raw=store.read(folder,REGISTRY,JSON,old)
        require(raw==json_bytes(value) and meta["appProperties"].get("kind")=="registry","P5_REGISTRY_MISMATCH")
    else:
        require(not store.children(folder),"P5_MISSING_REGISTRY")
        store.write(folder,REGISTRY,JSON,json_bytes(value),{"kind":"registry"})
    return folder

def macro_validate(value,day):
    require(isinstance(value,dict) and set(value)=={"vintage_date","series"} and value["vintage_date"]==day.isoformat(),
            "P5_MACRO_IDENTITY")
    series=value["series"]
    require(isinstance(series,dict) and set(series)==set(m.SERIES),"P5_MACRO_COVERAGE")
    total=missing=0
    for name,record in series.items():
        require(set(record)=={"observed_at","response"},"P5_MACRO_RECORD")
        observed=timestamp(record["observed_at"])
        require(observed.astimezone(CHICAGO).date()==day,"P5_MACRO_CAPTURE_DAY")
        quality=m.fred_api_rows(json_bytes(record["response"]),name,day,m.observation_start(name,day))
        total+=quality["observations"];missing+=quality["missing_values"]
    return {"observations":total,"missing_values":missing,"series":len(series)}

def news_version(row):
    return hashlib.sha256(json_bytes({k:row[k] for k in ("source","url","title","published","published_precision")})).hexdigest()

def validate_event(row,observed):
    require(set(row)=={"source","url","title","published","published_precision"} and row["source"] in m.CORE_FEEDS,
            "P5_NEWS_EVENT")
    require(m.source_url(row["url"])==row["url"] and m.title_text(row["title"])==row["title"],"P5_NEWS_METADATA")
    precision=row["published_precision"];published=row["published"]
    if precision in ("TIMESTAMP","DATE_ONLY"):
        require(m.source_time(published,observed)==(published,precision),"P5_NEWS_PUBLICATION")
    else:
        require(precision in ("MISSING","UNPARSEABLE","TIMEZONE_UNKNOWN") and published is None,"P5_NEWS_PUBLICATION")

def news_validate(value,day):
    require(isinstance(value,dict) and set(value)=={"day","events","polls"} and value["day"]==day.isoformat(),
            "P5_NEWS_DAY")
    events=value["events"];polls=value["polls"]
    require(isinstance(events,dict) and isinstance(polls,list) and 0<len(polls)<=96,"P5_NEWS_JOURNAL")
    referenced=set();previous=-1
    for poll in polls:
        require(set(poll)=={"slot","sources"} and type(poll["slot"]) is int,"P5_NEWS_SLOT")
        slot=poll["slot"]
        require(slot%SLOT==0 and slot_day(slot)==day and slot>previous,"P5_NEWS_SLOT")
        previous=slot
        require(set(poll["sources"])==set(m.CORE_FEEDS),"P5_NEWS_COVERAGE")
        for source,record in poll["sources"].items():
            require(set(record)=={"observed_at","versions"},"P5_NEWS_SOURCE")
            observed=timestamp(record["observed_at"])
            require(slot_at(observed)==slot,"P5_NEWS_CAPTURE_SLOT")
            ids=record["versions"]
            require(isinstance(ids,list) and 0<len(ids)<=1000 and ids==sorted(set(ids)),"P5_NEWS_VERSION_LIST")
            for key in ids:
                require(key in events and events[key]["source"]==source,"P5_NEWS_REFERENCE")
                row=events[key];validate_event(row,observed)
                require(news_version(row)==key,"P5_NEWS_HASH")
                referenced.add(key)
    require(referenced==set(events),"P5_NEWS_ORPHAN")
    return {"versions":len(events),"polls":len(polls),"source_polls":len(polls)*len(m.CORE_FEEDS)}

def props(kind,day,counts):
    return {"kind":"p5_"+kind,"day":day.isoformat(),
            "rows":str(counts["observations"] if kind=="macro" else counts["versions"]),
            "state":"sealed" if kind=="macro" else "open"}

def partition_read(store,folder,kind,day):
    name=day.isoformat()+".json.gz";meta=store.lookup(folder,name)
    if meta is None:
        return None,None,None
    verified,data=store.read(folder,name,GZIP,meta)
    raw=unpack(data);value=json.loads(raw)
    counts=(macro_validate if kind=="macro" else news_validate)(value,day)
    require(raw==json_bytes(value) and verified["appProperties"]==
            {"mic_schema":SCHEMA,"sha256":verified["appProperties"]["sha256"],**props(kind,day,counts)},
            "P5_PARTITION_CONTRACT")
    return verified,value,counts

def collect_macro(store,folder,day,fetch):
    _,old,counts=partition_read(store,folder,"macro",day)
    if old is not None:
        return {"status":"PASS","outcome":"unchanged",**counts}
    value={"vintage_date":day.isoformat(),"series":fetch(day)}
    counts=macro_validate(value,day)
    outcome=store.write(folder,day.isoformat()+".json.gz",GZIP,pack(json_bytes(value)),props("macro",day,counts))
    return {"status":"PASS","outcome":outcome,**counts}

def collect_news(store,folder,now,fetch):
    slot=slot_at(now);day=slot_day(slot)
    meta,value,counts=partition_read(store,folder,"news",day)
    if value is not None:
        previous=value["polls"][-1]["slot"]
        require(slot>=previous,"P5_NEWS_CLOCK_REGRESSION")
        if slot==previous:
            return {"status":"PASS","outcome":"unchanged","new_versions":0,**counts,
                    "missing_slots_since_midnight":(slot%86400)//SLOT+1-counts["polls"]}
    else:
        value={"day":day.isoformat(),"events":{},"polls":[]}
    batch=fetch()
    require(set(batch)==set(m.CORE_FEEDS),"P5_NEWS_COVERAGE")
    poll={"slot":slot,"sources":{}}
    before=len(value["events"])
    for source,rows in batch.items():
        require(isinstance(rows,list) and 0<len(rows)<=1000,"P5_NEWS_EMPTY")
        observed=rows[0]["observed_at"];keys=set()
        for row in rows:
            require(row["source"]==source and row["observed_at"]==observed,"P5_NEWS_SOURCE")
            event={k:v for k,v in row.items() if k!="observed_at"}
            validate_event(event,timestamp(observed))
            key=news_version(event)
            require(key not in value["events"] or value["events"][key]==event,"P5_NEWS_HASH_COLLISION")
            value["events"][key]=event;keys.add(key)
        poll["sources"][source]={"observed_at":observed,"versions":sorted(keys)}
    value["polls"].append(poll)
    counts=news_validate(value,day)
    outcome=store.write(folder,day.isoformat()+".json.gz",GZIP,pack(json_bytes(value)),props("news",day,counts),meta)
    return {"status":"PASS","outcome":outcome,"new_versions":len(value["events"])-before,**counts,
            "missing_slots_since_midnight":(slot%86400)//SLOT+1-counts["polls"]}

def fred_capture(session,day,key,series=None,require_fresh=True):
    capture={}
    quality,health=m.fred_api_probe(session,day,key,series_ids=series,capture=capture,require_fresh=require_fresh)
    require(all(q["status"]=="PASS" for q in quality.values()),"P5_FRED_SOURCE_NOT_QUALIFIED")
    return capture

def rss_capture(session):
    result={}
    for source in m.CORE_FEEDS:
        raw=m.fetch(session,m.FEEDS[source])
        rows,_=m.rss_rows(raw,source,m.now_utc())
        result[source]=rows
    return result

def revision_summary(older,newer):
    result={}
    require(set(older)==set(newer),"P5_VINTAGE_SERIES")
    for series in older:
        a={r["date"]:r["value"] for r in older[series]["response"]["observations"]}
        b={r["date"]:r["value"] for r in newer[series]["response"]["observations"]}
        common={d for d in a.keys()&b.keys() if a[d] not in ("",".") and b[d] not in ("",".")}
        require(bool(common),"P5_VINTAGE_NO_OVERLAP")
        # Numeric equality, not differences in decimal formatting.
        changed=sum(m.Decimal(a[d])!=m.Decimal(b[d]) for d in common)
        result[series]={"common_numeric_observations":len(common),"revised_values":changed}
    return result

def vintage_probe(session,key,now):
    today=m.aware(now).astimezone(CHICAGO).date()
    first=today-timedelta(days=365);second=today-timedelta(days=180)
    old=fred_capture(session,first,key,HISTORICAL,require_fresh=False)
    new=fred_capture(session,second,key,HISTORICAL,require_fresh=False)
    return {"status":"PASS","vintage_dates":[first.isoformat(),second.isoformat()],
            "series":revision_summary(old,new),"request_scope":"SIX_HISTORICAL_AS_OF_REQUESTS",
            "intraday_publication_time":"NOT_PROVEN","market_data_written":False}

def fake_macro(day):
    result={}
    for series in m.SERIES:
        frequency=m.observation_frequency(series)
        dates=[day-timedelta(days=2),day-timedelta(days=1)]
        if frequency=="weekly":
            dates=[day-timedelta(days=14),day-timedelta(days=7)]
        elif frequency=="monthly":
            last=day.replace(day=1);dates=[(last-timedelta(days=1)).replace(day=1),last]
        elif frequency=="quarterly":
            last=day.replace(month=1+3*((day.month-1)//3),day=1)
            prev=last-timedelta(days=1);dates=[prev.replace(month=1+3*((prev.month-1)//3),day=1),last]
        stamp=day.isoformat()
        result[series]={"observed_at":iso(datetime.combine(day,datetime.min.time(),CHICAGO).astimezone(UTC)),
            "response":{"realtime_start":stamp,"realtime_end":stamp,"units":"lin","output_type":1,
                "sort_order":"asc","order_by":"observation_date","offset":0,"count":2,
                "observations":[{"date":d.isoformat(),"value":"100","realtime_start":stamp,"realtime_end":stamp}
                                for d in dates]}}
    return result

def fake_news(now,revision=False):
    return {s:[{"source":s,"url":"https://example.org/"+s,"title":"Synthetic revised" if revision and s=="BEA" else "Synthetic release",
                "published":None,"published_precision":"MISSING","observed_at":iso(now)}] for s in m.CORE_FEEDS}

def synthetic(store):
    day=date(2020,1,2);macro=registry(store,"macro",True);news=registry(store,"news",True)
    total=0
    for d in (day,day+timedelta(days=1)):
        collect_macro(store,macro,d,fake_macro)
        require(collect_macro(store,macro,d,fake_macro)["outcome"]=="unchanged","P5_MACRO_REPLAY")
        _,_,counts=partition_read(store,macro,"macro",d)
        total+=counts["observations"]
    require(total==72,"P5_MACRO_ROWS")
    now=datetime(2020,1,2,0,1,tzinfo=UTC)
    for offset in (0,2,3):
        t=now+timedelta(seconds=offset*SLOT)
        _,old,_=partition_read(store,news,"news",day)
        if old is None or old["polls"][-1]["slot"]<=slot_at(t):
            collect_news(store,news,t,lambda:fake_news(t,offset==3))
    t=now+timedelta(seconds=3*SLOT)
    replay=collect_news(store,news,t,lambda:fake_news(t,True))
    require(replay["outcome"]=="unchanged" and replay["new_versions"]==0,"P5_NEWS_REPLAY")
    _,journal,counts=partition_read(store,news,"news",day)
    require(counts=={"versions":5,"polls":3,"source_polls":12} and
            [p["slot"] for p in journal["polls"]]==[slot_at(now)+i*SLOT for i in (0,2,3)],
            "P5_SYNTHETIC_JOURNAL")
    return {"status":"PASS","macro_vintages":2,"macro_observations":total,"news_versions":5,
            "news_polls":3,"missing_news_slots":1,"replay_new_rows":0,
            "privacy":"PASS","integrity":"PASS","market_data_written":False}

def main():
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=MODES);args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED"}
    try:
        key=os.environ.get("FRED_API_KEY","").strip()
        if args.mode=="vintage_probe":
            with requests.Session() as session:
                report.update(vintage_probe(session,key,m.now_utc()))
        else:
            # FRED API terms explicitly restrict archival use; a generic owner flag is insufficient.
            require(args.mode!="collect_macro","FRED_ARCHIVE_PERMISSION_REQUIRED")
            if args.mode.startswith("collect_"):
                require(os.environ.get("MIC_MACRO_NEWS_RESEARCH_APPROVAL")==APPROVAL,"PROVIDER_RIGHTS_NOT_CONFIRMED")
            with requests.Session() as storage:
                store=PartitionStore(Drive(storage,oauth(storage)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                     os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
                store.check_budget(0)
                if args.mode=="synthetic":
                    report.update(synthetic(store))
                else:
                    kind=args.mode.split("_",1)[1];folder=registry(store,kind)
                    with requests.Session() as market:
                        now=m.now_utc()
                        if kind=="macro":
                            report.update(collect_macro(store,folder,now.astimezone(CHICAGO).date(),
                                                        lambda day:fred_capture(market,day,key)))
                        else:
                            report.update(collect_news(store,folder,now,lambda:rss_capture(market)))
                    report["market_data_written"]=report["outcome"]!="unchanged"
    except Exception as exc:
        report.update(m.guarded(lambda:(_ for _ in ()).throw(exc)))
        if isinstance(exc,StorageError) and len(exc.args)==1 and isinstance(exc.args[0],str) and re.fullmatch(r"[A-Z0-9_]{1,100}",exc.args[0]):
            report["reason"]=exc.args[0]
        report["write_outcome"]="UNKNOWN_IF_STARTED" if args.mode!="vintage_probe" else "NO_WRITES"
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
