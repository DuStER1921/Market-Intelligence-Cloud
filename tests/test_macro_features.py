import copy
import unittest
from datetime import date,timedelta
from decimal import Decimal
from scripts import macro_features as f, original_macro_pilot as p, original_macro_storage as s
from scripts.drive_storage import StorageError
from test_original_macro_pilot import START,NOW,batch

def snapshot(day=START):
    _,rows=batch(day)
    out={"schema":s.FORMAT,"source":p.SOURCE,"capture_day":day.isoformat(),"rows":rows}
    return out

def add(obj,provider,code,period,value):
    row=next(r for r in obj["rows"] if r["provider"]==provider and r["series"]==code)
    obj["rows"].append({**row,"period_date":period,"value":value})
    obj["rows"].sort(key=s.row_key)

def set_value(obj,provider,code,period,value):
    matches=[r for r in obj["rows"] if (r["provider"],r["series"],r["period_date"])==(provider,code,period)]
    assert len(matches)==1, "Fixture must identify exactly one observation"
    matches[0]["value"]=value

class MacroFeaturesTests(unittest.TestCase):
    def test_yoy_exact_period(self):
        obj=snapshot()
        add(obj,"BLS","CUSR0000SA0","2019-01-01","80")
        q=f.features([obj],NOW)["features"]["cpi_yoy_pct"]
        self.assertEqual(Decimal(q["value"]),Decimal("25"))
        self.assertEqual(q["inputs"][1]["period_date"],"2019-01-01")
    def test_missing_period_no_substitution(self):
        obj=snapshot()
        add(obj,"BLS","CUSR0000SA0","2019-02-01","80")
        self.assertEqual(f.features([obj],NOW)["features"]["cpi_yoy_pct"]["status"],"UNAVAILABLE")
    def test_annualized_real_growth(self):
        obj=snapshot()
        add(obj,"BEA","A191RX","2019-10-01","100")
        set_value(obj,"BEA","A191RX","2020-01-01","101")
        q=f.features([obj],NOW)["features"]["real_gdp_qoq_annualized_pct"]
        self.assertEqual(Decimal(q["value"]),Decimal("4.060401"))
        self.assertEqual([r["period_date"] for r in q["inputs"]],["2020-01-01","2019-10-01"])
    def test_annualized_real_contraction(self):
        obj=snapshot()
        add(obj,"BEA","A191RX","2019-10-01","100")
        set_value(obj,"BEA","A191RX","2020-01-01","99")
        q=f.features([obj],NOW)["features"]["real_gdp_qoq_annualized_pct"]
        self.assertEqual(Decimal(q["value"]),Decimal("-3.940399"))
        self.assertEqual([r["period_date"] for r in q["inputs"]],["2020-01-01","2019-10-01"])
    def test_payrolls_and_unemployment_different_units(self):
        obj=snapshot()
        add(obj,"BLS","CES0000000001","2019-12-01","90")
        add(obj,"BLS","LNS14000000","2019-12-01","99.8")
        q=f.features([obj],NOW)["features"]
        self.assertEqual(Decimal(q["payrolls_mom_thousand_jobs"]["value"]),10)
        self.assertEqual(Decimal(q["unemployment_mom_pp"]["value"]),Decimal(".2"))
    def test_no_future_revision_leak(self):
        old=snapshot();new=snapshot(START+timedelta(days=1))
        set_value(new,"BLS","LNS14000000","2020-01-01","101")
        q=f.features([old,new],NOW)
        self.assertEqual(Decimal(q["features"]["unemployment_pct"]["value"]),100)
        q=f.features([old,new],NOW+timedelta(days=1))
        self.assertEqual(Decimal(q["features"]["unemployment_pct"]["value"]),101)
        self.assertFalse(q["historical_pit"])
    def test_before_first_capture(self):
        with self.assertRaisesRegex(StorageError,"FEATURE_NO_CAPTURE_AS_OF"):
            f.features([snapshot()],NOW-timedelta(seconds=1))
    def test_fed_requires_previous_wednesday(self):
        obj=snapshot()
        q=f.features([obj],NOW)["features"]
        self.assertEqual(q["fed_total_assets_wow_million_usd"]["status"],"UNAVAILABLE")
        old=copy.deepcopy(obj)
        for r in old["rows"]:
            if r["provider"]=="FED":
                r["period_date"]="2020-01-01"
                r["release_date"]="2020-01-02"
                r["value"]="90"
        old["capture_day"]="2020-01-08"
        for r in old["rows"]:
            r["observed_at_utc"]="2020-01-08T00:00:00+00:00"
        old["rows"].sort(key=s.row_key)
        q=f.features([old,obj],NOW)["features"]
        self.assertEqual(Decimal(q["fed_total_assets_wow_million_usd"]["value"]),10)
    def test_duplicate_capture(self):
        obj=snapshot()
        with self.assertRaisesRegex(StorageError,"FEATURE_DUPLICATE_CAPTURE"):
            f.features([obj,obj],NOW)
    def test_invalid_denominator_unavailable(self):
        obj=snapshot()
        add(obj,"BLS","CUSR0000SA0","2019-01-01","0")
        self.assertEqual(f.features([obj],NOW)["features"]["cpi_yoy_pct"]["reason"],"INVALID_DENOMINATOR")
