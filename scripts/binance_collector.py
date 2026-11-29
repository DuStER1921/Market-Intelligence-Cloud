"""P2: Binance Spot closed 5m research collector. No trading or scheduled execution."""
import argparse
import csv
from datetime import datetime, timezone
import io
import json
import os
import time
import requests
from scripts.cloud_feed_probe import CRYPTO, STEP, crypto_grid, integer, number, public_get
from scripts.drive_storage import Drive, StorageError, require, oauth, valid_id
from scripts.partition_store import PartitionStore, GZIP, JSON, SCHEMA, pack, unpack, json_bytes, natural

DAY=86_400_000
SYMBOLS=tuple(s+"USDT" for s in CRYPTO)
HEADER=("symbol","open_ms","close_ms","open","high","low","close","base_volume","quote_volume",
        "trade_count","taker_buy_base","taker_buy_quote","observed_at_ms")
OVERLAP=2
MAX_DAYS=3
REAL_FOLDER="binance_spot_5m_v1"
SYNTH_FOLDER="p1_p2_synthetic_v1"
REGISTRY="registry.json"
APPROVAL="PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1"

def day_name(day):
    require(type(day) is int and day>=0 and day%DAY==0,"INVALID_UTC_DAY")
    return datetime.fromtimestamp(day/1000,tz=timezone.utc).strftime("%Y-%m-%d")+".csv.gz"

def decimal_string(value):
    d=number(value)
    require(len(d.as_tuple().digits)<=40 and -30<=d.as_tuple().exponent<=30,"NUMERIC_RANGE")
    if not d:
        return "0"
    text=format(d,"f")
    return text.rstrip("0").rstrip(".") if "." in text else text

