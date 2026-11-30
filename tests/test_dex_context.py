import unittest
from decimal import Decimal
from scripts import dex_context as c,dex_collector as d
from scripts.drive_storage import StorageError

NOW=1577836800+2*d.DAY+4*3600
DAY=NOW//d.DAY*d.DAY
class DexContextTests(unittest.TestCase):
    def test_chain_exact_period_and_share(self):
        rows=d.fake_chain(NOW)
        rows[0]["values"][-1][1]="110"
        q=c.chain_context(rows,DAY,NOW)
        self.assertEqual(q["last_period_utc_s"],DAY-2*d.DAY)
        self.assertEqual(q["rows"][0]["stablecoin_nominal_change_7d"],10)
        self.assertAlmostEqual(float(sum(r["tracked_chain_volume_share_7d_pct"] for r in q["rows"])),100)
    def test_zero_baseline_is_unavailable(self):
        rows=d.fake_chain(NOW)
        for row in rows:
            row["values"]=[[t,"0"] for t,v in row["values"]]
        q=c.chain_context(rows,DAY,NOW)
        self.assertIsNone(q["rows"][0]["stablecoin_nominal_change_7d_pct"])
        self.assertIsNone(q["rows"][0]["tracked_chain_volume_share_7d_pct"])
    def test_chain_future_rejected(self):
        rows=d.fake_chain(NOW);rows[0]["observed"]=NOW+1
        with self.assertRaisesRegex(StorageError,"FUTURE_OBSERVATION"):
            c.chain_context(rows,DAY,NOW)
    def test_pool_exact_grid_and_rvol(self):
        rows=d.fake_bars(NOW-c.BAR_COUNT*d.STEP,NOW)
        q=c.pool_context(rows,NOW,NOW)
        self.assertEqual(q["rows"][0]["pool_turnover_rvol_1h"],1)
        self.assertEqual(q["rows"][0]["base_price_open_to_close_4h_pct"],10)
        with self.assertRaises(StorageError):
            c.pool_context(rows[:-1],NOW,NOW)
    def test_pool_stale_rejected(self):
        with self.assertRaisesRegex(StorageError,"STALE"):
            c.pool_context(d.fake_bars(NOW-c.BAR_COUNT*d.STEP,NOW),NOW,NOW+601)
    def test_snapshot_orientation_retained(self):
        rows=d.fake_snapshots(NOW);rows[0]["orientation"]="reversed"
        q=c.snapshot_context([{"slot":NOW,"rows":rows}],DAY,NOW)
        self.assertEqual(q["rows"][0]["reported_orientation"],"reversed")
        self.assertEqual(q["rows"][0]["provider_reported_buy_count"],10)
    def test_snapshot_future_not_used(self):
        first={"slot":NOW,"rows":d.fake_snapshots(NOW)}
        future={"slot":NOW+d.SLOT,"rows":d.fake_snapshots(NOW+d.SLOT)}
        q=c.snapshot_context([first,future],DAY,NOW)
        self.assertEqual(q["latest_observed_utc_s"],NOW)
    def test_snapshot_stale_and_no_trades(self):
        rows=d.fake_snapshots(NOW)
        rows[0]["windows"]["h1"]["buys"]=rows[0]["windows"]["h1"]["sells"]=0
        q=c.snapshot_context([{"slot":NOW,"rows":rows}],DAY,NOW+2701)
        self.assertEqual(q["retrieval_status"],"STALE")
        self.assertIsNone(q["rows"][0]["provider_reported_buy_share_pct"])
