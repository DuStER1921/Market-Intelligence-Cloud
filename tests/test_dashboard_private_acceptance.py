import json
import unittest
from unittest.mock import Mock
from scripts import market_context as c,dashboard_private_acceptance as a
from scripts.drive_storage import StorageError
from test_market_context import report
from test_official_news_replay import Durable

class DashboardPrivateTests(unittest.TestCase):
    def setUp(self):
        self.store=Durable()
        self.store.meta["name"]=c.FOLDER
        self.store.check_budget=Mock()
        self.report=report()
        c.publish(self.store,self.report)
        self.store.write=Mock(side_effect=AssertionError)
    def test_actual_private_reader_and_pipe_contract(self):
        child=Mock(returncode=0,stdout=json.dumps({"status":"PASS","macro_features":27,"news_entries":0}).encode())
        runner=Mock(return_value=child)
        q=a.verify(self.store,runner)
        self.assertEqual((q["status"],q["writes"],q["macro_features"]),("PASS",0,27))
        args,kw=runner.call_args
        self.assertEqual(args[0],["node","tests/dashboard_private_contract.mjs"])
        self.assertEqual(json.loads(kw["input"]),self.report)
        self.store.write.assert_not_called()
    def test_failed_parser_not_success(self):
        runner=Mock(return_value=Mock(returncode=1))
        with self.assertRaisesRegex(StorageError,"PARSER_REJECTED"):
            a.verify(self.store,runner)
    def test_unexpected_output_rejected(self):
        runner=Mock(return_value=Mock(returncode=0,stdout=b'{"status":"PASS","macro_features":26,"news_entries":0}'))
        with self.assertRaisesRegex(StorageError,"CONTRACT_MISMATCH"):
            a.verify(self.store,runner)
