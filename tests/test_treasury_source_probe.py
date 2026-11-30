import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, MagicMock
import requests

from scripts import treasury_source_probe as t

TODAY = date(2026, 11, 30)

def fixture(kind="nominal", days=("2026-11-25", "2026-11-27"), value="4.00"):
    _, title, fields = t.SOURCES[kind]
    entries = "".join(
        '<entry><content><m:properties><d:NEW_DATE>'+day+'T00:00:00</d:NEW_DATE>'+
        "".join('<d:'+f+'>'+value+'</d:'+f+'>' for f in fields)+
        '</m:properties></content></entry>' for day in days)
    return ('<feed xmlns="'+t.NS["a"]+'" xmlns:m="'+t.NS["m"]+
            '" xmlns:d="'+t.NS["d"]+'"><title>'+title+'</title>'+entries+'</feed>').encode()

class TreasuryTests(unittest.TestCase):
    def test_both_feeds(self):
        for kind in t.SOURCES:
            rows = t.parse(fixture(kind), kind, 2026, TODAY)
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(next(iter(rows.values()))), len(t.SOURCES[kind][2]))

    def test_wrong_identity(self):
        with self.assertRaisesRegex(t.ContractError, "IDENTITY"):
            t.parse(fixture("real"), "nominal", 2026, TODAY)

    def test_duplicate_dates(self):
        with self.assertRaisesRegex(t.ContractError, "DUPLICATE_DATE"):
            t.parse(fixture(days=("2026-11-25",)*2), "nominal", 2026, TODAY)

    def test_wrong_dates(self):
        for day in ("2026-12-01", "2025-11-25", "2026-11-29"):
            with self.assertRaisesRegex(t.ContractError, "DATE_RANGE"):
                t.parse(fixture(days=(day,)), "nominal", 2026, TODAY)

    def test_missing_and_negative(self):
        raw = fixture(value="-0.25").replace(b"<d:BC_3MONTH>-0.25</d:BC_3MONTH>", b"")
        rows = t.parse(raw, "nominal", 2026, TODAY)
        self.assertIsNone(rows[date(2026,11,25)]["BC_3MONTH"])
        self.assertEqual(rows[date(2026,11,25)]["BC_2YEAR"], Decimal("-0.25"))

    def test_invalid_values(self):
        for value in ("NaN", "Infinity", "abc"):
            with self.assertRaisesRegex(t.ContractError, "VALUE"):
                t.parse(fixture(value=value), "nominal", 2026, TODAY)

    def test_dtd_and_cap(self):
        with self.assertRaisesRegex(t.ContractError, "DTD"):
            t.parse(b'<!DOCTYPE feed [<!ENTITY x "1">]>'+fixture(), "nominal", 2026, TODAY)
        with self.assertRaisesRegex(t.ContractError, "CAP"):
            t.parse(b"x"*(t.MAX_BYTES+1), "nominal", 2026, TODAY)

    def test_duplicate_field(self):
        raw = fixture().replace(b"</d:BC_3MONTH>", b"</d:BC_3MONTH><d:BC_3MONTH>5</d:BC_3MONTH>")
        with self.assertRaisesRegex(t.ContractError, "DUPLICATE_FIELD"):
            t.parse(raw, "nominal", 2026, TODAY)

    def test_same_date_spreads_only(self):
        nominal = t.parse(fixture(value="4.50"), "nominal", 2026, TODAY)
        real = t.parse(fixture("real", days=("2026-11-27",), value="2.10"), "real", 2026, TODAY)
        derived = t.spreads(nominal, real)
        self.assertEqual(derived["10y_inflation_compensation_proxy_pp"],
                         {date(2026,11,27): Decimal("2.40")})
        self.assertEqual(len(derived["10y_2y_pp"]), 2)

    def test_stale(self):
        with self.assertRaisesRegex(t.ContractError, "STALE"):
            t.summarize({date(2026,10,1): 1, date(2026,10,2): 2}, TODAY)

    def test_refusal_no_retry(self):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        response.status_code = 403
        with self.assertRaises(requests.HTTPError):
            t.probe(session, TODAY)
        self.assertEqual(session.get.call_count, 1)
        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_full_probe(self):
        from unittest.mock import patch
        def download(session, kind, year):
            return fixture(kind, days=(f"{year}-11-25", f"{year}-11-26"))
        with patch.object(t, "download", side_effect=download) as get:
            result = t.probe(Mock(), TODAY)
        self.assertEqual(result["qualified_series"], 8)
        self.assertEqual(len(result["derived"]), 3)
        self.assertEqual(get.call_count, 4)
        self.assertEqual(result["vintage"], "LATEST_OBSERVED_NOT_HISTORICAL_PIT")
