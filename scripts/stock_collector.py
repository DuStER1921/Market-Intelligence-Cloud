"""P3: delayed Alpaca SIP research collector. No orders or automatic schedule."""
import argparse
import csv
import io
import json
import os
import re
from datetime import date, timedelta
import exchange_calendars as xcals
import pandas as pd
import requests
from scripts import alpaca_feed as alpaca
from scripts.cloud_feed_probe import STOCK
from scripts.binance_collector import decimal_string
from scripts.drive_storage import Drive, StorageError, require, oauth, digest
from scripts.partition_store import PartitionStore, GZIP, JSON, SCHEMA, pack, unpack, json_bytes, natural

INTRADAY=tuple(STOCK)
DAILY=INTRADAY+tuple("QQQ DIA IWM RSP KBE KRE SMH SOXX HYG LQD TLT IEF SHY GLD SLV".split())
STEP=pd.Timedelta(minutes=5)
DELAY=pd.Timedelta(minutes=17)
MAX_SESSIONS=3
NY="America/New_York"
REGISTRY="registry.json"
APPROVAL="PRIVATE_RESEARCH_RIGHTS_CONFIRMED_V1"
HEADER=("symbol","session","bar_open_utc","open","high","low","close","volume",
        "vwap","trade_count","adjusted_close_snapshot","observed_at_utc")

def utc(value):
    t=pd.Timestamp(value)
    require(not pd.isna(t) and t.tzinfo is not None,"INVALID_TIME")
    return t.tz_convert("UTC")

def iso(value):
    return utc(value).isoformat()

def calendar(now):
    return xcals.get_calendar("XNYS",start="2019-01-01",
        end=str(utc(now).date()+timedelta(days=14)))

def session_name(session):
    return pd.Timestamp(session).date().isoformat()

def session_file(session):
    return session_name(session)+".csv.gz"

def grid(cal,session,kind,now):
    now=utc(now)
    op,cl=cal.session_open(session),cal.session_close(session)
    if kind=="daily":
        # Wait until the next NY calendar date, not merely the close.
        if now.tz_convert(NY).date()<=pd.Timestamp(session).date():
            return pd.DatetimeIndex([],tz="UTC"),False
        return pd.DatetimeIndex([pd.Timestamp(session_name(session),tz=NY).tz_convert("UTC")]),True
    require(kind=="intraday","INVALID_DATASET")
    cutoff=min((now-DELAY).floor("5min"),cl)
    if cutoff<=op:
        return pd.DatetimeIndex([],tz="UTC"),False
    return pd.date_range(op,cutoff,freq=STEP,inclusive="left"),cutoff==cl

def available_sessions(cal,kind,now,start=None):
    now=utc(now)
    today=now.tz_convert(NY).date()
    # Include current eligible partial session, and delayed closing bars after close.
    last=cal.date_to_session(str(today),direction="previous")
    if not len(grid(cal,last,kind,now)[0]):
        last=cal.previous_session(last)
    first=last if start is None else cal.date_to_session(start)
    require(first<=last,"REGISTRY_START_IN_FUTURE")
    return list(cal.sessions_in_range(first,last))

def canonical_bar(row):
    require(isinstance(row,dict),"INVALID_BAR")
    vals=[decimal_string(row[k]) for k in ("o","h","l","c","v","vw")]
    from decimal import Decimal
    o,h,l,c,v,vw=map(Decimal,vals)
    require(min(o,h,l,c,vw)>0 and l<=min(o,c)<=max(o,c)<=h
        and v>=0 and v==v.to_integral_value(),"INVALID_STOCK_OHLCV")
    n=row["n"]
    require(type(n) is int and n>=0,"INVALID_TRADE_COUNT")
    return (*vals,str(n))

def normalize(raw,adjusted,symbols,session,expected,kind,observed):
    require(len(expected)>0 and set(raw)==set(symbols),"STOCK_SYMBOL_COVERAGE")
    require((kind=="daily" and isinstance(adjusted,dict) and set(adjusted)==set(symbols))
        or (kind=="intraday" and adjusted is None),"ADJUSTMENT_SCHEMA")
    observed=utc(observed)
    require(observed>=expected[-1]+(STEP if kind=="intraday" else pd.Timedelta(0)),"OBSERVATION_BEFORE_BAR")
    out=[]
    for symbol in symbols:
        bars=raw[symbol]
        require(isinstance(bars,list) and len(bars)==len(expected),"STOCK_BAR_COUNT")
        require([utc(b["t"]) for b in bars]==list(expected),"STOCK_BAR_GRID")
        adj=""
        if kind=="daily":
            series=adjusted[symbol]
            require(isinstance(series,list) and len(series)==1 and utc(series[0]["t"])==expected[0],"ADJUSTED_BAR_GRID")
            adj=decimal_string(series[0]["c"])
            from decimal import Decimal
            require(Decimal(adj)>0,"INVALID_ADJUSTED_CLOSE")
        for b in bars:
            out.append((symbol,session_name(session),iso(b["t"]),*canonical_bar(b),adj,iso(observed)))
    return out

