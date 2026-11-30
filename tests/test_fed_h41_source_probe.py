import unittest
from datetime import date
from unittest.mock import MagicMock
import requests
from scripts import fed_h41_source_probe as f

TODAY = date(2026, 11, 30)
# Synthetic numerical values, independently specified HTML layout from release headings.
def fixture():
    return b"""<html><body><h1>Factors Affecting Reserve Balances - H.4.1</h1>
    <p>Release Date: November 27, 2026</p><p>Millions of dollars</p>
    <table><tr><th>Reserve Bank credit</th><th colspan="3">Averages of daily figures</th><th rowspan="2">Wednesday<br>Nov 25, 2026</th></tr>
    <tr><th></th><th>Week ended Nov 25, 2026</th><th colspan="2">Change from week ended</th></tr>
    <tr><th>Securities held outright<sup>1</sup></th><td>5,100</td><td>1</td><td>2</td><td>5,200</td></tr></table>
    <table><tr><th>Reserve Bank credit</th><th colspan="3">Averages of daily figures</th><th>Wednesday Nov 25, 2026</th></tr>
    <tr><th>Reverse repurchase agreements<sup>12</sup></th><td>350</td><td>1</td><td>2</td><td>330</td></tr>
    <tr><th>U.S. Treasury, General Account</th><td>920</td><td>1</td><td>2</td><td>900</td></tr>
    <tr><th>Reserve balances with Federal Reserve Banks</th><td>3,100</td><td>1</td><td>2</td><td>3,000</td></tr></table>
    <table><tr><th>Assets, liabilities, and capital</th><th>Eliminations from consolidation</th><th>Wednesday Nov 25, 2026</th><th colspan="2">Change since</th></tr>
    <tr><th>Securities held outright<sup>1</sup></th><td></td><td>5,200</td><td>1</td><td>2</td></tr>
    <tr><th>Total assets</th><td>(0)</td><td>6,700</td><td>1</td><td>2</td></tr></table>
    <table><tr><th>Assets, liabilities, and capital</th><th>Eliminations from consolidation</th><th>Wednesday Nov 25, 2026</th><th colspan="2">Change since</th></tr>
    <tr><th>Reverse repurchase agreements<sup>12</sup></th><td></td><td>330</td><td>1</td><td>2</td></tr>
    <tr><th>U.S. Treasury, General Account</th><td></td><td>900</td><td>1</td><td>2</td></tr></table>
    <table><tr><th>Other table</th><th>Wednesday Nov 25, 2026</th></tr><tr><th>Total assets</th><td>9,999</td></tr></table>
    </body></html>"""

class FedTests(unittest.TestCase):
    def test_current_release(self):
        report = f.parse(fixture(), TODAY)
        self.assertEqual(report["qualified_series"], 5)
        self.assertEqual(report["cross_table_checks"], 3)
        self.assertEqual(report["observation_date"], "2026-11-25")
        self.assertEqual(report["release_date"], "2026-11-27")
        self.assertEqual(report["reverse_repo_scope"], "TOTAL_NOT_DOMESTIC_ON_RRP")
        self.assertEqual(report["series"]["total_assets"]["observations"], 1)

    def test_cross_table_mismatch(self):
        raw = fixture().replace(b"<td>5,200</td><td>1</td>", b"<td>5,201</td><td>1</td>")
        with self.assertRaisesRegex(f.ContractError, "CROSS_TABLE"):
            f.parse(raw, TODAY)

    def test_duplicate(self):
        raw = fixture().replace(b"<tr><th>Total assets</th>", b"<tr><th>Total assets</th><td>(0)</td><td>6,700</td><td>1</td><td>2</td></tr><tr><th>Total assets</th>", 1)
        with self.assertRaisesRegex(f.ContractError, "DUPLICATE"):
            f.parse(raw, TODAY)

    def test_missing(self):
        raw = fixture().replace(b"Reserve balances with Federal Reserve Banks", b"Unknown")
        with self.assertRaisesRegex(f.ContractError, "COVERAGE"):
            f.parse(raw, TODAY)

    def test_wrong_column(self):
        raw = fixture().replace(b"<td>6,700</td><td>1</td>", b"<td>6,700</td>")
        with self.assertRaisesRegex(f.ContractError, "COLUMN_COUNT"):
            f.parse(raw, TODAY)

    def test_release_date(self):
        for d in (b"November 10, 2026", b"December 1, 2026"):
            with self.assertRaisesRegex(f.ContractError, "STALE_OR_FUTURE"):
                f.parse(fixture().replace(b"November 27, 2026", d), TODAY)

    def test_observation_date(self):
        with self.assertRaisesRegex(f.ContractError, "OBSERVATION_DATE"):
            f.parse(fixture().replace(b"Nov 25, 2026", b"Nov 26, 2026"), TODAY)

    def test_unit(self):
        with self.assertRaisesRegex(f.ContractError, "UNIT"):
            f.parse(fixture().replace(b"Millions of dollars", b"Billions of dollars"), TODAY)

    def test_values(self):
        for v in ("NaN", "-1", "1,23", ""):
            with self.assertRaisesRegex(f.ContractError, "VALUE"):
                f.integer(v)

    def test_cap(self):
        with self.assertRaisesRegex(f.ContractError, "CAP"):
            f.parse(b"x"*(f.MAX_BYTES+1), TODAY)

    def test_refusal(self):
        session = MagicMock()
        session.get.return_value.__enter__.return_value.status_code = 403
        with self.assertRaises(requests.HTTPError):
            f.probe(session, TODAY)
        self.assertEqual(session.get.call_count, 1)
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_full_probe(self):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [fixture()]
        self.assertEqual(f.probe(session, TODAY)["status"], "PASS")
        self.assertEqual(session.get.call_count, 1)

    def test_html_recovery_keeps_semantic_guards(self):
        raw = fixture().replace(b"<h1>", b"</div><h1>", 1)
        self.assertEqual(f.parse(raw, TODAY)["status"], "PASS")
        with self.assertRaisesRegex(f.ContractError, "CROSS_TABLE"):
            f.parse(raw.replace(b"<td>5,200</td><td>1</td>", b"<td>5,201</td><td>1</td>"), TODAY)

    def test_official_treasury_label_variant(self):
        raw = fixture().replace(b"U.S. Treasury, General Account", b"Treasury, General Account")
        self.assertEqual(f.parse(raw, TODAY)["qualified_series"], 5)
