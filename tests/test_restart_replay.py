"""P6B restart replay and ambiguous-write recovery checks."""
import copy
import unittest
from datetime import timedelta
from unittest.mock import Mock, patch
import requests
from scripts import integration_audit as a, restart_replay as p
from scripts.drive_storage import StorageError
from test_integration_audit import fixture
from test_production_collectors import MemoryStore

class RestartReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed=fixture()
    def setUp(self):
        self.store=copy.deepcopy(self.seed)
        self.store.drive.private.side_effect=lambda ident:copy.deepcopy(self.store.folders[ident])
        self.baseline=a.audit(self.store)["manifest_sha256"]
    def test_all_eight_collectors_replay_without_writes(self):
        before=self.store.writes
        r=p.replay(self.store,self.baseline)
        self.assertEqual((r["datasets_replayed"],r["objects_verified"],r["writes"],r["provider_fetches"]),(8,22,0,0))
        self.assertEqual(r["baseline_manifest_sha256"],r["final_manifest_sha256"])
        self.assertEqual(self.store.writes,before)
    def test_baseline_mismatch_blocks_replay(self):
        with patch.object(a.b,"collect_until") as collector:
            with self.assertRaisesRegex(StorageError,"P6B_BASELINE_MISMATCH"):
                p.replay(self.store,"0"*64)
            collector.assert_not_called()
    def test_unexpected_fetch_denied(self):
        def unexpected(*args):
            return args[-1]()
        with patch.object(a.b,"collect_until",side_effect=unexpected):
            with self.assertRaisesRegex(StorageError,"P6B_REPLAY_FETCH_FORBIDDEN"):
                p.replay(self.store,self.baseline)
    def test_http_mutations_denied_before_request(self):
        session=Mock()
        drive=p.ReadOnlyDrive(session,"synthetic")
        for method in ("POST","PATCH","PUT","DELETE"):
            with self.assertRaisesRegex(StorageError,"P6B_DRIVE_MUTATION_FORBIDDEN"):
                drive.request(method,"https://example.org")
        session.request.assert_not_called()
    def test_replay_reports_nonzero_writes_as_failure(self):
        with self.assertRaisesRegex(StorageError,"P6B_REPLAY_WRITE"):
            p.check_result({"status":"PASS","created":0,"updated":1,"new_rows":0})
    def test_macro_ambiguous_create_then_fresh_store(self):
        first=MemoryStore();first.crash=True
        with self.assertRaises(requests.Timeout):
            a.m.collect_macro(first,"macro",a.DAY,a.m.fake_macro)
        fresh=MemoryStore();fresh.files=copy.deepcopy(first.files)
        r=a.m.collect_macro(fresh,"macro",a.DAY,p.no_fetch)
        self.assertEqual((r["outcome"],r["observations"],fresh.writes),("unchanged",36,0))
    def test_chain_ambiguous_create_then_fresh_store(self):
        first=MemoryStore();first.crash=True
        with self.assertRaises(requests.Timeout):
            a.d.collect_chain(first,"chain",a.START+60,a.d.fake_chain)
        fresh=MemoryStore();fresh.files=copy.deepcopy(first.files)
        r=a.d.collect_chain(fresh,"chain",a.START+60,p.no_fetch)
        self.assertEqual((r["outcome"],r["observations"],fresh.writes),("unchanged",279,0))

if __name__=="__main__":
    unittest.main()
