import json
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from scripts import original_macro_integration as m
from scripts import bls_source_probe as bls, bea_source_probe as bea, treasury_source_probe as tr, fed_h41_source_probe as fed
from test_bls_source_probe import body
from test_bea_source_probe import fixture as bea_fixture
from test_treasury_source_probe import fixture as treasury_fixture
from test_fed_h41_source_probe import fixture as fed_fixture

NOW = datetime(2026,11,30,12,tzinfo=timezone.utc)
TODAY = NOW.date()

def reports():
    captured = {}
    b = bls.parse(json.dumps(body()).encode(), TODAY, 2024, capture=captured)
    yield "BLS", {"status":"PASS","source":m.SOURCES["BLS"],"qualified_series":4,"series":b,"vintage":m.LATEST}, captured
    captured = {}
    def download(session, kind, year):
        return treasury_fixture(kind, days=(f"{year}-11-25",f"{year}-11-26"))
    with patch.object(tr,"download",side_effect=download):
        t = tr.probe(MagicMock(), TODAY, capture=captured)
    yield "TREASURY", t, captured
    captured = {}; data = {}
    for table in bea.TABLES:
        data.update(bea.parse(json.dumps(bea_fixture(table)).encode(), table, TODAY, 2024, capture=captured))
    yield "BEA", {"status":"PASS","source":m.SOURCES["BEA"],"qualified_series":6,"series":data,"vintage":m.LATEST}, captured
    captured = {}
    f = fed.parse(fed_fixture(), TODAY, capture=captured)
    yield "FED", f, captured

class OriginalMacroTests(unittest.TestCase):
    def test_all_real_parsers_capture_and_normalize(self):
        out = []
        for provider, report, capture in reports():
            out += m.validate(provider,report,capture,NOW)
        self.assertEqual(len({(r["provider"],r["series"]) for r in out}),26)
        self.assertTrue(all(r["value"] and r["observed_at_utc"]==NOW.isoformat() for r in out))
        self.assertEqual({r["provider"] for r in out if r["release_date"]}, {"FED"})
        self.assertEqual({r["series"] for r in out if r["derived"]},set(tr.SPREADS))

    def test_count_drift(self):
        provider, report, captured = next(reports())
        next(iter(captured.values())).clear()
        with self.assertRaisesRegex(m.ContractError,"MACRO_COUNT"):
            m.validate(provider,report,captured,NOW)

    def test_missing_identity(self):
        provider, report, captured = next(reports())
        captured.pop(next(iter(captured)))
        with self.assertRaisesRegex(m.ContractError,"MACRO_SERIES_IDENTITY"):
            m.validate(provider,report,captured,NOW)

    def test_vintage_misrepresentation(self):
        provider, report, captured = next(reports())
        report["vintage"]="HISTORICAL_PIT"
        with self.assertRaisesRegex(m.ContractError,"MACRO_VINTAGE"):
            m.validate(provider,report,captured,NOW)

    def test_nonfinite(self):
        provider, report, captured = next(reports())
        values = next(iter(captured.values()))
        values[next(iter(values))] = Decimal("NaN")
        with self.assertRaisesRegex(m.ContractError,"MACRO_VALUE"):
            m.validate(provider,report,captured,NOW)

    def test_run_full_and_partial_isolation(self):
        inputs={p:(r,c) for p,r,c in reports()}
        def fake(name):
            def probe(session,today,*args,capture):
                report, values = inputs[name]
                capture.update(values)
                return report
            return probe
        with patch.object(bls,"probe",side_effect=fake("BLS")),patch.object(tr,"probe",side_effect=fake("TREASURY")),patch.object(bea,"probe",side_effect=fake("BEA")),patch.object(fed,"probe",side_effect=fake("FED")):
            report, rows=m.run(MagicMock(),"key",lambda:NOW)
            self.assertEqual(report["status"],"PASS")
            self.assertEqual(report["native_series"],23)
            self.assertEqual(report["normalized_series"],26)
            self.assertEqual(report["observations"],len(rows))
            self.assertNotIn('"value"',json.dumps(report))
            self.assertFalse(report["market_data_written"])
        with patch.object(bls,"probe",side_effect=fake("BLS")),patch.object(tr,"probe",side_effect=fake("TREASURY")),patch.object(bea,"probe",return_value={"status":"BLOCKED"}),patch.object(fed,"probe",side_effect=fake("FED")):
            report, rows=m.run(MagicMock(),None,lambda:NOW)
            self.assertEqual(report["status"],"NOT_READY")
            self.assertEqual(rows,[])
            self.assertEqual(report["providers"]["FED"]["status"],"PASS")

    def test_future_date_rejected(self):
        p, r, c = next(reports())
        code=next(iter(c))
        values=c[code]
        values[date(2026,12,1)] = values.pop(max(values))
        r["series"][code]["last_observation"]="2026-12-01"
        with self.assertRaisesRegex(m.ContractError,"MACRO_FUTURE"):
            m.validate(p,r,c,NOW)
