import copy
import json
import unittest
from datetime import date
from unittest.mock import Mock
import requests
from scripts import bls_source_probe as b

TODAY=date(2026,11,30)
def body():
    return {"status":"REQUEST_SUCCEEDED","Results":{"series":[{"seriesID":name,"data":[
        {"year":"2026","period":"M10","value":"100.00"},
        {"year":"2026","period":"M09","value":"99.0"},
        {"year":"2026","period":"M07","value":"."},
        {"year":"2025","period":"M13","value":"98.0"}]} for name in b.SERIES]}}

class BLSContractTests(unittest.TestCase):
    def parse(self,v):
        return b.parse(json.dumps(v).encode(),TODAY,2024)
    def test_native_months_missing_annual_separate(self):
        q=self.parse(body())
        self.assertEqual(set(q),set(b.SERIES))
        self.assertTrue(all(x["observations"]==2 and x["explicit_missing"]==1 and
                            x["annual_averages_excluded"]==1 for x in q.values()))
    def test_duplicate_month_rejected(self):
        x=body();rows=x["Results"]["series"][0]["data"];rows.append(copy.deepcopy(rows[0]))
        with self.assertRaisesRegex(b.ContractError,"BLS_DUPLICATE_PERIOD"):
            self.parse(x)
    def test_missing_series_rejected(self):
        x=body();x["Results"]["series"].pop()
        with self.assertRaisesRegex(b.ContractError,"BLS_SERIES_COVERAGE"):
            self.parse(x)
    def test_future_and_nonfinite_rejected(self):
        for changes,reason in (({"period":"M12"},"BLS_FUTURE_PERIOD"),({"value":"NaN"},"BLS_VALUE")):
            x=body();x["Results"]["series"][0]["data"][0].update(changes)
            with self.assertRaisesRegex(b.ContractError,reason):
                self.parse(x)
    def test_stale_series_rejected(self):
        x=body();rows=x["Results"]["series"][0]["data"]
        rows[0]["period"]="M08";rows[1]["period"]="M06"
        with self.assertRaisesRegex(b.ContractError,"BLS_STALE"):
            self.parse(x)
    def test_one_request_no_retry_on_refusal(self):
        session=Mock();response=Mock(status_code=403)
        session.post.return_value.__enter__=Mock(return_value=response)
        session.post.return_value.__exit__=Mock(return_value=False)
        with self.assertRaises(requests.HTTPError):
            b.probe(session,TODAY)
        session.post.assert_called_once()
        self.assertEqual(session.post.call_args.args[0],b.URL)
        self.assertFalse(session.post.call_args.kwargs["allow_redirects"])
        self.assertNotIn("registrationkey",session.post.call_args.kwargs["json"])

if __name__=="__main__":
    unittest.main()
