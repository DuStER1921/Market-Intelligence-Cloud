"""P4 offline contracts, no network or credentials."""
import unittest
from unittest.mock import Mock, patch
from scripts import dex_collector as c
from scripts import dex_feed_probe as d
from scripts.drive_storage import StorageError
from test_production_collectors import MemoryStore, FOLDER

START=1577836800
DAY=c.DAY
STEP=c.STEP

class DexCollectorTests(unittest.TestCase):
    def setUp(self):
        self.store=MemoryStore()
        c.registry(self.store,FOLDER,"bars",START,c.fake_registry(),"SYNTHETIC")

    def test_fixed_registry(self):
        self.assertEqual(c.check_registry(c.fake_registry()),c.fake_registry())
        bad=c.fake_registry();bad["Solana"]["pool"]="3"*32
        with self.assertRaisesRegex(StorageError,"POOL_REGISTRY_IDENTITY"):
            c.check_registry(bad)

    def test_registry_change_rejected(self):
        bad=c.fake_registry();bad["Solana"]["base"]="3"*32
        with self.assertRaisesRegex(StorageError,"DEX_REGISTRY_MISMATCH"):
            c.registry(self.store,FOLDER,"bars",START,bad,"SYNTHETIC")

    def test_reverse_provider_order(self):
        chain="Solana"
        rows=[[t,10,12,9,11,100] for t in (START+STEP,START)]
        result=c.normalize_bars(chain,{"data":{"attributes":{"ohlcv_list":rows}}},
                                START,START+2*STEP,START+2*STEP)
        self.assertEqual([int(r[2]) for r in result],[START,START+STEP])

    def test_duplicate_bar_fails(self):
        rows=[[START,10,12,9,11,100]]*2
        with self.assertRaisesRegex(StorageError,"DEX_BAR_GRID"):
            c.normalize_bars("Solana",{"data":{"attributes":{"ohlcv_list":rows}}},
                             START,START+2*STEP,START+2*STEP)

    def test_provider_empty_interval_request_keeps_exact_grid(self):
        # Provider-returned zero volume is allowed; no local gap filling.
        rows=[[START,10,10,10,10,0],[START+STEP,10,12,9,11,100]]
        gecko=Mock()
        gecko.get.return_value={"data":{"attributes":{"ohlcv_list":rows}}}
        diagnostics={}
        result=c.fetch_bars(gecko,START,START+2*STEP,diagnostics)
        self.assertEqual(len(result),6)
        self.assertEqual(gecko.get.call_count,3)
        for call in gecko.get.call_args_list:
            self.assertEqual(call.args[1]["include_empty_intervals"],"true")
            self.assertEqual(call.args[1]["limit"],2)
            self.assertEqual(call.args[1]["before_timestamp"],START+2*STEP-1)
        self.assertEqual([x["zero_reported_volume"] for x in diagnostics.values()],[1,1,1])
        self.assertTrue(all(x["missing"]==0 and x["status"]=="PASS" for x in diagnostics.values()))

    def test_provider_still_missing_grid_fails_with_diagnostics(self):
        rows=[[START-STEP,10,12,9,11,100],[START+STEP,10,12,9,11,100]]
        gecko=Mock()
        gecko.get.return_value={"data":{"attributes":{"ohlcv_list":rows}}}
        diagnostics={}
        with self.assertRaisesRegex(StorageError,"DEX_BAR_GRID"):
            c.fetch_bars(gecko,START,START+2*STEP,diagnostics)
        self.assertEqual(gecko.get.call_count,1)
        self.assertEqual(diagnostics["Solana"]["missing"],1)
        self.assertEqual(diagnostics["Solana"]["unexpected"],1)
        self.assertEqual(diagnostics["Solana"]["before_start"],1)
        self.assertNotEqual(diagnostics["Solana"]["status"],"PASS")

    def test_grid_diagnostics_detect_duplicates_and_open_bar(self):
        rows=[[t,10,12,9,11,100] for t in (START,START,START+2*STEP)]
        result=c.grid_diagnostics({"data":{"attributes":{"ohlcv_list":rows}}},START,START+2*STEP)
        self.assertEqual((result["missing"],result["duplicates"],result["at_or_after_end"]),(1,1,1))

    def test_bad_geometry(self):
        with self.assertRaisesRegex(StorageError,"DEX_BAR_GEOMETRY"):
            c.normalize_bars("Solana",{"data":{"attributes":{"ohlcv_list":[[START,10,9,8,11,100]]}}},
                             START,START+STEP,START+STEP)

    def test_bar_append_rollover_replay(self):
        a=c.collect_bars(self.store,FOLDER,START,START+3*STEP,c.fake_bars)
        self.assertEqual(a["new_rows"],9)
        b=c.collect_bars(self.store,FOLDER,START,START+DAY+3*STEP,c.fake_bars)
        self.assertEqual((b["created"],b["updated"],b["new_rows"]),(1,1,864))
        before=self.store.writes
        self.assertEqual(c.collect_bars(self.store,FOLDER,START,START+DAY+3*STEP,c.fake_bars)["new_rows"],0)
        self.assertEqual(self.store.writes,before)

    def test_catchup_bounded(self):
        r=c.collect_bars(self.store,FOLDER,START,START+3*DAY,c.fake_bars)
        self.assertEqual((r["status"],r["processed_days"],r["backlog_bars_per_pool"]),("CATCHUP_REQUIRED",2,288))

    def test_revision_conflict_no_write(self):
        c.collect_bars(self.store,FOLDER,START,START+3*STEP,c.fake_bars)
        before=self.store.writes
        def changed(a,b):
            rows=c.fake_bars(a,b);row=list(rows[0]);row[6]="10";rows[0]=tuple(row)
            return rows
        with self.assertRaisesRegex(StorageError,"DEX_PROVIDER_REVISION"):
            c.collect_bars(self.store,FOLDER,START,START+4*STEP,changed)
        self.assertEqual(self.store.writes,before)

    def test_missing_bar_no_write(self):
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"DEX_PARTITION_COUNT"):
            c.collect_bars(self.store,FOLDER,START,START+STEP,lambda a,b:c.fake_bars(a,b)[:-1])
        self.assertEqual(self.store.writes,before)

    def test_chain_requires_exact_closed_grid(self):
        last=START-2*DAY
        rows=[[t,100] for t in range(last-30*DAY,last+DAY,DAY)]
        rows.append([START,200])
        self.assertEqual(len(c.chain_series(rows,"dex_volume_usd",START+60)),31)
        with self.assertRaisesRegex(StorageError,"CHAIN_DAILY_GAP"):
            c.chain_series(rows[1:],"dex_volume_usd",START+60)

    def test_chain_vintage_replay(self):
        now=START+60
        self.assertEqual(c.collect_chain(self.store,FOLDER,now,c.fake_chain)["outcome"],"created")
        before=self.store.writes
        self.assertEqual(c.collect_chain(self.store,FOLDER,now,Mock(side_effect=AssertionError))["outcome"],"unchanged")
        self.assertEqual(self.store.writes,before)

    def test_snapshots_never_fill_gap(self):
        for now in (START+60,START+2*c.SLOT+60):
            result=c.collect_snapshots(self.store,FOLDER,now,lambda:c.fake_snapshots(now))
        self.assertEqual((result["slots"],result["missing_slots_since_midnight"]),(2,1))
        before=self.store.writes
        replay=c.collect_snapshots(self.store,FOLDER,now,Mock(side_effect=AssertionError))
        self.assertEqual(replay["missing_slots_since_midnight"],1)
        self.assertEqual(self.store.writes,before)

    def test_snapshot_cross_slot_rejected(self):
        now=START+c.SLOT-1
        before=self.store.writes
        with self.assertRaisesRegex(StorageError,"SNAPSHOT_IDENTITY"):
            c.collect_snapshots(self.store,FOLDER,now,lambda:c.fake_snapshots(now+1))
        self.assertEqual(self.store.writes,before)

    def test_synthetic_all_three_datasets(self):
        store=MemoryStore()
        with patch.object(store,"folder",side_effect=lambda parent,name:name):
            result=c.synthetic(store)
            self.assertEqual((result["bar_rows"],result["chain_observations"],result["snapshot_rows"]),(873,558,6))
            before=store.writes
            self.assertEqual(c.synthetic(store)["status"],"PASS")
            self.assertEqual(store.writes,before)

    def test_snapshot_reversed_orientation_preserved(self):
        reg=c.fake_registry();chain="Solana";p=reg[chain]
        pair={"chainId":"solana","pairAddress":p["pool"],"baseToken":{"address":p["quote"]},
              "quoteToken":{"address":p["base"]},"priceUsd":"10","liquidity":{"usd":100000},
              "volume":{w:100 for w in ("m5","h1","h24")},
              "txns":{w:{"buys":10,"sells":5} for w in ("m5","h1","h24")}}
        self.assertEqual(c.snapshot_row({"pairs":[pair]},chain,reg,START+60)["orientation"],"reversed")

if __name__=="__main__":
    unittest.main()
