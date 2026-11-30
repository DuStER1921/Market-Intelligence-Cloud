"""P6A independent, read-only audit of prior synthetic cloud acceptances."""
import hashlib
import json
import os
import re
from datetime import date, timedelta
import pandas as pd
import requests
from scripts import binance_collector as b, stock_collector as s, dex_collector as d, macro_news_collector as m
from scripts.drive_storage import Drive, StorageError, require, oauth, MIME_FOLDER
from scripts.partition_store import PartitionStore, JSON, GZIP, SCHEMA, json_bytes, natural

START=1577836800
DAY=date(2020,1,2)
REG="registry.json"
EXPECTED={
    "p1_p2_synthetic_v1":("2020-01-01.csv.gz","2020-01-02.csv.gz"),
    "p3_stock_synthetic_intraday_v1":("2026-11-25.csv.gz","2026-11-27.csv.gz"),
    "p3_stock_synthetic_daily_v1":("2026-11-25.csv.gz","2026-11-27.csv.gz"),
    "p4_synthetic_bars_v1":("2020-01-01.csv.gz","2020-01-02.csv.gz"),
    "p4_synthetic_chain_v1":("2020-01-01.json.gz","2020-01-02.json.gz"),
    "p4_synthetic_snapshots_v1":("2020-01-01.json.gz",),
    "p5_synthetic_macro_v1":("2020-01-02.json.gz","2020-01-03.json.gz"),
    "p5_synthetic_news_v1":("2020-01-02.json.gz",),
}

def fingerprint(meta):
    return {"id":meta["id"],"name":meta["name"],"mimeType":meta["mimeType"],
            "parents":meta["parents"],"size":natural(meta["size"]),
            "appProperties":meta["appProperties"]}

