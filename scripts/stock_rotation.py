"""Session-aware stock rotation adapters, no I/O or storage."""
from decimal import Decimal,localcontext
import pandas as pd
from scripts import stock_collector as s,rotation_metrics as m
from scripts.drive_storage import require

def intraday(rows,now,cal):
    now=s.utc(now)
    session=s.available_sessions(cal,"intraday",now)[-1]
    expected,complete=s.grid(cal,session,"intraday",now)
    s.validate_rows(rows,s.INTRADAY,session,expected,"intraday",cal)
    require(all(s.utc(r[11])<=now for r in rows),"ROTATION_FUTURE_OBSERVATION")
    count=len(expected)
    with localcontext() as ctx:
        ctx.prec=34
        out=[]
        for i,symbol in enumerate(s.INTRADAY):
            bars=rows[i*count:(i+1)*count]
            o=Decimal(bars[0][3]);last=Decimal(bars[-1][6])
            volume=sum(Decimal(r[7]) for r in bars)
            turnover=sum(Decimal(r[7])*Decimal(r[8]) for r in bars)
            out.append({"symbol":symbol,"session_return_pct":100*(last/o-1),
                        "regular_session_turnover_usd":turnover,
                        "volume":volume,"trades":sum(int(r[9]) for r in bars),
                        "session_vwap":turnover/volume if volume>0 else None})
        benchmark=out[0]
        sectors=out[1:]
        total=sum(r["regular_session_turnover_usd"] for r in sectors)
        for row in sectors:
            row["relative_to_spy_pp"]=row["session_return_pct"]-benchmark["session_return_pct"]
            row["sector_turnover_share_pct"]=100*row["regular_session_turnover_usd"]/total if total>0 else None
        sectors.sort(key=lambda r:(-r["relative_to_spy_pp"],r["symbol"]))
        for rank,row in enumerate(sectors,1):
            row["rank"]=rank
    return {"schema":"stock-intraday-rotation-v1","session":s.session_name(session),
            "cutoff_utc":s.iso(expected[-1]+s.STEP),"asof_utc":s.iso(now),
            "session_complete":complete,"bars_per_symbol":count,"feed_delay_minutes":17,
            "benchmark":benchmark,"rows":sectors,
            "positive_sectors":sum(r["session_return_pct"]>0 for r in sectors),
            "outperforming_sectors":sum(r["relative_to_spy_pp"]>0 for r in sectors),
            "interpretation":"session open-to-close-so-far; VWAP times volume is turnover, not net fund flow"}

def daily(rows_by_session,now,cal):
    now=s.utc(now)
    last=s.available_sessions(cal,"daily",now)[-1]
    sessions=list(cal.sessions_in_range(cal.session_offset(last,-(m.BETA_WINDOW+1)),last))
    require(len(sessions)==m.BETA_WINDOW+2,"ROTATION_DAILY_WINDOW")
    names=[s.session_name(day) for day in sessions]
    require(set(rows_by_session)==set(names),"ROTATION_DAILY_COVERAGE")
    # A coherent single retrieval is required: adjusted series from different
    # capture dates may have incompatible corporate-action adjustments.
    timestamps=set();closes=[];turn=[]
    for session,name in zip(sessions,names):
        expected,_=s.grid(cal,session,"daily",now)
        rows=rows_by_session[name]
        s.validate_rows(rows,s.DAILY,session,expected,"daily",cal)
        timestamps.update(r[11] for r in rows)
        require(all(s.utc(r[11])<=now for r in rows),"ROTATION_FUTURE_OBSERVATION")
        by_symbol={r[0]:r for r in rows}
        closes.append({symbol:float(by_symbol[symbol][10]) for symbol in m.CORE})
        turn.append({symbol:float(Decimal(by_symbol[symbol][7])*Decimal(by_symbol[symbol][8]))
                     for symbol in m.SECTORS})
    require(len(timestamps)==1,"ROTATION_MIXED_ADJUSTMENT_VINTAGES")
    idx=pd.DatetimeIndex(sessions)
    report=m.daily_rotation(pd.DataFrame(closes,index=idx),pd.DataFrame(turn,index=idx),idx)
    report["observed_at_utc"]=next(iter(timestamps))
    report["historical_pit"]=False
    report["turnover_basis"]="provider raw daily VWAP times volume"
    return report

def synthetic():
    now=pd.Timestamp("2026-11-27T16:02:00Z")
    cal=s.calendar(now)
    session=s.available_sessions(cal,"intraday",now)[-1]
    grid,_=s.grid(cal,session,"intraday",now)
    rows=[(*r[:-1],s.iso(now)) for r in s.fake_fetch("intraday",s.INTRADAY,session,grid,None,cal)]
    result=intraday(rows,now,cal)
    require(len(result["rows"])==11,"ROTATION_SYNTHETIC_SECTORS")
    return {"status":"PASS","scope":"SYNTHETIC_ONLY","sector_count":len(result["rows"]),
            "bars_per_symbol":len(grid),"input_rows":len(rows),
            "market_data_written":False,"provider_fetches":0}

if __name__=="__main__":
    import json
    print(json.dumps(synthetic(),indent=2))