def normalize(symbol,rows,start,end,observed):
    require(start<end and start%STEP==end%STEP==0 and type(observed) is int and observed>=end,"INVALID_FETCH_WINDOW")
    crypto_grid(rows,end,(end-start)//STEP)
    return [(symbol,str(r[0]),str(r[6]),*(decimal_string(r[i]) for i in (1,2,3,4,5,7)),
             str(r[8]),decimal_string(r[9]),decimal_string(r[10]),str(observed)) for r in rows]

def encode(rows):
    out=io.StringIO(newline="")
    writer=csv.writer(out,lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    return out.getvalue().encode("ascii")

def validate_rows(rows,symbols,start,end):
    count=(end-start)//STEP
    require(start<end and start%STEP==end%STEP==0 and len(rows)==len(symbols)*count,"PARTITION_ROW_COUNT")
    for i,symbol in enumerate(symbols):
        group=rows[i*count:(i+1)*count]
        for r in group:
            require(len(r)==len(HEADER) and r[0]==symbol,"PARTITION_SYMBOL_MISMATCH")
        raw=[[int(r[1]),r[3],r[4],r[5],r[6],r[7],int(r[2]),r[8],int(r[9]),r[10],r[11],"0"] for r in group]
        crypto_grid(raw,end,count)
        for r,bar in zip(group,raw):
            canonical=normalize(symbol,[bar],bar[0],bar[0]+STEP,int(r[12]))[0]
            require(tuple(r)==canonical,"NONCANONICAL_OR_INVALID_ROW")

def decode(data,symbols,start,end):
    raw=unpack(data)
    reader=csv.reader(io.StringIO(raw.decode("ascii"),newline=""))
    require(tuple(next(reader,()))==HEADER,"PARTITION_HEADER_MISMATCH")
    rows=[tuple(r) for r in reader]
    validate_rows(rows,symbols,start,end)
    require(encode(rows)==raw,"NONCANONICAL_CSV")
    return rows

def registry_value(symbols,start,source):
    return {"schema":"mic-binance-spot-5m-v1","source":source,"interval_ms":STEP,
            "symbols":list(symbols),"start_ms":start,"timestamp":"UTC epoch milliseconds",
            "columns":list(HEADER),"observed_at":"first successful retrieval, not exchange publication time"}

def registry(store,folder,symbols,initial,source):
    meta=store.lookup(folder,REGISTRY)
    if meta is None:
        require(not store.children(folder),"MISSING_REGISTRY_WITH_EXISTING_DATA")
        value=registry_value(symbols,initial,source)
        store.write(folder,REGISTRY,JSON,json_bytes(value),{"kind":"registry"})
    else:
        _,data=store.read(folder,REGISTRY,JSON,meta)
        value=json.loads(data)
    start=value.get("start_ms")
    require(type(start) is int and start>=0 and start%DAY==0 and value==registry_value(symbols,start,source),"REGISTRY_MISMATCH")
    return start

def inventory(store,folder,start,symbols):
    result={}
    registry_count=0
    for meta in store.children(folder):
        name=meta.get("name")
        if name==REGISTRY:
            registry_count+=1
            continue
        props=meta.get("appProperties",{})
        day=natural(props.get("start"))
        end=natural(props.get("end"))
        require(day>=start and day%DAY==0 and day<end<=day+DAY and end%STEP==0
            and name==day_name(day) and day not in result,"INVALID_OR_DUPLICATE_PARTITION")
        expected=partition_props(day,end,symbols)
        import re
        require(isinstance(props.get("sha256"),str) and re.fullmatch(r"[a-f0-9]{64}",props["sha256"])
            and props=={"mic_schema":SCHEMA,"sha256":props["sha256"],**expected},"PARTITION_PROPERTIES")
        store.verify_meta(meta,folder,name,GZIP)
        require(natural(meta.get("size"))>0,"EMPTY_PARTITION")
        result[day]=(meta,end)
    require(registry_count==1,"REGISTRY_COUNT")
    days=sorted(result)
    for i,day in enumerate(days):
        require(day==start+i*DAY,"HISTORICAL_PARTITION_GAP")
        if day!=days[-1]:
            require(result[day][1]==day+DAY,"UNSEALED_HISTORICAL_PARTITION")
    return result

def partition_props(day,end,symbols):
    return {"kind":"bars","start":str(day),"end":str(end),"rows":str(len(symbols)*((end-day)//STEP)),
            "state":"sealed" if end==day+DAY else "open"}

def merge_rows(previous,fresh,symbols,day,old_end,new_end,fetch_start):
    old_count=(old_end-day)//STEP
    fresh_count=(new_end-fetch_start)//STEP
    overlap=(old_end-fetch_start)//STEP
    require(0<=overlap<=old_count and overlap<=fresh_count,"INVALID_OVERLAP")
    result=[]
    for i,symbol in enumerate(symbols):
        old=previous[i*old_count:(i+1)*old_count]
        new=fresh[i*fresh_count:(i+1)*fresh_count]
        if overlap:
            # The first retrieval timestamp is preserved, even after repeat fetch/backfill.
            require([r[:-1] for r in old[-overlap:]]==[r[:-1] for r in new[:overlap]],"PROVIDER_REVISION_CONFLICT")
        result.extend(old+new[overlap:])
    validate_rows(result,symbols,day,new_end)
    return result

def collect_until(store,folder,symbols,start,cutoff,fetch):
    require(type(cutoff) is int and cutoff%STEP==0 and cutoff>=start,"INVALID_CUTOFF")
    items=inventory(store,folder,start,symbols)
    day=max(items) if items else start
    counts={"created":0,"updated":0,"unchanged":0,"new_rows":0,"partitions_processed":0}
    old_end=day
    if items:
        meta,old_end=items[day]
        verified,data=store.read(folder,day_name(day),GZIP,meta)
        old=decode(data,symbols,day,old_end)
        require(verified["appProperties"]==meta["appProperties"],"PARTITION_CHANGED_DURING_READ")
        require(cutoff>=old_end,"CUTOFF_BEHIND_DURABLE_DATA")
    else:
        old=[];verified=None
    if old_end==day+DAY:
        day=old_end;old=[];verified=None
    while day<cutoff and counts["partitions_processed"]<MAX_DAYS:
        end=min(day+DAY,cutoff)
        if end==old_end:
            counts["unchanged"]+=1
            break
        fetch_start=max(day,old_end-OVERLAP*STEP)
        fresh=fetch(symbols,fetch_start,end)
        validate_rows(fresh,symbols,fetch_start,end)
        merged=merge_rows(old,fresh,symbols,day,old_end,end,fetch_start)
        result=store.write(folder,day_name(day),GZIP,pack(encode(merged)),
                           partition_props(day,end,symbols),verified)
        counts[result]+=1
        counts["new_rows"]+=len(symbols)*((end-old_end)//STEP)
        counts["partitions_processed"]+=1
        old_end=end
        day=end;old=[];verified=None
    # The durable partition itself is the checkpoint; never advance a separate cursor.
    return {**counts,"durable_end_ms":old_end,"cutoff_ms":cutoff,
            "backlog_bars_per_symbol":(cutoff-old_end)//STEP,
            "status":"PASS" if old_end==cutoff else "CATCHUP_REQUIRED"}

def server_cutoff(session):
    server=integer(public_get(session,"/api/v3/time")["serverTime"])
    require(abs(server-int(time.time()*1000))<=10_000,"CLOCK_SKEW")
    return ((server-2000)//STEP)*STEP

def binance_fetch(session,symbols,start,end):
    require(0<end-start<=DAY and start%STEP==end%STEP==0,"FETCH_WINDOW_CAP")
    result=[]
    for symbol in symbols:
        rows=public_get(session,"/api/v3/klines",{"symbol":symbol,"interval":"5m","startTime":start,
                         "endTime":end-1,"limit":(end-start)//STEP})
        result.extend(normalize(symbol,rows,start,end,int(time.time()*1000)))
    return result

def synthetic_fetch(symbols,start,end):
    return [r for symbol in symbols for r in normalize(symbol,
        [[t,"10","12","9","11","100",t+STEP-1,"1100",10,"40","440","0"]
          for t in range(start,end,STEP)],start,end,end)]

def synthetic_acceptance(store):
    symbols=SYMBOLS
    start=1_577_836_800_000 # 2020-01-01 UTC; wholly synthetic, separate from real data
    folder=store.folder(store.root,SYNTH_FOLDER)
    require(registry(store,folder,symbols,start,"SYNTHETIC")==start,"SYNTHETIC_START")
    final=start+DAY+3*STEP
    prior=inventory(store,folder,start,symbols)
    if not prior:
        first=collect_until(store,folder,symbols,start,start+3*STEP,synthetic_fetch)
        require(first["created"]==1,"SYNTHETIC_CREATE_FAIL")
    prior=inventory(store,folder,start,symbols)
    if max(x[1] for x in prior.values())<start+6*STEP:
        second=collect_until(store,folder,symbols,start,start+6*STEP,synthetic_fetch)
        require(second["updated"]==1,"SYNTHETIC_APPEND_FAIL")
    result=collect_until(store,folder,symbols,start,final,synthetic_fetch)
    require(result["status"]=="PASS","SYNTHETIC_CATCHUP_FAIL")
    again=collect_until(store,folder,symbols,start,final,synthetic_fetch)
    require(again["status"]=="PASS" and again["created"]==again["updated"]==again["new_rows"]==0,"SYNTHETIC_REPLAY_FAIL")
    parts=inventory(store,folder,start,symbols)
    require(len(parts)==2,"SYNTHETIC_PARTITION_COUNT")
    for day,(meta,end) in parts.items():
        _,data=store.read(folder,day_name(day),GZIP,meta)
        decode(data,symbols,day,end)
    return {"status":"PASS","mode":"synthetic","partition_count":2,"rows":len(symbols)*291,
            "replay_new_rows":0,"privacy":"PASS","integrity":"PASS","market_data_written":False}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("synthetic","market_probe","collect"))
    args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED"}
    try:
        if args.mode=="market_probe":
            with requests.Session() as market:
                cutoff=server_cutoff(market)
                rows=binance_fetch(market,SYMBOLS,cutoff-12*STEP,cutoff)
                validate_rows(rows,SYMBOLS,cutoff-12*STEP,cutoff)
                require(0<=int(time.time()*1000)-cutoff<=420_000,"STALE_MARKET_PROBE")
            report.update(status="PASS",symbols=len(SYMBOLS),rows=len(rows),market_data_written=False)
        else:
            if args.mode=="collect":
                require(os.environ.get("MIC_BINANCE_RESEARCH_APPROVAL")==APPROVAL,"PROVIDER_RIGHTS_NOT_CONFIRMED")
            with requests.Session() as storage:
                store=PartitionStore(Drive(storage,oauth(storage)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                     os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
                store.check_budget(0)
                if args.mode=="synthetic":
                    report.update(synthetic_acceptance(store))
                else:
                    with requests.Session() as market:
                        cutoff=server_cutoff(market)
                        folder=store.folder(store.root,REAL_FOLDER)
                        start=registry(store,folder,SYMBOLS,(cutoff//DAY-1)*DAY,"BINANCE_SPOT_PUBLIC_REST")
                        result=collect_until(store,folder,SYMBOLS,start,cutoff,
                                             lambda symbols,a,b:binance_fetch(market,symbols,a,b))
                        report.update(result,market_data_written=bool(result["created"] or result["updated"]),
                                      cutoff_age_seconds=(int(time.time()*1000)-cutoff)/1000)
    except Exception as exc:
        # Do not print provider bodies, credentials, private IDs, raw prices or tracebacks.
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,StorageError) and len(exc.args)==1 and isinstance(exc.args[0],str):
            import re
            if re.fullmatch(r"[A-Z0-9_]{1,100}",exc.args[0]):
                report["reason"]=exc.args[0]
        if isinstance(exc,requests.HTTPError) and exc.response is not None:
            report["http_status"]=exc.response.status_code
        report["write_outcome"]="UNKNOWN_IF_STARTED"
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 2 if report["status"]=="CATCHUP_REQUIRED" else 1

if __name__=="__main__":
    raise SystemExit(main())