def encode(rows):
    out=io.StringIO(newline="")
    w=csv.writer(out,lineterminator="\n")
    w.writerow(HEADER);w.writerows(rows)
    return out.getvalue().encode("ascii")

def validate_rows(rows,symbols,session,expected,kind,cal):
    count=len(expected)
    require(count>0 and len(rows)==len(symbols)*count,"STOCK_ROW_COUNT")
    cl=cal.session_close(session)
    for i,symbol in enumerate(symbols):
        for j,r in enumerate(rows[i*count:(i+1)*count]):
            require(len(r)==len(HEADER) and r[:3]==(symbol,session_name(session),iso(expected[j])),"STOCK_ROW_IDENTITY")
            raw=dict(zip(("o","h","l","c","v","vw"),r[3:9]))
            raw["n"]=int(r[9])
            require(canonical_bar(raw)==r[3:10],"NONCANONICAL_STOCK_ROW")
            observed=utc(r[11])
            require(iso(observed)==r[11] and observed>=(expected[j]+STEP if kind=="intraday" else cl),"INVALID_OBSERVATION")
            if kind=="daily":
                from decimal import Decimal
                require(decimal_string(r[10])==r[10] and Decimal(r[10])>0,"INVALID_ADJUSTED_CLOSE")
            else:
                require(r[10]=="","UNEXPECTED_ADJUSTED_VALUE")

def decode(data,symbols,session,expected,kind,cal):
    raw=unpack(data)
    reader=csv.reader(io.StringIO(raw.decode("ascii"),newline=""))
    require(tuple(next(reader,()))==HEADER,"STOCK_HEADER")
    rows=[tuple(r) for r in reader]
    validate_rows(rows,symbols,session,expected,kind,cal)
    require(encode(rows)==raw,"NONCANONICAL_STOCK_CSV")
    return rows

def symbols_for(kind):
    require(kind in ("intraday","daily"),"INVALID_DATASET")
    return INTRADAY if kind=="intraday" else DAILY

def registry_value(kind,start,source):
    return {"schema":"mic-stock-session-v1","kind":kind,"source":source,"calendar":"XNYS",
            "symbols":list(symbols_for(kind)),"start_session":start,"columns":list(HEADER),
            "adjustment":"raw + observed adjusted close snapshot" if kind=="daily" else "raw",
            "delay_minutes":17 if kind=="intraday" else None}

def registry(store,folder,kind,initial,source,cal):
    m=store.lookup(folder,REGISTRY)
    if m is None:
        require(not store.children(folder),"MISSING_REGISTRY_WITH_DATA")
        value=registry_value(kind,initial,source)
        store.write(folder,REGISTRY,JSON,json_bytes(value),{"kind":"registry"})
    else:
        _,data=store.read(folder,REGISTRY,JSON,m)
        value=json.loads(data)
    start=value.get("start_session")
    require(isinstance(start,str) and cal.is_session(start) and value==registry_value(kind,start,source),"STOCK_REGISTRY_MISMATCH")
    return start

def props_for(session,count,symbols,complete):
    return {"kind":"stock_bars","session":session_name(session),"bars":str(count),
            "rows":str(count*len(symbols)),"state":"sealed" if complete else "open"}

def inventory(store,folder,sessions,kind,cal):
    items={}; reg=0; symbols=symbols_for(kind)
    eligible={session_name(s):s for s in sessions}
    for m in store.children(folder):
        if m.get("name")==REGISTRY:
            reg+=1;continue
        props=m.get("appProperties",{})
        day=props.get("session")
        require(day in eligible and day not in items and m.get("name")==session_file(day),"STOCK_PARTITION_IDENTITY")
        session=eligible[day]
        count=natural(props.get("bars"))
        maximum=1 if kind=="daily" else int((cal.session_close(session)-cal.session_open(session))/STEP)
        require(0<count<=maximum and (kind!="daily" or count==1),"STOCK_PARTITION_COUNT")
        require(re.fullmatch(r"[a-f0-9]{64}",props.get("sha256","")) is not None
            and props=={"mic_schema":SCHEMA,"sha256":props["sha256"],**props_for(session,count,symbols,count==maximum)},
            "STOCK_PARTITION_PROPERTIES")
        store.verify_meta(m,folder,session_file(day),GZIP)
        items[day]=(m,count)
    require(reg==1,"STOCK_REGISTRY_COUNT")
    days=sorted(items)
    require(days==[session_name(s) for s in sessions[:len(days)]],"STOCK_HISTORICAL_GAP")
    for day in days[:-1]:
        require(items[day][0]["appProperties"]["state"]=="sealed","STOCK_UNSEALED_HISTORY")
    return items

