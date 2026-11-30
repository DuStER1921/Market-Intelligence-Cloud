"""Fixed seven full UTC days of approved official metadata, then read-only audit."""
import argparse
import json
import os
from datetime import date,datetime,timedelta,timezone

UTC=timezone.utc
START=date(2026,12,1)
END=START+timedelta(days=7)
COLLECT_CRON="3,18,33,48 * 1-7 12 *"
AUDIT_CRON="17 1 8 12 *"
STEP=900

def action(now,event,cron):
    if now.tzinfo is None or now.utcoffset()!=timedelta(0):
        raise ValueError("NEWS_PILOT_CLOCK")
    if event=="push":
        return "verify"
    if event!="schedule":
        return "skip"
    if cron==COLLECT_CRON and START<=now.date()<END:
        return "collect"
    if cron==AUDIT_CRON and now.date()==END:
        return "audit"
    return "skip"

def slot(now):
    return int(now.timestamp())//STEP*STEP

def gate(now,mode,expected=None):
    cron=COLLECT_CRON if mode=="collect" else AUDIT_CRON
    if action(now,"schedule",cron)!=mode or (expected is not None and slot(now)!=expected):
        raise ValueError("NEWS_PILOT_OUTSIDE_WINDOW")

def coverage(days):
    expected={slot(datetime.combine(START,datetime.min.time(),UTC))+i*STEP for i in range(7*96)}
    for day,slots in days.items():
        if not START<=day<END or any(type(v) is not int or datetime.fromtimestamp(v,UTC).date()!=day for v in slots):
            raise ValueError("NEWS_PILOT_SLOT_IDENTITY")
    observed=[v for slots in days.values() for v in slots]
    if len(observed)!=len(set(observed)) or not set(observed)<=expected:
        raise ValueError("NEWS_PILOT_SLOT_IDENTITY")
    return {"expected_slots":len(expected),"captured_slots":len(observed),
            "missing_slots":len(expected-set(observed)),
            "per_day":[{"day":(START+timedelta(days=i)).isoformat(),
                        "captured":len(days.get(START+timedelta(days=i),[])),
                        "missing":96-len(days.get(START+timedelta(days=i),[]))}
                       for i in range(7)],
            "pilot_acceptance":"PASS" if set(observed)==expected else "INCOMPLETE"}

def final_audit(store,now):
    from scripts import official_news_storage as s,official_news_replay as a
    from scripts.drive_storage import require,digest
    from scripts.partition_store import SCHEMA,JSON,json_bytes
    from scripts.integration_audit import fingerprint
    gate(now,"audit")
    folder=a.folder_identity(store,False)
    days=[START+timedelta(days=i) for i in range(7)]
    def inventory():
        names=[s.p.REGISTRY]+[d.isoformat()+".json.gz" for d in days]
        out={}
        for name in names:
            meta=store.lookup(folder,name)
            if meta is not None:
                out[name]=fingerprint(meta)
        return out
    initial=inventory()
    require(s.p.REGISTRY in initial,"NEWS_PILOT_MISSING_REGISTRY")
    rd=a.Reader(store,folder,set(initial))
    require(rd.initial==initial,"NEWS_PILOT_INVENTORY_CHANGED")
    meta,raw=rd.read(folder,s.p.REGISTRY,JSON)
    require(raw==json_bytes(s.registry_value(False)) and
            meta["appProperties"]=={"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
            "NEWS_PILOT_REGISTRY")
    observed={};first={};urls=set();versions_total=0
    for day in days:
        name=day.isoformat()+".json.gz"
        if name not in initial:
            continue
        journal=s.RestrictedJournal(rd,folder,day)
        _,value,counts=s.p.partition_read(journal,folder,"news",day)
        require(value is not None,"NEWS_PILOT_MISSING_DAY")
        observed[day]=[poll["slot"] for poll in value["polls"]]
        versions_total+=counts["versions"]
        for poll in value["polls"]:
            for source,record in poll["sources"].items():
                stamp=s.p.timestamp(record["observed_at"])
                require(stamp<=now,"NEWS_PILOT_FUTURE_OBSERVATION")
                for version in record["versions"]:
                    first.setdefault(version,record["observed_at"])
                    urls.add((source,value["events"][version]["url"]))
    manifest=rd.finish()
    require(inventory()==initial and a.folder_identity(store,False)==folder,"NEWS_PILOT_INVENTORY_CHANGED")
    store.drive.verify_root(store.root,store.parent)
    return {**coverage(observed),**manifest,"unique_versions":len(first),
            "unique_source_urls":len(urls),"daily_version_sum":versions_total,
            "first_observed_in_pilot_sha256":digest(json_bytes(sorted(first.items()))),
            "writes":0,"provider_fetches":0,"article_fetches":0}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["plan","collect","audit"])
    args=parser.parse_args()
    now=datetime.now(UTC)
    if args.mode=="plan":
        mode=action(now,os.environ.get("GITHUB_EVENT_NAME"),os.environ.get("NEWS_CRON"))
        print("NEWS_PILOT_ACTION="+mode)
        with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as output:
            output.write("action="+mode+"\nslot="+str(slot(now))+"\n")
        return 0
    expected=int(os.environ["NEWS_EXPECTED_SLOT"]) if args.mode=="collect" else None
    gate(now,args.mode,expected)
    import requests
    from scripts import official_news_storage as s, official_news_replay as a
    from scripts.drive_storage import Drive,oauth,require,StorageError
    from scripts.partition_store import PartitionStore
    from scripts.original_macro_replay import ReadOnlyDrive
    result={"mode":args.mode,"status":"FAIL"}
    try:
        if args.mode=="collect":
            require(os.environ.get("MIC_NEWS_APPROVAL")==s.APPROVAL,"NEWS_OWNER_APPROVAL_REQUIRED")
        with requests.Session() as session:
            klass=Drive if args.mode=="collect" else ReadOnlyDrive
            store=PartitionStore(klass(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            if args.mode=="audit":
                result.update(final_audit(store,datetime.now(UTC)))
                result["status"]=result["pilot_acceptance"]
            else:
                store.check_budget(0)
                folder=a.folder_identity(store,False)
                # Validate existing registry; never create an alternate dataset.
                require(store.lookup(folder,s.p.REGISTRY) is not None,"NEWS_PILOT_MISSING_REGISTRY")
                require(s.registry(store,False)==folder,"NEWS_PILOT_FOLDER_IDENTITY")
                current=datetime.now(UTC)
                gate(current,"collect",expected)
                with requests.Session() as market:
                    def fetch():
                        gate(datetime.now(UTC),"collect",expected)
                        batch=s.capture(market)
                        gate(datetime.now(UTC),"collect",expected)
                        return batch
                    result.update(s.collect(store,folder,current,fetch))
                result["capture_slot"]=expected
        if args.mode=="collect":
            # New session with GET-only Drive transport, no provider calls.
            with requests.Session() as session:
                store=PartitionStore(ReadOnlyDrive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                     os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
                result["read_only_replay"]=a.audit(store,False,expected,datetime.now(UTC))
    except Exception as exc:
        result.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and str(exc).isascii() and str(exc).replace("_","").isalnum():
            result["reason"]=str(exc)
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0 if result["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
