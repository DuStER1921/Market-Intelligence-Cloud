"""P4: fixed-pool DEX and chain research collector; bounded, private, no schedule."""
import argparse
import csv
from decimal import Decimal
import io
import json
import os
import re
import time
from datetime import datetime, timezone
import requests
from scripts import dex_feed_probe as d
from scripts.binance_collector import decimal_string
from scripts.drive_storage import Drive, StorageError, require, oauth
from scripts.partition_store import PartitionStore, GZIP, JSON, SCHEMA, pack, unpack, json_bytes, natural

DAY=d.DAY
STEP=d.STEP
SLOT=1800
MAX_DAYS=2
APPROVAL="PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1"
# Fixed IDs from DEX acceptance #4, not a dynamically changing ranking.
POOLS={
    "Solana":"Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE",
    "Ethereum":"0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640",
    "Base":"0x4a7af46bc8abc00048c6c7920a1488daf568366c",
}
KINDS=("bars","chain","snapshots")
METRICS=("stablecoin_nominal_usd_peg","tvl_usd","dex_volume_usd")
BAR_HEADER=("chain","pool","open_utc_s","open","high","low","close","volume_usd","observed_utc_s")
REGISTRY="registry.json"

def day_file(day,kind):
    require(type(day) is int and day>=0 and day%DAY==0,"INVALID_DAY")
    return datetime.fromtimestamp(day,timezone.utc).strftime("%Y-%m-%d")+(".csv.gz" if kind=="bars" else ".json.gz")

def cutoff(now):
    return (now-120)//STEP*STEP

def amount(v,positive=False):
    d.num(v,positive=positive)
    return decimal_string(v)

def pool_registry(gecko):
    result={}
    for chain,(network,_) in d.NETWORKS.items():
        pool=POOLS[chain]
        body=gecko.get(d.GECKO+"/networks/"+network+"/pools/"+pool)["data"]
        a=body["attributes"];rel=body["relationships"]
        require(d.pool_id(a["address"],network)==pool,"POOL_IDENTITY")
        base=d.token_id(rel["base_token"]["data"]["id"],network)
        quote=d.token_id(rel["quote_token"]["data"]["id"],network)
        require(base!=quote,"POOL_TOKEN_IDENTITY")
        result[chain]={"pool":pool,"base":base,"quote":quote}
    return result

def fake_registry():
    return {chain:{"pool":pool,"base":("1"*32 if chain=="Solana" else "0x"+"1"*40),
                  "quote":("2"*32 if chain=="Solana" else "0x"+"2"*40)}
            for chain,pool in POOLS.items()}

def check_registry(reg):
    require(isinstance(reg,dict) and set(reg)==set(POOLS),"POOL_REGISTRY_COVERAGE")
    for chain,(network,_) in d.NETWORKS.items():
        row=reg[chain]
        require(set(row)=={"pool","base","quote"} and row["pool"]==POOLS[chain]
            and d.pool_id(row["pool"],network)==row["pool"]
            and d.address(row["base"],network)==row["base"] and d.address(row["quote"],network)==row["quote"]
            and row["base"]!=row["quote"],"POOL_REGISTRY_IDENTITY")
    return reg

def registry(store,folder,kind,initial,pools,source):
    value={"schema":"mic-dex-"+kind+"-v1","source":source,"pools":check_registry(pools),
           "start_day":initial,"interval_seconds":STEP if kind=="bars" else SLOT if kind=="snapshots" else DAY}
    meta=store.lookup(folder,REGISTRY)
    if meta:
        _,raw=store.read(folder,REGISTRY,JSON,meta)
        old=json.loads(raw)
        start=old.get("start_day")
        require(type(start) is int and start>=0 and start%DAY==0,"REGISTRY_START")
        value["start_day"]=start
        require(old==value,"DEX_REGISTRY_MISMATCH")
    else:
        require(not store.children(folder),"MISSING_REGISTRY_WITH_DATA")
        store.write(folder,REGISTRY,JSON,json_bytes(value),{"kind":"registry"})
    return value["start_day"]

