"""Pure closed-bar cross-sectional crypto scanner: no I/O, persistence or execution."""
from decimal import Decimal, localcontext
from statistics import median
from scripts import binance_collector as b
from scripts.drive_storage import require

WINDOW=300
HORIZONS={"5m":1,"1h":12,"4h":48,"24h":288}
BENCHMARK="BTCUSDT"
BASELINE_WINDOWS=20

def scan(rows,cutoff_ms,asof_ms,*,symbols=b.SYMBOLS):
    require(tuple(symbols)==b.SYMBOLS,"SCANNER_UNIVERSE")
    require(type(cutoff_ms) is int and type(asof_ms) is int and
            cutoff_ms%b.STEP==0 and cutoff_ms>=WINDOW*b.STEP and
            0<=asof_ms-cutoff_ms<=420000,"SCANNER_STALE_OR_FUTURE")
    b.validate_rows(rows,symbols,cutoff_ms-WINDOW*b.STEP,cutoff_ms)
    require(all(int(row[12])<=asof_ms for row in rows),"SCANNER_FUTURE_OBSERVATION")
    with localcontext() as ctx:
        ctx.prec=34
        return calculate(rows,cutoff_ms,asof_ms,symbols)

def calculate(rows,cutoff_ms,asof_ms,symbols):
    groups={symbol:rows[i*WINDOW:(i+1)*WINDOW] for i,symbol in enumerate(symbols)}
    def returns(group):
        close=[Decimal(r[6]) for r in group]
        return {h:(close[-1]/close[-n-1]-1)*100 for h,n in HORIZONS.items()}
    benchmark=returns(groups[BENCHMARK])
    output=[]
    for symbol in symbols:
        group=groups[symbol]
        ret=returns(group)
        relative={h:ret[h]-benchmark[h] for h in HORIZONS}
        quote=[Decimal(r[8]) for r in group]
        current=sum(quote[-12:])
        prev=quote[-12*(BASELINE_WINDOWS+1):-12]
        baseline=median([sum(prev[i:i+12]) for i in range(0,len(prev),12)])
        buy=sum(Decimal(r[11]) for r in group[-12:])
        signed=2*buy-current
        trades=sum(int(r[9]) for r in group[-12:])
        output.append({"symbol":symbol,"return_pct":ret,"relative_to_btc_pp":relative,
                       "quote_turnover_1h_usdt":current,
                       "turnover_rvol_1h":current/baseline if baseline>0 else None,
                       "taker_buy_share_1h_pct":100*buy/current if current>0 else None,
                       "taker_signed_quote_1h_usdt":signed,
                       "taker_imbalance_1h_pct":100*signed/current if current>0 else None,
                       "trade_count_1h":trades})
    total=sum(row["quote_turnover_1h_usdt"] for row in output)
    for row in output:
        row["universe_turnover_share_1h_pct"]=(100*row["quote_turnover_1h_usdt"]/total if total>0 else None)
    output.sort(key=lambda row:(-row["relative_to_btc_pp"]["4h"],row["symbol"]))
    for i,row in enumerate(output,1):
        row["rank"]=i
    return {"schema":"crypto-cross-sectional-v1","cutoff_ms":cutoff_ms,"asof_ms":asof_ms,
            "benchmark":BENCHMARK,"universe_size":len(symbols),"bars_per_symbol":WINDOW,
            "rank_by":"4h return difference versus BTC (percentage points)",
            "breadth":{h:{"positive":sum(row["return_pct"][h]>0 for row in output),
                          "outperform_btc":sum(row["relative_to_btc_pp"][h]>0 for row in output),
                          "denominator":len(output)} for h in HORIZONS},
            "rows":output,
            "limitations":["fixed USDT spot universe, not entire crypto market",
                           "turnover and aggressor-side imbalance are not net capital inflows",
                           "not futures positioning, liquidation data, or trading signals"]}

def synthetic():
    cutoff=1_577_836_800_000+WINDOW*b.STEP
    rows=b.synthetic_fetch(b.SYMBOLS,cutoff-WINDOW*b.STEP,cutoff)
    report=scan(rows,cutoff,cutoff)
    require(len(report["rows"])==27 and all(r["turnover_rvol_1h"]==1 for r in report["rows"]),
            "SCANNER_SYNTHETIC_BASELINE")
    return {"status":"PASS","scope":"SYNTHETIC_ONLY","symbols":len(report["rows"]),
            "bars_per_symbol":WINDOW,"input_rows":len(rows),"horizons":list(HORIZONS),
            "market_data_written":False,"provider_fetches":0}
if __name__=="__main__":
    import json
    print(json.dumps(synthetic(),indent=2))