class ReadOnlyAudit:
    """No create/update methods delegated; missing objects never repaired."""
    def __init__(self,store):
        self._store=store
        self.root=store.root
        self.folders={}
        self.inventories={}
        self.verified={}
    def folder(self,parent,name):
        require(parent==self.root and name in EXPECTED,"AUDIT_SCOPE")
        if name in self.folders:
            return self.folders[name]
        meta=self._store.lookup(parent,name)
        require(meta is not None,"AUDIT_MISSING_DATASET")
        private=self._store.drive.private(meta["id"])
        self._store.verify_meta(private,parent,name,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
        require(private["id"]==meta["id"] and meta["id"] not in self.folders.values(),"AUDIT_FOLDER_IDENTITY")
        folder=meta["id"]
        children=self._store.children(folder)
        names=[x["name"] for x in children]
        require(len(names)==len(set(names)) and set(names)=={REG,*EXPECTED[name]},"AUDIT_INVENTORY_MISMATCH")
        self.folders[name]=folder
        self.inventories[folder]={x["name"]:x for x in children}
        return folder
    def children(self,folder):
        require(folder in self.inventories,"AUDIT_SCOPE")
        return list(self.inventories[folder].values())
    def lookup(self,folder,name):
        require(folder in self.inventories,"AUDIT_SCOPE")
        return self.inventories[folder].get(name)
    def verify_meta(self,*args,**kwargs):
        return self._store.verify_meta(*args,**kwargs)
    def read(self,folder,name,mime,meta=None):
        expected=self.lookup(folder,name)
        require(expected is not None,"AUDIT_MISSING_OBJECT")
        require(meta is None or fingerprint(meta)==fingerprint(expected),"AUDIT_METADATA_CHANGED")
        verified,data=self._store.read(folder,name,mime,expected)
        require(fingerprint(verified)==fingerprint(expected),"AUDIT_METADATA_CHANGED")
        self.verified[(folder,name)]=fingerprint(verified)
        return verified,data
    def write(self,*args,**kwargs):
        raise StorageError("AUDIT_WRITE_FORBIDDEN")
    def finish(self):
        require(set(self.folders)==set(EXPECTED),"AUDIT_DATASET_COVERAGE")
        require(set(self.verified)=={(f,n) for f,items in self.inventories.items() for n in items},"AUDIT_READ_COVERAGE")
        # Recheck inventory after every byte has been read; no silent concurrent changes.
        for name,folder in self.folders.items():
            current=self._store.lookup(self.root,name)
            require(current is not None and current["id"]==folder,"AUDIT_FOLDER_CHANGED")
            self._store.verify_meta(self._store.drive.private(folder),self.root,name,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
            items=self._store.children(folder)
            require(len(items)==len(self.inventories[folder]) and
                    {x["name"]:fingerprint(x) for x in items}==
                    {n:fingerprint(x) for n,x in self.inventories[folder].items()},"AUDIT_INVENTORY_CHANGED")
        self._store.drive.verify_root(self.root,self._store.parent)
        manifest=[{"dataset":name,"objects":[self.verified[(folder,n)] for n in sorted(self.inventories[folder])]}
                  for name,folder in sorted(self.folders.items())]
        return {"datasets":len(self.folders),"objects_verified":len(self.verified),
                "registries":len(self.folders),"partitions":len(self.verified)-len(self.folders),
                "compressed_bytes":sum(x["size"] for x in self.verified.values()),
                "manifest_sha256":hashlib.sha256(json_bytes(manifest)).hexdigest()}

def registry_check(a,folder,value):
    meta,data=a.read(folder,REG,JSON)
    require(data==json_bytes(value) and meta["appProperties"]=={
        "mic_schema":SCHEMA,"sha256":hashlib.sha256(data).hexdigest(),"kind":"registry"},"AUDIT_REGISTRY_MISMATCH")

def audit(store):
    a=ReadOnlyAudit(store);counts={}
    folder=a.folder(a.root,b.SYNTH_FOLDER);start=START*1000
    registry_check(a,folder,b.registry_value(b.SYMBOLS,start,"SYNTHETIC"))
    items=b.inventory(a,folder,start,b.SYMBOLS)
    require({k:v[1] for k,v in items.items()}=={start:start+b.DAY,start+b.DAY:start+b.DAY+3*b.STEP},"AUDIT_BINANCE_BOUNDARY")
    total=0
    for day,(meta,end) in items.items():
        _,raw=a.read(folder,b.day_name(day),GZIP,meta)
        total+=len(b.decode(raw,b.SYMBOLS,day,end))
    require(total==7857,"AUDIT_BINANCE_ROWS")
    counts["binance_rows"]=total
    final=pd.Timestamp("2026-11-28T12:00:00Z");cal=s.calendar(final)
    for kind,target in (("intraday",1440),("daily",54)):
        folder=a.folder(a.root,"p3_stock_synthetic_"+kind+"_v1")
        registry_check(a,folder,s.registry_value(kind,"2026-11-25","SYNTHETIC"))
        sessions=s.available_sessions(cal,kind,final,"2026-11-25")
        require([s.session_name(x) for x in sessions]==["2026-11-25","2026-11-27"],"AUDIT_STOCK_CALENDAR")
        items=s.inventory(a,folder,sessions,kind,cal);total=0
        for session in sessions:
            expected,complete=s.grid(cal,session,kind,final)
            meta,count=items[s.session_name(session)]
            require(complete and count==len(expected),"AUDIT_STOCK_BOUNDARY")
            _,raw=a.read(folder,s.session_file(session),GZIP,meta)
            total+=len(s.decode(raw,s.symbols_for(kind),session,expected,kind,cal))
        require(total==target,"AUDIT_STOCK_ROWS")
        counts["stock_"+kind+"_rows"]=total
    for kind in d.KINDS:
        folder=a.folder(a.root,"p4_synthetic_"+kind+"_v1")
        registry_check(a,folder,{"schema":"mic-dex-"+kind+"-v1","source":"SYNTHETIC",
            "pools":d.fake_registry(),"start_day":START,
            "interval_seconds":d.STEP if kind=="bars" else d.SLOT if kind=="snapshots" else d.DAY})
        if kind=="bars":
            items=d.bar_inventory(a,folder,START)
            require({k:v[1] for k,v in items.items()}=={START:START+d.DAY,START+d.DAY:START+d.DAY+3*d.STEP},"AUDIT_DEX_BOUNDARY")
            total=0
            for day,(meta,end) in items.items():
                _,raw=a.read(folder,d.day_file(day,kind),GZIP,meta)
                total+=len(d.decode_bars(raw,day,end))
            require(total==873,"AUDIT_DEX_ROWS");counts["dex_bar_rows"]=total
        elif kind=="chain":
            total=0
            for day in (START,START+d.DAY):
                _,value=d.read_json_partition(a,folder,day,kind,d.validate_chain)
                total+=sum(len(x["values"]) for x in value)
            require(total==558,"AUDIT_CHAIN_ROWS");counts["chain_observations"]=total
        else:
            _,value=d.read_json_partition(a,folder,START,kind,d.validate_snapshots)
            require([x["slot"] for x in value]==[START,START+2*d.SLOT],"AUDIT_SNAPSHOT_GAP")
            counts["dex_snapshot_rows"]=sum(len(x["rows"]) for x in value)
            require(counts["dex_snapshot_rows"]==6,"AUDIT_SNAPSHOT_ROWS")
    folder=m.registry(a,"macro",True);total=0
    for day in (DAY,DAY+timedelta(days=1)):
        _,_,q=m.partition_read(a,folder,"macro",day)
        total+=q["observations"]
    require(total==72,"AUDIT_MACRO_ROWS");counts["macro_observations"]=total
    folder=m.registry(a,"news",True)
    _,value,q=m.partition_read(a,folder,"news",DAY)
    slot=value["polls"][0]["slot"]
    require(slot==START+86400 and [x["slot"] for x in value["polls"]]==[slot+i*m.SLOT for i in (0,2,3)]
            and q=={"versions":5,"polls":3,"source_polls":12},"AUDIT_NEWS_CONTRACT")
    counts["news_versions"]=q["versions"];counts["news_polls"]=q["polls"]
    counts["intentional_snapshot_gaps"]=1;counts["intentional_news_gaps"]=1
    return {"status":"PASS","scope":"PREVIOUS_SYNTHETIC_ACCEPTANCES_ONLY",**a.finish(),"counts":counts,
            "writes":0,"market_data_written":False,"production_schedule":"NOT_ENABLED"}

def main():
    report={"mode":"read_only_synthetic_audit","production_schedule":"NOT_ENABLED","market_data_written":False}
    try:
        with requests.Session() as session:
            store=PartitionStore(Drive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            report.update(audit(store))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__,writes=0)
        if isinstance(exc,StorageError) and len(exc.args)==1 and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc.args[0])):
            report["reason"]=exc.args[0]
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
