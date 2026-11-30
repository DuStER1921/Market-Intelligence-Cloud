"""P5A source/time semantics and privacy tests. No network."""
import json
import unittest
from datetime import datetime, date, timezone
from unittest.mock import Mock
from scripts import macro_news_probe as m

NOW=datetime(2026,11,29,20,0,tzinfo=timezone.utc)
TODAY=NOW.date()

class MacroNewsTests(unittest.TestCase):
    def test_fred_latest_vintage_and_missing_values(self):
        rows,q=m.fred_rows(b"observation_date,DGS10\n2026-11-24,4.1\n2026-11-25,4.2\n2026-11-26,.\n","DGS10",TODAY)
        self.assertEqual(rows[-1],("2026-11-25","4.2"))
        self.assertEqual((q["missing_values"],q["vintage"]),(1,"LATEST_NOT_POINT_IN_TIME"))

    def test_fred_stale(self):
        with self.assertRaisesRegex(m.ContractError,"FRED_STALE_SERIES"):
            m.fred_rows(b"DATE,DGS10\n2026-10-01,4\n2026-10-02,4\n","DGS10",TODAY)

    def test_fred_duplicates(self):
        with self.assertRaisesRegex(m.ContractError,"FRED_DATE_GRID"):
            m.fred_rows(b"DATE,DGS10\n2026-11-27,4\n2026-11-27,4\n","DGS10",TODAY)

    def test_fred_future(self):
        with self.assertRaisesRegex(m.ContractError,"FRED_DATE_GRID"):
            m.fred_rows(b"DATE,DGS10\n2026-11-27,4\n2026-11-30,4\n","DGS10",TODAY)

    def test_negative_and_nonfinite(self):
        self.assertEqual(m.number("-0.5"),"-0.5")
        for value in ("NaN","inf","1e999",""):
            with self.assertRaises(m.ContractError):
                m.number(value)

    def test_rss_timestamp_not_observed(self):
        raw=b'<rss><channel><item><title>Test release</title><link>https://example.org/a</link><pubDate>Fri, 27 Nov 2026 08:30:00 -0500</pubDate></item></channel></rss>'
        rows,q=m.rss_rows(raw,"BLS",NOW)
        self.assertEqual(rows[0]["published"],"2026-11-27T13:30:00+00:00")
        self.assertEqual(rows[0]["observed_at"],NOW.isoformat())
        self.assertEqual(q["with_source_timestamp"],1)
        self.assertNotIn("Test release",json.dumps(q))

    def test_atom_updated_is_not_publication(self):
        raw=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Test</title><link href="https://example.org/a"/><updated>2026-11-28T12:00:00Z</updated></entry></feed>'
        rows,q=m.rss_rows(raw,"ECB",NOW)
        self.assertIsNone(rows[0]["published"])
        self.assertEqual(q["without_source_timestamp"],1)

    def test_unknown_timezone_and_date_only(self):
        self.assertEqual(m.source_time("2026-11-28",NOW),("2026-11-28","DATE_ONLY"))
        self.assertEqual(m.source_time("2026-11-28T12:30:00",NOW),(None,"TIMEZONE_UNKNOWN"))

    def test_future_timestamp(self):
        with self.assertRaisesRegex(m.ContractError,"NEWS_FUTURE_TIME"):
            m.source_time("2026-12-01T12:00:00Z",NOW)

    def test_xml_entity_rejection(self):
        with self.assertRaisesRegex(m.ContractError,"XML_DECLARATION_FORBIDDEN"):
            m.rss_rows(b'<!DOCTYPE rss [<!ENTITY x "test">]><rss/>',"BLS",NOW)

    def test_news_link_is_metadata_not_arbitrary_fetch(self):
        for url in ("file:///tmp/test","https://user:pass@example.org/a","javascript:alert(1)"):
            with self.assertRaises(m.ContractError):
                m.source_url(url)
        session=Mock()
        with self.assertRaisesRegex(m.ContractError,"UNAPPROVED_ENDPOINT"):
            m.fetch(session,"https://example.org/a")
        session.get.assert_not_called()

    def test_gdelt_distinguishes_seen_and_publication(self):
        raw=json.dumps({"articles":[{"url":"https://example.org/a","title":"Test","seendate":"20261129T190000Z"}]}).encode()
        rows,q=m.gdelt_rows(raw,NOW)
        self.assertIsNone(rows[0]["published"])
        self.assertEqual(rows[0]["provider_seen_at"],"2026-11-29T19:00:00+00:00")
        self.assertEqual(q["coverage"],"QUERY_SAMPLE_ONLY")

    def test_gdelt_cap_is_not_complete_history(self):
        articles=[{"url":"https://example.org/"+str(i),"title":"Test","seendate":"20261129T190000Z"} for i in range(m.GDELT_LIMIT)]
        _,q=m.gdelt_rows(json.dumps({"articles":articles}).encode(),NOW)
        self.assertTrue(q["response_at_cap"])

    def test_gdelt_stale_rejected(self):
        raw=b'{"articles":[{"url":"https://example.org/a","title":"Test","seendate":"20261101T190000Z"}]}'
        with self.assertRaisesRegex(m.ContractError,"GDELT_SEEN_WINDOW"):
            m.gdelt_rows(raw,NOW)

    def test_fred_batch_column_order_and_independent_validation(self):
        raw=b"observation_date,DGS10,DGS2\n2026-10-01,4,3\n2026-10-02,4,3\n2026-11-27,,3.2\n"
        q=m.fred_batch(raw,("DGS2","DGS10"),TODAY)
        self.assertEqual(q["DGS2"]["status"],"PASS")
        self.assertEqual(q["DGS10"]["reason"],"FRED_STALE_SERIES")

    def test_fred_batch_rejects_missing_or_duplicate_column(self):
        for raw in (b"DATE,DGS2\n2026-11-27,3\n",b"DATE,DGS2,DGS2\n2026-11-27,3,3\n"):
            with self.assertRaisesRegex(m.ContractError,"FRED_BATCH_HEADER"):
                m.fred_batch(raw,("DGS2","DGS10"),TODAY)

    def test_fred_groups_cover_all_series_without_overlap(self):
        flat=[s for group in m.FRED_GROUPS for s in group]
        self.assertEqual(len(flat),len(set(flat)))
        self.assertEqual(set(flat),set(m.SERIES))

    def test_fred_timeout_circuit_preserves_unqualified_series(self):
        import requests
        from unittest.mock import patch
        with patch.object(m,"fetch",side_effect=requests.ReadTimeout) as get:
            q,h=m.fred_probe(Mock(),TODAY)
        self.assertEqual(get.call_count,2)
        self.assertEqual(set(q),set(m.SERIES))
        self.assertTrue(h["circuit_open"])
        self.assertEqual(q["GDPC1"]["status"],"BLOCKED")
        self.assertFalse(any(v["status"]=="PASS" for v in q.values()))

    def test_bea_relative_link_and_explicit_permalink(self):
        raw=b'<rss><channel><item><title>Release</title><link>/news/test</link></item><item><title>Other</title><guid isPermaLink="true">https://www.bea.gov/news/other</guid></item></channel></rss>'
        rows,q=m.rss_rows(raw,"BEA",NOW)
        self.assertEqual(rows[0]["url"],"https://apps.bea.gov/news/test")
        self.assertEqual(rows[1]["url"],"https://www.bea.gov/news/other")
        self.assertEqual(q["entries"],2)

    def test_bea_invalid_guid_and_network_relative_link_rejected(self):
        for fields in ({"link":"//example.org/a"},{"link":"\\example.org/a"},{"permalink_guid":None}):
            with self.assertRaises(m.ContractError):
                m.rss_url(fields,"BEA")
        raw=b'<rss><channel><item><title>Release</title><guid isPermaLink="false">https://www.bea.gov/news/test</guid></item></channel></rss>'
        with self.assertRaisesRegex(m.ContractError,"NEWS_LINK_MISSING"):
            m.rss_rows(raw,"BEA",NOW)

    def test_guarded_does_not_expose_payload(self):
        result=m.guarded(lambda: (_ for _ in ()).throw(ValueError("secret provider payload")))
        self.assertEqual(result,{"status":"FAIL","error_type":"ValueError"})

if __name__=="__main__":
    unittest.main()
