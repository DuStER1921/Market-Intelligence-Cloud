"""Independent private report verification against the actual dashboard parser."""
import json
import os
import re
import subprocess
from datetime import datetime,timezone
import requests
from scripts import market_context as c
from scripts.drive_storage import require,StorageError,oauth,digest,MIME_FOLDER
from scripts.partition_store import PartitionStore,SCHEMA,JSON,json_bytes
from scripts.original_macro_replay import ReadOnlyDrive
from scripts.integration_audit import fingerprint

def read_report(store):
    found=store.lookup(store.root,c.FOLDER)
    require(found is not None,"DASHBOARD_MISSING_FOLDER")
    folder=found["id"]
    private=store.drive.private(folder)
    store.verify_meta(private,store.root,c.FOLDER,MIME_FOLDER,{"mic_schema":SCHEMA,"kind":"dataset"})
    require(private["id"]==folder,"DASHBOARD_FOLDER_IDENTITY")
    def inventory():
        children=store.children(folder)
        names=[v["name"] for v in children]
        require(len(names)==2 and set(names)=={c.n.p.REGISTRY,c.NAME},"DASHBOARD_INVENTORY")
        return {v["name"]:fingerprint(v) for v in children}
    initial=inventory()
    registry,raw=store.read(folder,c.n.p.REGISTRY,JSON)
    require(raw==json_bytes(c.REG) and registry["appProperties"]==
            {"mic_schema":SCHEMA,"sha256":digest(raw),"kind":"registry"},"DASHBOARD_REGISTRY")
    meta,data=store.read(folder,c.NAME,JSON)
    report=json.loads(data)
    require(data==json_bytes(report) and report["schema"]==c.FORMAT and
            report["scope"]=="PRIVATE_RESEARCH_ONLY" and
            meta["appProperties"]=={"mic_schema":SCHEMA,"sha256":digest(data),
                                      "kind":"derived_context","state":"open"},"DASHBOARD_REPORT")
    require(c.utc(report["generated_at_utc"])<=datetime.now(timezone.utc),"DASHBOARD_FUTURE_REPORT")
    require(initial==inventory() and fingerprint(registry)==initial[c.n.p.REGISTRY]
            and fingerprint(meta)==initial[c.NAME] and
            store.lookup(store.root,c.FOLDER)["id"]==folder,"DASHBOARD_CHANGED")
    store.drive.verify_root(store.root,store.parent)
    return report,data

def verify(store,runner=subprocess.run):
    report,data=read_report(store)
    # Pass data directly through a subprocess pipe, never through workflow stdout,
    # command-line arguments, files, artifacts or environment variables.
    child=runner(["node","tests/dashboard_private_contract.mjs"],input=data,
                 stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
    require(child.returncode==0,"DASHBOARD_PARSER_REJECTED_REPORT")
    parsed=json.loads(child.stdout)
    expected={"status":"PASS","macro_features":len(report["macro"]["features"]),
              "news_entries":len(report["news"]["entries"])}
    require(parsed==expected,"DASHBOARD_CONTRACT_MISMATCH")
    return {**expected,"report_sha256":digest(data),"report_bytes":len(data),
            "writes":0,"provider_fetches":0,"public_market_values":False}

def main():
    result={"status":"FAIL"}
    try:
        with requests.Session() as session:
            store=PartitionStore(ReadOnlyDrive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                 os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
            result=verify(store)
    except Exception as exc:
        result.update(error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc)):
            result["reason"]=str(exc)
    print(json.dumps(result,indent=2,allow_nan=False))
    return 0 if result["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
