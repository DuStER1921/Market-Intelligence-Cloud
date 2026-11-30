"""Descriptive DEX and chain context; validated inputs only, no I/O or trade signals."""
from decimal import Decimal,localcontext
from statistics import median
from scripts import dex_collector as d
from scripts.drive_storage import require

BAR_COUNT=48
def ratio(a,b):
    return a/b if b>0 else None

def pct(a,b):
    return (a/b-1)*100 if b>0 else None

def chain_context(rows,day,asof):
    require(type(day) is int and type(asof) is int and day%d.DAY==0 and
            day<=asof and day==asof//d.DAY*d.DAY,"DEX_CHAIN_CAPTURE_DAY")
    d.validate_chain(rows,day)
    require(all(r["observed"]<=asof for r in rows),"DEX_CONTEXT_FUTURE_OBSERVATION")
    with localcontext() as ctx:
        ctx.prec=34
        result=[]
        for i,chain in enumerate(d.POOLS):
            stable,tvl,vol=([Decimal(v) for _,v in r["values"]] for r in rows[i*3:i*3+3])
            volume7=sum(vol[-7:]);prior7=sum(vol[-14:-7])
            result.append({"chain":chain,"stablecoin_nominal_usd_peg":stable[-1],
                           "stablecoin_nominal_change_7d":stable[-1]-stable[-8],
                           "stablecoin_nominal_change_7d_pct":pct(stable[-1],stable[-8]),
                           "tvl_usd":tvl[-1],"tvl_change_7d_pct":pct(tvl[-1],tvl[-8]),
                           "dex_volume_7d_usd":volume7,"dex_volume_7d_ratio":ratio(volume7,prior7),
                           "dex_volume_latest_day_usd":vol[-1]})
        total=sum(r["dex_volume_7d_usd"] for r in result)
        for r in result:
            r["tracked_chain_volume_share_7d_pct"]=100*r["dex_volume_7d_usd"]/total if total>0 else None
        return {"schema":"dex-chain-context-v1","last_period_utc_s":day-2*d.DAY,
                "asof_utc_s":asof,"rows":result,
                "interpretation":"Three tracked chains only; nominal supply and TVL changes are not bridge flows or net capital inflows."}

def pool_context(rows,cutoff,asof):
    require(type(cutoff) is int and type(asof) is int and cutoff%d.STEP==0 and
            cutoff>=BAR_COUNT*d.STEP and 0<=asof-cutoff<=600,"DEX_POOL_STALE_OR_FUTURE")
    d.validate_bars(rows,cutoff-BAR_COUNT*d.STEP,cutoff)
    require(all(int(r[8])<=asof for r in rows),"DEX_CONTEXT_FUTURE_OBSERVATION")
    out=[]
    with localcontext() as ctx:
        ctx.prec=34
        for i,chain in enumerate(d.POOLS):
            bars=rows[i*BAR_COUNT:(i+1)*BAR_COUNT]
            v=[Decimal(r[7]) for r in bars]
            current=sum(v[-12:]);prior=median([sum(v[j:j+12]) for j in (0,12,24)])
            out.append({"chain":chain,"pool":d.POOLS[chain],
                        "base_price_open_to_close_4h_pct":pct(Decimal(bars[-1][6]),Decimal(bars[0][3])),
                        "pool_turnover_4h_usd":sum(v),"pool_turnover_1h_usd":current,
                        "pool_turnover_rvol_1h":ratio(current,prior),
                        "zero_reported_volume_bars":sum(x==0 for x in v)})
    return {"schema":"dex-pool-context-v1","cutoff_utc_s":cutoff,"asof_utc_s":asof,"rows":out,
            "interpretation":"Fixed pools, not market-wide chain volume; zero reported volume is not a trade observation."}

def snapshot_context(batches,day,asof):
    require(type(asof) is int and type(day) is int and day%d.DAY==0 and
            day<=asof<day+d.DAY,"DEX_SNAPSHOT_DAY")
    d.validate_snapshots(batches,day)
    available=[b for b in batches if all(r["observed"]<=asof for r in b["rows"])]
    require(bool(available),"DEX_SNAPSHOT_NOT_AVAILABLE")
    batch=available[-1]
    ready=max(r["observed"] for r in batch["rows"])
    out=[]
    with localcontext() as ctx:
        ctx.prec=34
        for r in batch["rows"]:
            w=r["windows"]["h1"];total=w["buys"]+w["sells"]
            out.append({"chain":r["chain"],"pool":r["pool"],"reported_orientation":r["orientation"],
                        "reported_price_usd":Decimal(r["price_usd"]),
                        "reported_liquidity_usd":Decimal(r["liquidity_usd"]),
                        "rolling_volume_1h_usd":Decimal(w["volume_usd"]),
                        "rolling_volume_to_liquidity_1h":ratio(Decimal(w["volume_usd"]),Decimal(r["liquidity_usd"])),
                        "provider_reported_buy_count":w["buys"],"provider_reported_sell_count":w["sells"],
                        "provider_reported_buy_share_pct":100*Decimal(w["buys"])/total if total else None,
                        "observed_utc_s":r["observed"]})
    return {"schema":"dex-snapshot-context-v1","retrieval_status":"AVAILABLE" if asof-ready<=2700 else "STALE",
            "latest_observed_utc_s":ready,"rows":out,
            "interpretation":"Rolling provider windows, not closed candles; retrieval time is not price publication time; orientation retained."}

def synthetic():
    now=1577836800+2*d.DAY+4*3600
    day=now//d.DAY*d.DAY
    cutoff=now//d.STEP*d.STEP
    chain=chain_context(d.fake_chain(now),day,now)
    pool=pool_context(d.fake_bars(cutoff-BAR_COUNT*d.STEP,cutoff),cutoff,now)
    snap=snapshot_context([{"slot":now//d.SLOT*d.SLOT,"rows":d.fake_snapshots(now)}],day,now)
    require(all(len(q["rows"])==3 for q in (chain,pool,snap)),"DEX_CONTEXT_SYNTHETIC")
    return {"status":"PASS","scope":"SYNTHETIC_ONLY","chains":3,"pools":3,"chain_observations":279,
            "pool_bars":144,"snapshot_rows":3,"provider_fetches":0,"market_data_written":False}

if __name__=="__main__":
    import json
    print(json.dumps(synthetic(),indent=2))