def normalize_bars(chain,body,start,end,observed):
    require(start<end and start%STEP==end%STEP==0 and end-start<=DAY and observed>=end,"DEX_BAR_WINDOW")
    rows=body["data"]["attributes"]["ohlcv_list"]
    require(isinstance(rows,list) and len(rows)==(end-start)//STEP,"DEX_BAR_COUNT")
    result=[]
    for row in rows:
        require(isinstance(row,list) and len(row)==6,"DEX_BAR_SCHEMA")
        t=d.epoch(row[0]);vals=[amount(v,i<4) for i,v in enumerate(row[1:])]
        o,h,l,c=map(Decimal,vals[:4])
        require(h>=max(o,l,c) and l<=min(o,h,c),"DEX_BAR_GEOMETRY")
        result.append((chain,POOLS[chain],str(t),*vals,str(observed)))
    result.sort(key=lambda r:int(r[2]))
    require([int(r[2]) for r in result]==list(range(start,end,STEP)),"DEX_BAR_GRID")
    return result

def validate_bars(rows,start,end):
    count=(end-start)//STEP
    require(start<end and start%STEP==end%STEP==0 and len(rows)==len(POOLS)*count,"DEX_PARTITION_COUNT")
    for i,chain in enumerate(POOLS):
        group=rows[i*count:(i+1)*count]
        for j,r in enumerate(group):
            require(len(r)==len(BAR_HEADER) and r[:3]==(chain,POOLS[chain],str(start+j*STEP)),"DEX_PARTITION_IDENTITY")
            rebuilt=normalize_bars(chain,{"data":{"attributes":{"ohlcv_list":[[int(r[2]),*r[3:8]]]}}},
                                   int(r[2]),int(r[2])+STEP,int(r[8]))[0]
            require(r==rebuilt,"DEX_NONCANONICAL_BAR")

def encode_bars(rows):
    out=io.StringIO(newline="")
    writer=csv.writer(out,lineterminator="\n");writer.writerow(BAR_HEADER);writer.writerows(rows)
    return out.getvalue().encode("ascii")

def decode_bars(data,start,end):
    raw=unpack(data);reader=csv.reader(io.StringIO(raw.decode("ascii"),newline=""))
    require(tuple(next(reader,()))==BAR_HEADER,"DEX_BAR_HEADER")
    rows=[tuple(r) for r in reader];validate_bars(rows,start,end)
    require(encode_bars(rows)==raw,"DEX_BAR_CSV")
    return rows

def bar_props(day,end):
    return {"kind":"dex_bars","start":str(day),"end":str(end),"rows":str(len(POOLS)*((end-day)//STEP)),
            "state":"sealed" if end==day+DAY else "open"}

def bar_inventory(store,folder,start):
    items={};reg=0
    for m in store.children(folder):
        if m.get("name")==REGISTRY:
            reg+=1;continue
        props=m.get("appProperties",{})
        day=natural(props.get("start"));end=natural(props.get("end"))
        require(day>=start and day%DAY==0 and day<end<=day+DAY and end%STEP==0
                and day not in items and m.get("name")==day_file(day,"bars"),"DEX_PARTITION_IDENTITY")
        require(re.fullmatch(r"[a-f0-9]{64}",props.get("sha256","")) and
                props=={"mic_schema":SCHEMA,"sha256":props["sha256"],**bar_props(day,end)},"DEX_PARTITION_PROPERTIES")
        store.verify_meta(m,folder,day_file(day,"bars"),GZIP)
        items[day]=(m,end)
    days=sorted(items)
    require(reg==1 and days==[start+i*DAY for i in range(len(days))],"DEX_HISTORICAL_GAP")
    require(all(items[day][1]==day+DAY for day in days[:-1]),"DEX_UNSEALED_HISTORY")
    return items

def merge_bars(old,new,day,old_end,new_end,fetch_start):
    a=(old_end-day)//STEP;b=(new_end-fetch_start)//STEP;overlap=(old_end-fetch_start)//STEP
    require(0<=overlap<=min(a,b),"DEX_OVERLAP")
    result=[]
    for i,_ in enumerate(POOLS):
        x=old[i*a:(i+1)*a];y=new[i*b:(i+1)*b]
        if overlap:
            require([r[:-1] for r in x[-overlap:]]==[r[:-1] for r in y[:overlap]],"DEX_PROVIDER_REVISION")
        result.extend(x+y[overlap:])
    validate_bars(result,day,new_end)
    return result

def collect_bars(store,folder,start,end,fetch):
    require(end%STEP==0 and end>=start,"DEX_CUTOFF")
    items=bar_inventory(store,folder,start)
    day=max(items) if items else start
    previous=None;old=[];old_end=day
    if items:
        meta,old_end=items[day]
        previous,data=store.read(folder,day_file(day,"bars"),GZIP,meta)
        require(previous["appProperties"]==meta["appProperties"],"DEX_PARTITION_CHANGED")
        old=decode_bars(data,day,old_end)
        require(end>=old_end,"DEX_CUTOFF_REGRESSION")
    if old_end==day+DAY:
        day=old_end;old=[];previous=None
    result={"created":0,"updated":0,"unchanged":0,"new_rows":0,"processed_days":0}
    while old_end<end and result["processed_days"]<MAX_DAYS:
        target=min(day+DAY,end);fetch_start=max(day,old_end-2*STEP)
        fresh=fetch(fetch_start,target);validate_bars(fresh,fetch_start,target)
        merged=merge_bars(old,fresh,day,old_end,target,fetch_start)
        outcome=store.write(folder,day_file(day,"bars"),GZIP,pack(encode_bars(merged)),bar_props(day,target),previous)
        result[outcome]+=1;result["new_rows"]+=len(POOLS)*((target-old_end)//STEP);result["processed_days"]+=1
        old_end=target;day=target;old=[];previous=None
    return {**result,"durable_end":old_end,"backlog_bars_per_pool":(end-old_end)//STEP,
            "status":"PASS" if old_end==end else "CATCHUP_REQUIRED"}

def grid_diagnostics(body,start,end):
    # Report only timestamp coverage, never prices, volumes or response bodies.
    rows=body["data"]["attributes"]["ohlcv_list"]
    require(isinstance(rows,list),"DEX_BAR_SCHEMA")
    stamps=[]
    for row in rows:
        require(isinstance(row,list) and len(row)==6,"DEX_BAR_SCHEMA")
        stamps.append(d.epoch(row[0]))
    expected=set(range(start,end,STEP))
    actual=set(stamps)
    return {"expected":len(expected),"received":len(stamps),
            "missing":len(expected-actual),"unexpected":len(actual-expected),
            "duplicates":len(stamps)-len(actual),
            "off_grid":sum(t%STEP!=0 for t in stamps),
            "before_start":sum(t<start for t in stamps),
            "at_or_after_end":sum(t>=end for t in stamps),
            "expected_first":start,"expected_last":end-STEP,
            "actual_first":min(stamps) if stamps else None,
            "actual_last":max(stamps) if stamps else None}

def fetch_bars(gecko,start,end,diagnostics=None):
    result=[]
    for chain,(network,_) in d.NETWORKS.items():
        if diagnostics is not None:
            diagnostics[chain]={"status":"REQUESTED"}
        body=gecko.get(d.GECKO+"/networks/"+network+"/pools/"+POOLS[chain]+"/ohlcv/minute",
                        {"aggregate":5,"limit":(end-start)//STEP,"before_timestamp":end-1,"currency":"usd",
                         "token":"base","include_empty_intervals":"true"})
        if diagnostics is not None:
            diagnostics[chain].update(grid_diagnostics(body,start,end))
        normalized=normalize_bars(chain,body,start,end,int(time.time()))
        if diagnostics is not None:
            diagnostics[chain].update(status="PASS",zero_reported_volume=sum(r[7]=="0" for r in normalized))
        result.extend(normalized)
    return result

def fake_bars(start,end):
    return [r for chain in POOLS for r in normalize_bars(chain,{"data":{"attributes":{"ohlcv_list":
        [[t,10,12,9,11,100] for t in range(start,end,STEP)]}}},start,end,end)]

def chain_series(rows,kind,now):
    today=now//DAY*DAY;last=today-2*DAY
    expected=list(range(last-(d.HISTORY-1)*DAY,last+DAY,DAY));out={}
    for row in rows:
        if kind=="dex_volume_usd":
            t,value=row
        else:
            t=row["date"];value=row["totalCirculating"]["peggedUSD"] if kind==METRICS[0] else row["tvl"]
        t=d.epoch(t)
        if t<expected[0] or t>last:
            continue
        require(t in expected and t not in out,"CHAIN_DAILY_GRID")
        out[t]=amount(value)
    require(set(out)==set(expected),"CHAIN_DAILY_GAP")
    return [[t,out[t]] for t in expected]

def chain_fetch(session,now):
    result=[]
    for chain in POOLS:
        endpoints=((d.LLAMA_STABLE+"/stablecoincharts/"+chain,None),
                   (d.LLAMA+"/v2/historicalChainTvl/"+chain,None),
                   (d.LLAMA+"/overview/dexs/"+chain.lower(),{"excludeTotalDataChart":"false","excludeTotalDataChartBreakdown":"true"}))
        for kind,(url,params) in zip(METRICS,endpoints):
            body=d.get(session,url,params)
            rows=body["totalDataChart"] if kind==METRICS[2] else body
            result.append({"chain":chain,"metric":kind,"observed":int(time.time()),"values":chain_series(rows,kind,now)})
    return result

def validate_chain(rows,day):
    require(isinstance(rows,list) and len(rows)==9,"CHAIN_SERIES_COUNT")
    last=day-2*DAY;expected=list(range(last-(d.HISTORY-1)*DAY,last+DAY,DAY))
    for r,(chain,metric) in zip(rows,((c,m) for c in POOLS for m in METRICS)):
        require(set(r)=={"chain","metric","observed","values"} and r["chain"]==chain and r["metric"]==metric
                and type(r["observed"]) is int and day<=r["observed"]<day+DAY,"CHAIN_VINTAGE_IDENTITY")
        require([x[0] for x in r["values"]]==expected and all(type(x[0]) is int and len(x)==2 and amount(x[1])==x[1] for x in r["values"]),"CHAIN_VINTAGE_GRID")

def snapshot_row(body,chain,reg,observed):
    network,dex_chain=d.NETWORKS[chain];p=reg[chain]
    quality=d.pair_quality(body,network,dex_chain,p["pool"],p["base"],p["quote"])
    pair=next(x for x in body["pairs"] if x["chainId"]==dex_chain and d.pool_id(x["pairAddress"],network)==p["pool"])
    return {"chain":chain,"pool":p["pool"],"observed":observed,"price_usd":amount(pair["priceUsd"],True),
            "liquidity_usd":amount(pair["liquidity"]["usd"],True),
            "orientation":"same" if quality["same_orientation"] else "reversed",
            "windows":{w:{"volume_usd":amount(pair["volume"][w]),"buys":d.count(pair["txns"][w]["buys"]),
                          "sells":d.count(pair["txns"][w]["sells"])} for w in ("m5","h1","h24")}}

def snapshot_fetch(session,reg):
    return [snapshot_row(d.get(session,d.DEX+"/latest/dex/pairs/"+dex_chain+"/"+POOLS[chain]),
                         chain,reg,int(time.time())) for chain,(_,dex_chain) in d.NETWORKS.items()]

def validate_snapshots(slots,day):
    require(isinstance(slots,list) and 0<len(slots)<=48,"SNAPSHOT_COUNT")
    previous=day-SLOT
    for batch in slots:
        slot=batch["slot"];rows=batch["rows"]
        require(set(batch)=={"slot","rows"} and type(slot) is int and day<=slot<day+DAY and slot%SLOT==0
                and slot>previous and len(rows)==len(POOLS),"SNAPSHOT_SLOT_IDENTITY")
        previous=slot
        for r,chain in zip(rows,POOLS):
            require(set(r)=={"chain","pool","observed","price_usd","liquidity_usd","orientation","windows"}
                    and r["chain"]==chain and r["pool"]==POOLS[chain] and type(r["observed"]) is int
                    and slot<=r["observed"]<slot+SLOT,"SNAPSHOT_IDENTITY")
            require(amount(r["price_usd"],True)==r["price_usd"] and amount(r["liquidity_usd"],True)==r["liquidity_usd"]
                    and r["orientation"] in ("same","reversed") and set(r["windows"])=={"m5","h1","h24"},"SNAPSHOT_VALUES")
            for w in r["windows"].values():
                require(set(w)=={"volume_usd","buys","sells"} and amount(w["volume_usd"])==w["volume_usd"],"SNAPSHOT_WINDOW")
                d.count(w["buys"]);d.count(w["sells"])

def read_json_partition(store,folder,day,kind,validate):
    name=day_file(day,kind);meta=store.lookup(folder,name)
    if meta is None:
        return None,None
    verified,data=store.read(folder,name,GZIP,meta)
    value=json.loads(unpack(data))
    validate(value,day)
    props={"kind":"dex_"+kind,"day":str(day),"rows":str(len(value)),
           "state":"sealed" if kind=="chain" else "open"}
    require(verified["appProperties"]=={"mic_schema":SCHEMA,"sha256":verified["appProperties"]["sha256"],**props}
            and json_bytes(value)==unpack(data),"DEX_JSON_PARTITION_PROPERTIES")
    return verified,value

def collect_chain(store,folder,now,fetch):
    day=now//DAY*DAY
    meta,old=read_json_partition(store,folder,day,"chain",validate_chain)
    if meta:
        return {"status":"PASS","outcome":"unchanged","observations":279}
    rows=fetch(now);validate_chain(rows,day)
    result=store.write(folder,day_file(day,"chain"),GZIP,pack(json_bytes(rows)),
                       {"kind":"dex_chain","day":str(day),"rows":str(len(rows)),"state":"sealed"})
    return {"status":"PASS","outcome":result,"observations":279}

def collect_snapshots(store,folder,now,fetch):
    day=now//DAY*DAY;slot=now//SLOT*SLOT
    meta,old=read_json_partition(store,folder,day,"snapshots",validate_snapshots)
    batches=old or []
    if batches and batches[-1]["slot"]==slot:
        return {"status":"PASS","outcome":"unchanged","slots":len(batches),
                "missing_slots_since_midnight":(slot-day)//SLOT+1-len(batches),"backfill":"NOT_POSSIBLE"}
    require(not batches or batches[-1]["slot"]<slot,"SNAPSHOT_CLOCK_REGRESSION")
    rows=fetch()
    merged=batches+[{"slot":slot,"rows":rows}];validate_snapshots(merged,day)
    result=store.write(folder,day_file(day,"snapshots"),GZIP,pack(json_bytes(merged)),
                       {"kind":"dex_snapshots","day":str(day),"rows":str(len(merged)),"state":"open"},meta)
    return {"status":"PASS","outcome":result,"slots":len(merged),
            "missing_slots_since_midnight":(slot-day)//SLOT+1-len(merged),"backfill":"NOT_POSSIBLE"}

def fake_chain(now):
    day=now//DAY*DAY;last=day-2*DAY
    return [{"chain":c,"metric":m,"observed":now,"values":[[t,"100"] for t in range(last-30*DAY,last+DAY,DAY)]}
            for c in POOLS for m in METRICS]

def fake_snapshots(now):
    return [{"chain":c,"pool":p,"observed":now,"price_usd":"10","liquidity_usd":"100000","orientation":"same",
             "windows":{w:{"volume_usd":"100","buys":10,"sells":5} for w in ("m5","h1","h24")}}
            for c,p in POOLS.items()]

def synthetic(store):
    start=1577836800;reg=fake_registry();folders={}
    for kind in KINDS:
        folders[kind]=store.folder(store.root,"p4_synthetic_"+kind+"_v1")
        require(registry(store,folders[kind],kind,start,reg,"SYNTHETIC")==start,"SYNTHETIC_START")
    folder=folders["bars"];final=start+DAY+3*STEP
    items=bar_inventory(store,folder,start)
    if not items:
        collect_bars(store,folder,start,start+3*STEP,fake_bars)
    items=bar_inventory(store,folder,start)
    if max(x[1] for x in items.values())<start+6*STEP:
        collect_bars(store,folder,start,start+6*STEP,fake_bars)
    require(collect_bars(store,folder,start,final,fake_bars)["status"]=="PASS","SYNTHETIC_BAR_CATCHUP")
    require(collect_bars(store,folder,start,final,fake_bars)["new_rows"]==0,"SYNTHETIC_BAR_REPLAY")
    items=bar_inventory(store,folder,start);total=0
    for day,(meta,end) in items.items():
        _,data=store.read(folder,day_file(day,"bars"),GZIP,meta);total+=len(decode_bars(data,day,end))
    require(total==873 and len(items)==2,"SYNTHETIC_BAR_ROWS")
    for now in (start+60,start+DAY+60):
        collect_chain(store,folders["chain"],now,fake_chain)
        require(collect_chain(store,folders["chain"],now,fake_chain)["outcome"]=="unchanged","CHAIN_REPLAY")
    # A missed slot remains absent; never fabricate a historical snapshot.
    for now in (start+60,start+2*SLOT+60):
        _,old=read_json_partition(store,folders["snapshots"],start,"snapshots",validate_snapshots)
        if not old or old[-1]["slot"]<=now//SLOT*SLOT:
            collect_snapshots(store,folders["snapshots"],now,lambda:fake_snapshots(now))
    last=start+2*SLOT+60
    require(collect_snapshots(store,folders["snapshots"],last,lambda:fake_snapshots(last))["outcome"]=="unchanged","SNAPSHOT_REPLAY")
    _,batches=read_json_partition(store,folders["snapshots"],start,"snapshots",validate_snapshots)
    require([b["slot"] for b in batches]==[start,start+2*SLOT],"SYNTHETIC_SNAPSHOT_GAP")
    return {"status":"PASS","bar_rows":total,"bar_partitions":2,"chain_observations":558,
            "snapshot_rows":6,"snapshot_missing_slots":1,"replay_new_rows":0,"privacy":"PASS","integrity":"PASS","market_data_written":False}

def market_probe(session,diagnostics=None):
    gecko=d.GeckoClient(session);now=int(time.time());end=cutoff(now)
    pools=pool_registry(gecko)
    rows=fetch_bars(gecko,end-DAY,end,diagnostics);validate_bars(rows,end-DAY,end)
    snap_now=int(time.time());snap=snapshot_fetch(session,pools)
    slot=snap_now//SLOT*SLOT;validate_snapshots([{"slot":slot,"rows":snap}],slot//DAY*DAY)
    chain_now=int(time.time());chain=chain_fetch(session,chain_now);validate_chain(chain,chain_now//DAY*DAY)
    require(0<=int(time.time())-end<=900,"DEX_STALE_CUTOFF")
    return {"status":"PASS","pool_count":3,"pool_registry":pools,"bar_rows":len(rows),"chain_observations":279,
            "snapshot_rows":len(snap),"gecko":gecko.diagnostics(),"market_data_written":False}

def main():
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=("synthetic","market_probe","collect"))
    args=parser.parse_args();report={"mode":args.mode,"production_schedule":"NOT_ENABLED"}
    try:
        if args.mode=="market_probe":
            with requests.Session() as session:
                report["bar_grid"]={}
                report.update(market_probe(session,report["bar_grid"]))
        else:
            if args.mode=="collect":
                require(os.environ.get("MIC_DEX_RESEARCH_APPROVAL")==APPROVAL,"PROVIDER_RIGHTS_NOT_CONFIRMED")
            with requests.Session() as storage:
                store=PartitionStore(Drive(storage,oauth(storage)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
                store.check_budget(0)
                if args.mode=="synthetic":
                    report.update(synthetic(store))
                else:
                    with requests.Session() as market:
                        gecko=d.GeckoClient(market)
                        pools=pool_registry(gecko)
                        now=int(time.time());end=cutoff(now);folders={};starts={}
                        for kind in KINDS:
                            folders[kind]=store.folder(store.root,"dex_"+kind+"_v1")
                            initial=(end//DAY if kind=="bars" else now//DAY)*DAY
                            source="PUBLIC_DEX_APIS_PROVIDER_EMPTY_INTERVALS" if kind=="bars" else "PUBLIC_DEX_APIS"
                            starts[kind]=registry(store,folders[kind],kind,initial,pools,source)
                        bars=collect_bars(store,folders["bars"],starts["bars"],end,lambda a,b:fetch_bars(gecko,a,b))
                        now=int(time.time());chain=collect_chain(store,folders["chain"],now,lambda t:chain_fetch(market,t))
                        now=int(time.time());snap=collect_snapshots(store,folders["snapshots"],now,lambda:snapshot_fetch(market,pools))
                        report.update(status=bars["status"],bars=bars,chain=chain,snapshots=snap,gecko=gecko.diagnostics(),
                                      market_data_written=bool(bars["new_rows"] or chain["outcome"]!="unchanged" or snap["outcome"]!="unchanged"))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__,write_outcome="UNKNOWN_IF_STARTED")
        if isinstance(exc,StorageError) and len(exc.args)==1 and re.fullmatch(r"[A-Z0-9_]{1,100}",str(exc.args[0])):
            report["reason"]=exc.args[0]
        if isinstance(exc,requests.HTTPError) and exc.response is not None:
            report["http_status"]=exc.response.status_code
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 2 if report["status"]=="CATCHUP_REQUIRED" else 1

if __name__=="__main__":
    raise SystemExit(main())
