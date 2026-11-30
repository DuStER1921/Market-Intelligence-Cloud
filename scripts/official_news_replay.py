"""Independent GET-only readback and same-slot replay of an official news journal."""
import argparse
import json
import os
import re
from datetime import datetime,timedelta,timezone

import requests
from scripts import official_news_storage as s
from scripts.drive_storage import StorageError,require,oauth,digest,MIME_FOLDER
from scripts.partition_store import PartitionStore,SCHEMA,JSON,json_bytes
from scripts.integration_audit import fingerprint
from scripts.original_macro_replay import ReadOnlyDrive

p=s.p
UTC=timezone.utc

class Reader:
    def __init__(self,store,folder,names):
        self.store=store
        self.folder=folder
        self.names=names
        self.initial=self.snapshot()
        self.verified={}

    def snapshot(self):
        result={}
        for name in self.names:
            meta=self.store.lookup(self.folder,name)
            require(meta is not None,"NEWS_AUDIT_MISSING_OBJECT")
            result[name]=fingerprint(meta)
        return result

    def lookup(self,folder,name):
        require(folder==self.folder and name in self.names,"NEWS_AUDIT_SCOPE")
        meta=self.store.lookup(folder,name)
        require(meta is not None and fingerprint(meta)==self.initial[name],"NEWS_AUDIT_CHANGED")
        return meta

    def read(self,folder,name,mime,meta=None):
        found=self.lookup(folder,name)
        require(meta is None or fingerprint(meta)==fingerprint(found),"NEWS_AUDIT_CHANGED")
        verified,data=self.store.read(folder,name,mime,found)
        require(fingerprint(verified)==self.initial[name],"NEWS_AUDIT_CHANGED")
        self.verified[name]=fingerprint(verified)
        return verified,data

    def write(self,*args,**kwargs):
        raise StorageError("NEWS_AUDIT_WRITE_FORBIDDEN")

    def finish(self):
        require(self.verified==self.initial and self.snapshot()==self.initial,"NEWS_AUDIT_CHANGED")
        objects=[self.verified[k] for k in sorted(self.verified)]
        return {"objects_verified":len(objects),"bytes_verified":sum(v["size"] for v in objects),
                "manifest_sha256":digest(json_bytes(objects))}

def folder_identity(store,synthetic):
    name=s.SYNTH if synthetic else s.REAL
    found=store.lookup(store.root,name)
    require(found is not None,"NEWS_AUDIT_MISSING_FOLDER")
    meta=store.drive.private(found["id"])
    store.verify_meta(meta,store.root,name,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
    require(meta["id"]==found["id"],"NEWS_AUDIT_FOLDER_IDENTITY")
    return meta["id"]

def audit(store,synthetic,slot,now):
    require(type(slot) is int and slot>=0 and slot%p.SLOT==0,"NEWS_AUDIT_SLOT")
    require(now.tzinfo is not None and now.utcoffset()==timedelta(0)
            and slot<=p.slot_at(now),"NEWS_AUDIT_FUTURE_SLOT")
    day=p.slot_day(slot)
    folder=folder_identity(store,synthetic)
    name=day.isoformat()+".json.gz"
    names={p.REGISTRY,name}
    if synthetic:
        require(day==s.NOW.date() and slot==p.slot_at(s.NOW)+3*p.SLOT,"NEWS_AUDIT_SYNTHETIC_SLOT")
        children=[x["name"] for x in store.children(folder)]
        require(len(children)==2 and set(children)==names,"NEWS_AUDIT_SYNTHETIC_INVENTORY")
    rd=Reader(store,folder,names)
    meta,raw=rd.read(folder,p.REGISTRY,JSON)
    require(raw==json_bytes(s.registry_value(synthetic)) and
            meta["appProperties"]=={"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},
            "NEWS_AUDIT_REGISTRY")
    journal=s.RestrictedJournal(rd,folder,day)
    _,value,counts=p.partition_read(journal,folder,"news",day)
    require(value is not None and value["polls"][-1]["slot"]==slot,"NEWS_AUDIT_LATEST_SLOT")
    first={}; unique_urls=set(); per_source={k:0 for k in s.n.RIGHTS}
    for poll in value["polls"]:
        for source,record in poll["sources"].items():
            observed=p.timestamp(record["observed_at"])
            require(observed<=now,"NEWS_AUDIT_FUTURE_OBSERVATION")
            for version in record["versions"]:
                event=value["events"][version]
                if version not in first:
                    first[version]=record["observed_at"]
                    per_source[source]+=1
                unique_urls.add((source,event["url"]))
    slots=[q["slot"] for q in value["polls"]]
    gaps=(slots[-1]-slots[0])//p.SLOT+1-len(slots)
    require(len(first)==counts["versions"],"NEWS_AUDIT_ACCOUNTING")
    if synthetic:
        require(counts=={"versions":5,"polls":3,"source_polls":12} and
                slots==[p.slot_at(s.NOW)+i*p.SLOT for i in (0,2,3)] and gaps==1 and
                per_source=={"FED_MONETARY":1,"FED_SPEECHES":1,"BEA":2,"ECB":1}
                and len(unique_urls)==4,"NEWS_AUDIT_SYNTHETIC_BASELINE")
        for event in value["events"].values():
            require(event["title"] in ("Synthetic release","Synthetic revised") and
                    (event["title"]!="Synthetic revised" or event["source"]=="BEA") and
                    event["published"] is None,"NEWS_AUDIT_SYNTHETIC_BASELINE")
    before=rd.finish()
    replay=s.collect(rd,folder,datetime.fromtimestamp(slot,UTC),s.no_fetch)
    require(replay["outcome"]=="unchanged" and replay["new_versions"]==0 and
            all(replay[k]==v for k,v in counts.items()),"NEWS_AUDIT_REPLAY")
    require(rd.finish()==before and folder_identity(store,synthetic)==folder,"NEWS_AUDIT_CHANGED")
    store.drive.verify_root(store.root,store.parent)
    return {"status":"PASS","scope":"SYNTHETIC" if synthetic else "REAL_SELECTED_UTC_DAY",
            "day":day.isoformat(),"last_slot":slot,**counts,**before,
            "unique_source_urls":len(unique_urls),"versions_by_source":per_source,
            "missing_slots_between_first_and_last":gaps,
            "first_observed_sha256":digest(json_bytes(sorted(first.items()))),
            "writes":0,"provider_fetches":0,"article_fetches":0,
            "market_data_written":False,"production_schedule":"NOT_ENABLED"}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["synthetic","real"])
    parser.add_argument("--slot",type=int)
    args=parser.parse_args()
    report={"mode":"news_independent_replay","market_data_written":False}
    try:
        slot=p.slot_at(s.NOW)+3*p.SLOT if args.mode=="synthetic" else args.slot
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report.update(audit(store,args.mode=="synthetic",slot,datetime.now(UTC)))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            report["reason"]=str(exc)
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
