import unittest
from decimal import Decimal
from scripts import crypto_scanner as s, binance_collector as b
from scripts.drive_storage import StorageError

END=1_577_836_800_000+s.WINDOW*b.STEP
START=END-s.WINDOW*b.STEP

def fixture():
    return b.synthetic_fetch(b.SYMBOLS,START,END)

def edit(rows,symbol,offset,**values):
    i=b.SYMBOLS.index(symbol)*s.WINDOW+offset
    row=list(rows[i])
    for key,value in values.items():
        row[b.HEADER.index(key)]=str(value)
    rows[i]=tuple(row)

class CryptoScannerTests(unittest.TestCase):
    def test_baseline_all_symbols(self):
        q=s.scan(fixture(),END,END)
        self.assertEqual(len(q["rows"]),27)
        self.assertEqual(q["breadth"]["4h"]["positive"],0)
        self.assertEqual(q["breadth"]["4h"]["outperform_btc"],0)
        self.assertTrue(all(r["turnover_rvol_1h"]==1 for r in q["rows"]))
        self.assertTrue(all(r["taker_imbalance_1h_pct"]==-20 for r in q["rows"]))
    def test_relative_rank_and_exact_24h_lag(self):
        rows=fixture()
        edit(rows,"SOLUSDT",299,close=12)
        edit(rows,"SOLUSDT",11,close=10)
        q=s.scan(rows,END,END)
        self.assertEqual(q["rows"][0]["symbol"],"SOLUSDT")
        self.assertEqual(q["rows"][0]["return_pct"]["24h"],Decimal(20))
        self.assertEqual(q["breadth"]["4h"]["outperform_btc"],1)
    def test_rvol_excludes_current_hour(self):
        rows=fixture()
        for i in range(288,300):
            edit(rows,"ETHUSDT",i,quote_volume=2200,taker_buy_quote=1760)
        q=next(r for r in s.scan(rows,END,END)["rows"] if r["symbol"]=="ETHUSDT")
        self.assertEqual(q["turnover_rvol_1h"],2)
        self.assertEqual(q["taker_buy_share_1h_pct"],80)
        self.assertEqual(q["taker_imbalance_1h_pct"],60)
        self.assertEqual(q["taker_signed_quote_1h_usdt"],15840)
    def test_zero_volume_unavailable_not_zero_signal(self):
        rows=fixture()
        for i in range(s.WINDOW):
            edit(rows,"ETHUSDT",i,quote_volume=0,taker_buy_quote=0,base_volume=0,taker_buy_base=0,trade_count=0)
        q=next(r for r in s.scan(rows,END,END)["rows"] if r["symbol"]=="ETHUSDT")
        self.assertIsNone(q["turnover_rvol_1h"])
        self.assertIsNone(q["taker_imbalance_1h_pct"])
    def test_missing_row_rejected(self):
        with self.assertRaises(StorageError):
            s.scan(fixture()[:-1],END,END)
    def test_duplicate_or_misaligned_bar_rejected(self):
        rows=fixture()
        rows[1]=rows[0]
        with self.assertRaises(ValueError):
            s.scan(rows,END,END)
    def test_future_observation(self):
        rows=fixture()
        edit(rows,"BTCUSDT",299,observed_at_ms=END+1)
        with self.assertRaisesRegex(StorageError,"FUTURE_OBSERVATION"):
            s.scan(rows,END,END)
    def test_stale_cutoff(self):
        with self.assertRaisesRegex(StorageError,"STALE_OR_FUTURE"):
            s.scan(fixture(),END,END+420001)
    def test_fixed_universe(self):
        with self.assertRaisesRegex(StorageError,"UNIVERSE"):
            s.scan(fixture(),END,END,symbols=("BTCUSDT",))
    def test_benchmark_relative_return_not_absolute(self):
        rows=fixture()
        edit(rows,"BTCUSDT",299,close=12)
        q=s.scan(rows,END,END)
        btc=next(r for r in q["rows"] if r["symbol"]=="BTCUSDT")
        self.assertEqual(btc["relative_to_btc_pp"]["4h"],0)
        self.assertEqual(q["breadth"]["4h"]["outperform_btc"],0)