def merge(old,fresh,symbols,old_count,new_count):
    require(old_count<=new_count,"STOCK_CUTOFF_REGRESSION")
    result=[]
    for i,_ in enumerate(symbols):
        a=old[i*old_count:(i+1)*old_count]
        b=fresh[i*new_count:(i+1)*new_count]
        require([r[:-1] for r in a]==[r[:-1] for r in b[:old_count]],"STOCK_PROVIDER_REVISION_CONFLICT")
        result.extend(a+b[old_count:])
    return result

def fetch_real(kind,symbols,session,expected,headers,cal):
    tf="5Min" if kind=="intraday" else "1Day"
    end=expected[-1] if kind=="intraday" else cal.session_close(session)
    raw,_=alpaca.fetch_bars(symbols,"sip",tf,iso(expected[0]),iso(end),"raw",headers)
    adj=None
    if kind=="daily":
        adj,_=alpaca.fetch_bars(symbols,"sip",tf,iso(expected[0]),iso(end),"all",headers)
    return normalize(raw,adj,symbols,session,expected,kind,pd.Timestamp.now(tz="UTC"))

def fake_fetch(kind,symbols,session,expected,headers,cal):
    raw={s:[{"t":iso(t),"o":100,"h":102,"l":99,"c":101,"v":1000,"vw":100.5,"n":20}
            for t in expected] for s in symbols}
    adj={s:[{"t":iso(expected[0]),"c":99}] for s in symbols} if kind=="daily" else None
    observed=max(expected[-1]+STEP,cal.session_close(session)) + pd.Timedelta(days=1)
    return normalize(raw,adj,symbols,session,expected,kind,observed)

def collect(store,folder,kind,cal,now,source,fetch,initial=None):
    symbols=symbols_for(kind)
    available=available_sessions(cal,kind,now)
    first=initial or session_name(available[-1])
    start=registry(store,folder,kind,first,source,cal)
    sessions=available_sessions(cal,kind,now,start)
    items=inventory(store,folder,sessions,kind,cal)
    result={"created":0,"updated":0,"unchanged":0,"new_rows":0,"processed_sessions":0}
    pending=[]
    for session in sessions:
        day=session_name(session)
        expected,complete=grid(cal,session,kind,now)
        meta,count=items.get(day,(None,0))
        require(count<=len(expected),"STOCK_CUTOFF_REGRESSION")
        if count<len(expected):
            pending.append((session,expected,complete,meta,count))
    # Read the last durable partition even when there is no new data.
    if items:
        day=max(items);m,count=items[day]
        expected,_=grid(cal,day,kind,now)
        verified,data=store.read(folder,session_file(day),GZIP,m)
        require(verified["appProperties"]==m["appProperties"],"STOCK_PARTITION_CHANGED")
        decode(data,symbols,day,expected[:count],kind,cal)
    for session,expected,complete,meta,count in pending[:MAX_SESSIONS]:
        old=[]
        if meta:
            verified,data=store.read(folder,session_file(session),GZIP,meta)
            require(verified["appProperties"]==meta["appProperties"],"STOCK_PARTITION_CHANGED")
            old=decode(data,symbols,session,expected[:count],kind,cal)
        fresh=fetch(kind,symbols,session,expected,None,cal)
        validate_rows(fresh,symbols,session,expected,kind,cal)
        merged=merge(old,fresh,symbols,count,len(expected))
        validate_rows(merged,symbols,session,expected,kind,cal)
        outcome=store.write(folder,session_file(session),GZIP,pack(encode(merged)),
                            props_for(session,len(expected),symbols,complete),meta)
        result[outcome]+=1
        result["new_rows"]+=(len(expected)-count)*len(symbols)
        result["processed_sessions"]+=1
    result["remaining_sessions"]=max(0,len(pending)-MAX_SESSIONS)
    result["status"]="CATCHUP_REQUIRED" if result["remaining_sessions"] else "PASS"
    return result

