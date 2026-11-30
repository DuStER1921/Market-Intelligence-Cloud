import json
import unittest
from datetime import datetime,timezone
from unittest.mock import Mock,patch
import requests
from scripts import official_news_metadata_probe as n

NOW=datetime(2026,11,30,13,tzinfo=timezone.utc)
URLS={
    "FED_MONETARY":"https://www.federalreserve.gov/newsevents/pressreleases/monetary20261130a.htm",
    "FED_SPEECHES":"https://www.federalreserve.gov/newsevents/speech/example20261130a.htm",
    "BEA":"https://www.bea.gov/news/2026/example",
    "ECB":"https://www.ecb.europa.eu/press/pr/date/2026/html/example.en.html"
}
def fixture(*urls,published="2026-11-30"):
    return ("<rss><channel>"+"".join(
        "<item><title>Official release</title><link>"+u+"</link><pubDate>"+published+
        "</pubDate><description>DO NOT RETAIN FULL TEXT</description></item>" for u in urls
    )+"</channel></rss>").encode()

class OfficialMetadataTests(unittest.TestCase):
    def test_all_sources_and_only_metadata(self):
        for source,url in URLS.items():
            rows,q=n.select(fixture(url),source,NOW)
            self.assertEqual(set(rows[0]),n.FIELDS)
            self.assertEqual(q["eligible_entries"],1)
            self.assertNotIn("DO NOT RETAIN",json.dumps(rows))
    def test_external_and_named_paper_excluded(self):
        rows,q=n.select(fixture(URLS["ECB"],"https://example.org/press/pr/date/x",
                               "https://www.ecb.europa.eu/pub/pdf/scpwps/example.pdf"),"ECB",NOW)
        self.assertEqual((len(rows),q["excluded_entries"]),(1,2))
    def test_reject_confusing_urls(self):
        for url in ("https://www.federalreserve.gov.example.org/newsevents/speech/x",
                    "http://www.federalreserve.gov/newsevents/speech/x",
                    "https://www.federalreserve.gov:444/newsevents/speech/x",
                    "https://www.federalreserve.gov/newsevents/speech/../research/x",
                    "https://www.federalreserve.gov/newsevents/speech/%2e%2e/x"):
            self.assertFalse(n.allowed_link("FED_SPEECHES",url))
    def test_empty_eligible_fails(self):
        rows,q=n.select(fixture("https://example.org/x"),"BEA",NOW)
        self.assertEqual((rows,q["status"],q["reason"]),([],"FAIL","NEWS_NO_ELIGIBLE_FIRST_PARTY_METADATA"))
        self.assertEqual(q["link_classes"],{"other_host":1})
    def test_date_only_future_rejected(self):
        with self.assertRaisesRegex(n.m.ContractError,"FUTURE_DATE"):
            n.select(fixture(URLS["BEA"],published="2026-12-01"),"BEA",NOW)
    def test_relative_bea(self):
        rows,_=n.select(fixture("/newsreleases/example.htm"),"BEA",NOW)
        self.assertEqual(rows[0]["url"],"https://apps.bea.gov/newsreleases/example.htm")
    def test_no_article_fetches_and_no_values_logged(self):
        def fetch(session,url):
            source=next(k for k in URLS if n.m.FEEDS[k]==url)
            return fixture(URLS[source])
        with patch.object(n.m,"fetch",side_effect=fetch) as get:
            report=n.run(Mock(),lambda:NOW)
        self.assertEqual(report["status"],"PASS")
        self.assertEqual(get.call_count,4)
        self.assertNotIn("Official release",json.dumps(report))
        self.assertNotIn(URLS["BEA"],json.dumps(report))
        self.assertFalse(report["market_data_written"])
    def test_provider_failure_does_not_hide_other_sources(self):
        def fetch(session,url):
            source=next(k for k in URLS if n.m.FEEDS[k]==url)
            if source=="BEA":
                raise requests.HTTPError(response=Mock(status_code=503))
            return fixture(URLS[source])
        with patch.object(n.m,"fetch",side_effect=fetch):
            report=n.run(Mock(),lambda:NOW)
        self.assertEqual((report["status"],report["qualified_sources"]),("NOT_READY",3))
        self.assertEqual(report["providers"]["BEA"]["status"],"BLOCKED")

    def test_ecb_diagnostics_fixed_buckets_only(self):
        rows,q=n.select(fixture("https://www.ecb.europa.eu/press/key/date/2026/html/example.en.html",
                                "http://www.ecb.europa.eu/press/pr/date/2026/html/example.en.html",
                                "https://www.ecb.europa.eu/press/pr/date/2026/html/example%7E1.en.html"),
                        "ECB",NOW)
        self.assertEqual(rows,[])
        self.assertEqual(q["link_classes"],{"ecb_speech":1,"non_https":1,"percent_encoded_path":1})
        self.assertNotIn("example",json.dumps(q))

    def test_ecb_redundant_leading_slashes_only(self):
        u=URLS["ECB"]
        extra=u.replace(".eu/press",".eu//press")
        rows,q=n.select(fixture(extra,u),"ECB",NOW)
        self.assertEqual([r["url"] for r in rows],[u])
        self.assertEqual((q["normalized_links"],q["canonical_duplicates"],q["excluded_entries"]),(1,1,0))
    def test_ecb_normalization_never_expands_scope(self):
        for u in ("https://www.ecb.europa.eu//press/pr/date/../x",
                  "https://www.ecb.europa.eu//press/pr/date/%2e%2e/x",
                  "https://www.ecb.europa.eu//press/pr/date/a//b",
                  "https://www.ecb.europa.eu:444//press/pr/date/x",
                  "https://www.ecb.europa.eu//press/key/date/x",
                  "https://www.ecb.europa.eu.evil.test//press/pr/date/x"):
            self.assertEqual(n.canonical_link("ECB",u),u)
            self.assertFalse(n.allowed_link("ECB",u))
