import json
import unittest
from datetime import date
from unittest.mock import MagicMock
import requests
from scripts import bea_source_probe as b

TODAY = date(2026,11,30)
KEY = "00000000-0000-0000-0000-000000000000"

def fixture(table):
    freq, specs = b.TABLES[table]
    rows = []
    for code, (_, desc, metric, line) in specs.items():
        for period in (("2026M09","2026M10") if freq=="M" else ("2026Q2","2026Q3")):
            rows.append({"TableName":table,"SeriesCode":code,"LineDescription":desc,
                         "METRIC_NAME":metric,"LineNumber":line or "2",
                         "CL_UNIT":"Level","UNIT_MULT":"0" if metric=="fisher price index" else "6",
                         "TimePeriod":period,"DataValue":"1,234.56"})
    return {"BEAAPI":{"Results":{"Data":rows}}}

def parse(obj, table="T20804"):
    return b.parse(json.dumps(obj).encode(),table,TODAY,2024)

class BEATests(unittest.TestCase):
    def test_all_tables(self):
        self.assertEqual(sum(len(parse(fixture(t),t)) for t in b.TABLES),6)

    def test_no_key_no_network(self):
        session=MagicMock()
        for key in (None,"","bad"):
            self.assertEqual(b.probe(session,TODAY,key)["status"],"BLOCKED")
        session.get.assert_not_called()

    def test_wrong_table(self):
        obj=fixture("T20804")
        obj["BEAAPI"]["Results"]["Data"][0]["TableName"]="wrong"
        with self.assertRaisesRegex(b.ContractError,"TABLE"):
            parse(obj)

    def test_bad_metadata(self):
        for field,value in (("LineNumber","99"),("METRIC_NAME","wrong"),("UNIT_MULT","9"),
                            ("LineDescription","wrong")):
            obj=fixture("T20804")
            obj["BEAAPI"]["Results"]["Data"][0][field]=value
            with self.assertRaises(b.ContractError):
                parse(obj)

    def test_period_bounds(self):
        for label in ("2026Q4","2026M12","2023M11","2026M13"):
            with self.assertRaises(b.ContractError):
                b.period(label,"M",2024,TODAY)

    def test_duplicate_period(self):
        obj=fixture("T20804")
        rows=obj["BEAAPI"]["Results"]["Data"]
        rows.append(rows[0].copy())
        with self.assertRaisesRegex(b.ContractError,"DUPLICATE"):
            parse(obj)

    def test_missing_series(self):
        obj=fixture("T20804")
        obj["BEAAPI"]["Results"]["Data"]=obj["BEAAPI"]["Results"]["Data"][:2]
        with self.assertRaisesRegex(b.ContractError,"INSUFFICIENT"):
            parse(obj)

    def test_missing_value(self):
        obj=fixture("T20804")
        rows=obj["BEAAPI"]["Results"]["Data"]
        rows.append({**rows[0],"TimePeriod":"2026M08","DataValue":"(NA)"})
        self.assertEqual(parse(obj)["DPCERG"]["explicit_missing"],1)

    def test_bad_numbers(self):
        for value in ("NaN","Infinity","12,34","-1","0"):
            obj=fixture("T20804")
            obj["BEAAPI"]["Results"]["Data"][0]["DataValue"]=value
            with self.assertRaisesRegex(b.ContractError,"VALUE"):
                parse(obj)

    def test_provider_refusal(self):
        session=MagicMock()
        session.get.return_value.__enter__.return_value.status_code=403
        with self.assertRaises(requests.HTTPError):
            b.probe(session,TODAY,KEY)
        self.assertEqual(session.get.call_count,1)
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_api_error(self):
        with self.assertRaisesRegex(b.ContractError,"API_REJECTED"):
            parse({"BEAAPI":{"Results":{"Error":{"APIErrorDescription":"private"}}}})

    def test_full_probe(self):
        session=MagicMock()
        def get(url,**kwargs):
            ctx=MagicMock()
            response=ctx.__enter__.return_value
            response.status_code=200
            response.iter_content.return_value=[json.dumps(fixture(kwargs["params"]["TableName"])).encode()]
            return ctx
        session.get.side_effect=get
        result=b.probe(session,TODAY,KEY)
        self.assertEqual(result["qualified_series"],6)
        self.assertEqual(session.get.call_count,3)

    def test_real_disposable_income_identity(self):
        self.assertEqual(b.TABLES["T20600"][1]["A067RX"],
                         ("real_disposable_income", "total, billions of chained", "chained dollars", "37"))
        self.assertNotIn("A229RX", b.TABLES["T20600"][1])
        obj=fixture("T20600")
        for row in obj["BEAAPI"]["Results"]["Data"]:
            if row["SeriesCode"]=="A067RX":
                row["LineDescription"]="Total, Billions of chained (2017) dollars"
                row["METRIC_NAME"]="Chained Dollars"
        self.assertEqual(parse(obj,"T20600")["A067RX"]["line"],"37")

    def test_actual_price_index_metadata(self):
        obj=fixture("T20804")
        for row in obj["BEAAPI"]["Results"]["Data"]:
            row["METRIC_NAME"]="Fisher Price Index"
        self.assertEqual(len(parse(obj)),2)

    def test_503_stops_with_table_context(self):
        session=MagicMock()
        session.get.return_value.__enter__.return_value.status_code=503
        with self.assertRaises(requests.HTTPError) as exc:
            b.probe(session,TODAY,KEY)
        self.assertEqual(exc.exception.bea_table,"T10106")
        self.assertEqual(session.get.call_count,1)

    def test_incompatible_units_rejected(self):
        obj=fixture("T10106")
        obj["BEAAPI"]["Results"]["Data"][0]["CL_UNIT"]="Percent change"
        with self.assertRaisesRegex(b.ContractError,"UNIT"):
            parse(obj,"T10106")

    def test_inconsistent_metadata_across_observations_rejected(self):
        obj=fixture("T20600")
        row=next(r for r in obj["BEAAPI"]["Results"]["Data"] if r["SeriesCode"]=="A067RX")
        row["METRIC_NAME"]="Chained Dollars"
        with self.assertRaisesRegex(b.ContractError,"BEA_METADATA_CHANGE"):
            parse(obj,"T20600")