def synthetic(store):
    # Thanksgiving holiday and Black Friday early close, with a weekend replay.
    now=pd.Timestamp("2026-11-27T15:02:00Z")
    cal=calendar(now)
    folder=store.folder(store.root,"p3_stock_synthetic_intraday_v1")
    initial="2026-11-25"
    final=pd.Timestamp("2026-11-28T12:00:00Z")
    if store.lookup(folder,REGISTRY) is None or len(store.children(folder))<=1:
        collect(store,folder,"intraday",cal,now,"SYNTHETIC",fake_fetch,initial)
    else:
        sessions=available_sessions(cal,"intraday",final,initial)
        items=inventory(store,folder,sessions,"intraday",cal)
        if not items or max(items)<"2026-11-27":
            collect(store,folder,"intraday",cal,now,"SYNTHETIC",fake_fetch,initial)
    intraday=collect(store,folder,"intraday",cal,final,"SYNTHETIC",fake_fetch,initial)
    daily_folder=store.folder(store.root,"p3_stock_synthetic_daily_v1")
    daily=collect(store,daily_folder,"daily",cal,final,"SYNTHETIC",fake_fetch,initial)
    checks={}
    for kind,target in (("intraday",folder),("daily",daily_folder)):
        sessions=available_sessions(cal,kind,final,initial)
        items=inventory(store,target,sessions,kind,cal)
        require(len(items)==2,"STOCK_SYNTHETIC_PARTITIONS")
        total=0
        for session in sessions:
            expected,_=grid(cal,session,kind,final)
            meta,count=items[session_name(session)]
            require(count==len(expected),"STOCK_SYNTHETIC_INCOMPLETE")
            _,data=store.read(target,session_file(session),GZIP,meta)
            total+=len(decode(data,symbols_for(kind),session,expected,kind,cal))
        replay=collect(store,target,kind,cal,final,"SYNTHETIC",fake_fetch,initial)
        require(replay["new_rows"]==replay["created"]==replay["updated"]==0,"STOCK_SYNTHETIC_REPLAY")
        checks[kind]={"rows":total,"partitions":2,"replay_new_rows":0}
    return {"status":"PASS","datasets":checks,"privacy":"PASS","integrity":"PASS","market_data_written":False}

def market_probe(now,headers):
    cal=calendar(now);result={}
    for kind in ("intraday","daily"):
        session=available_sessions(cal,kind,now)[-1]
        expected,complete=grid(cal,session,kind,now)
        symbols=symbols_for(kind)
        rows=fetch_real(kind,symbols,session,expected,headers,cal)
        validate_rows(rows,symbols,session,expected,kind,cal)
        if kind=="intraday" and not complete:
            age=(pd.Timestamp.now(tz="UTC")-(expected[-1]+STEP)).total_seconds()
            require(0<=age<=27*60,"STALE_DELAYED_STOCK_PROBE")
        result[kind]={"session":session_name(session),"symbols":len(symbols),"rows":len(rows),
                      "bars_per_symbol":len(expected),"session_complete":complete,"missing":0,
                      "cutoff_utc":iso(expected[-1]+STEP) if kind=="intraday" else None,
                      "scope":"current_delayed" if kind=="intraday" and not complete else "completed_session"}
    return {"status":"PASS","datasets":result,"market_data_written":False}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=("synthetic","market_probe","collect"))
    args=parser.parse_args()
    report={"mode":args.mode,"production_schedule":"NOT_ENABLED"}
    try:
        now=pd.Timestamp.now(tz="UTC")
        if args.mode=="market_probe":
            headers=alpaca.credentials()
            require(bool(headers),"ALPACA_CREDENTIALS_MISSING")
            report.update(market_probe(now,headers))
        else:
            if args.mode=="collect":
                require(os.environ.get("MIC_ALPACA_RESEARCH_APPROVAL")==APPROVAL,"PROVIDER_RIGHTS_NOT_CONFIRMED")
                headers=alpaca.credentials()
                require(bool(headers),"ALPACA_CREDENTIALS_MISSING")
            with requests.Session() as session:
                store=PartitionStore(Drive(session,oauth(session)),os.environ.get("DRIVE_STORAGE_FOLDER_ID"),
                                     os.environ.get("DRIVE_PROJECT_FOLDER_ID"))
                store.check_budget(0)
                if args.mode=="synthetic":
                    report.update(synthetic(store))
                else:
                    cal=calendar(now);results={}
                    for kind in ("intraday","daily"):
                        folder=store.folder(store.root,"stocks_sip_"+kind+"_v1")
                        results[kind]=collect(store,folder,kind,cal,now,"ALPACA_SIP",
                            lambda k,s,d,g,_,c:fetch_real(k,s,d,g,headers,c))
                    report.update(status="PASS" if all(r["status"]=="PASS" for r in results.values()) else "CATCHUP_REQUIRED",
                                  datasets=results,market_data_written=any(r["new_rows"] for r in results.values()))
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
