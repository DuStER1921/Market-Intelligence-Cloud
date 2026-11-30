"""Private first-party news metadata journal; reuse the existing P5 partition contract."""
import argparse
import json
import os
import re
from datetime import datetime,timedelta,timezone
import requests

from scripts import official_news_metadata_probe as n, macro_news_collector as p
from scripts.drive_storage import Drive,StorageError,oauth,require,digest
from scripts.partition_store import PartitionStore,SCHEMA,JSON,GZIP,json_bytes,unpack

APPROVAL="APPROVE_OFFICIAL_NEWS_PRIVATE_V1"
SYNTH="official_news_metadata_synthetic_v1"
REAL="official_news_metadata_private_v1"
NOW=datetime(2020,1,2,0,1,tzinfo=timezone.utc)

def registry_value(synthetic):
    return {"schema":"mic-official-news-metadata-v1","source":"SYNTHETIC_ONLY" if synthetic else "OFFICIAL_RSS_FILTERED",
            "universe":list(n.RIGHTS),"rights":n.RIGHTS,
            "policy":"15_MINUTE_OBSERVED_POLLS","calendar":"UTC",
            "fields":sorted(n.FIELDS),"article_fetches":False,
            "coverage":"FILTERED_ROLLING_FEED_NOT_COMPLETE_HISTORY",
            "attribution":"Publisher/source and original official link retained"}

def registry(store,synthetic):
    folder=store.folder(store.root,SYNTH if synthetic else REAL)
    raw=json_bytes(registry_value(synthetic))
    old=store.lookup(folder,p.REGISTRY)
    if old:
        meta,data=store.read(folder,p.REGISTRY,JSON,old)
        require(data==raw and meta["appProperties"]==
                {"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
                "NEWS_REGISTRY_MISMATCH")
    else:
        require(not store.children(folder),"NEWS_MISSING_REGISTRY")
        store.write(folder,p.REGISTRY,JSON,raw,{"kind":"registry"})
    return folder

def validate_metadata(row,observed):
    require(row["source"] in n.RIGHTS and n.allowed_link(row["source"],row["url"])
            and n.canonical_link(row["source"],row["url"])==row["url"],
            "NEWS_FIRST_PARTY_SCOPE")
    p.validate_event(row,observed)
    if row["published_precision"]=="DATE_ONLY":
        require(p.calendar_day(row["published"])<=observed.date(),"NEWS_FUTURE_DATE")

def validate_journal(data,day):
    raw=unpack(data)
    obj=json.loads(raw)
    counts=p.news_validate(obj,day)
    require(raw==json_bytes(obj),"NEWS_NONCANONICAL")
    for poll in obj["polls"]:
        for record in poll["sources"].values():
            observed=p.timestamp(record["observed_at"])
            for version in record["versions"]:
                validate_metadata(obj["events"][version],observed)
    return counts

class RestrictedJournal:
    """Apply the narrower source/link policy on every partition read and write."""
    def __init__(self,store,folder,day):
        self.store=store
        self.folder=folder
        self.day=day
        self.name=day.isoformat()+".json.gz"

    def check(self,folder,name,mime=None):
        require((folder,name)==(self.folder,self.name) and mime in (None,GZIP),
                "NEWS_JOURNAL_SCOPE")

    def lookup(self,folder,name):
        self.check(folder,name)
        return self.store.lookup(folder,name)

    def read(self,folder,name,mime,meta=None):
        self.check(folder,name,mime)
        verified,data=self.store.read(folder,name,mime,meta)
        validate_journal(data,self.day)
        return verified,data

    def write(self,folder,name,mime,data,extra,previous=None):
        self.check(folder,name,mime)
        counts=validate_journal(data,self.day)
        require(extra==p.props("news",self.day,counts),"NEWS_JOURNAL_PROPERTIES")
        return self.store.write(folder,name,mime,data,extra,previous)

def collect(store,folder,now,fetch):
    rd=RestrictedJournal(store,folder,p.slot_day(p.slot_at(now)))
    return p.collect_news(rd,folder,now,fetch)

def capture(session,clock=lambda:datetime.now(timezone.utc)):
    batch={}
    for source in n.RIGHTS:
        rows,q=n.select(n.m.fetch(session,n.m.FEEDS[source]),source,clock())
        require(q["status"]=="PASS","NEWS_SOURCE_NOT_READY")
        batch[source]=rows
    return batch

def fake(now,revision=False):
    urls={"FED_MONETARY":"https://www.federalreserve.gov/newsevents/pressreleases/monetarysynthetic.htm",
          "FED_SPEECHES":"https://www.federalreserve.gov/newsevents/speech/synthetic.htm",
          "BEA":"https://www.bea.gov/news/synthetic",
          "ECB":"https://www.ecb.europa.eu/press/pr/date/2020/html/synthetic.en.html"}
    return {source:[{"source":source,"url":url,
                     "title":"Synthetic revised" if source=="BEA" and revision else "Synthetic release",
                     "published":None,"published_precision":"MISSING",
                     "observed_at":now.isoformat()}] for source,url in urls.items()}

def no_fetch():
    raise StorageError("NEWS_REPLAY_FETCH_FORBIDDEN")

def synthetic(store):
    folder=registry(store,True)
    for offset in (0,2,3):
        now=NOW+timedelta(seconds=offset*p.SLOT)
        rd=RestrictedJournal(store,folder,now.date())
        _,old,_=p.partition_read(rd,folder,"news",now.date())
        if old is None or old["polls"][-1]["slot"]<=p.slot_at(now):
            if old is not None and old["polls"][-1]["slot"]==p.slot_at(now):
                fetch=no_fetch
            else:
                fetch=lambda:fake(now,offset==3)
            collect(store,folder,now,fetch)
    final=NOW+timedelta(seconds=3*p.SLOT)
    result=collect(store,folder,final,no_fetch)
    require(result=={"status":"PASS","outcome":"unchanged","new_versions":0,
                     "versions":5,"polls":3,"source_polls":12,"missing_slots_since_midnight":1},
            "NEWS_SYNTHETIC_REPLAY")
    return {**result,"privacy":"PASS","integrity":"PASS","market_data_written":False,
            "replay_fetches":0,"replay_writes":0,"article_fetches":0}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["synthetic","collect"])
    args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED","article_fetches":0}
    try:
        if args.mode=="collect":
            require(os.environ.get("MIC_NEWS_APPROVAL")==APPROVAL,"NEWS_OWNER_APPROVAL_REQUIRED")
        with requests.Session() as storage:
            store=PartitionStore(Drive(storage,oauth(storage)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            store.check_budget(0)
            if args.mode=="synthetic":
                report.update(synthetic(store))
            else:
                folder=registry(store,False)
                with requests.Session() as market:
                    now=datetime.now(timezone.utc)
                    report.update(collect(store,folder,now,lambda:capture(market)))
                report["market_data_written"]=report["outcome"]!="unchanged"
                report["capture_slot"]=p.slot_at(now)
                report["capture_day"]=p.slot_day(p.slot_at(now)).isoformat()
                if os.environ.get("GITHUB_OUTPUT"):
                    with open(os.environ["GITHUB_OUTPUT"],"a",encoding="utf-8") as output:
                        output.write("capture_slot="+str(report["capture_slot"])+"\n")
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
        report["write_outcome"]="UNKNOWN_IF_STARTED"
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
