"""P5A source/time semantics and privacy tests. No network."""
import json
import unittest
from datetime import datetime, date, timezone
from unittest.mock import Mock, patch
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

    def api_body(self):
        stamp=TODAY.isoformat()
        return {"realtime_start":stamp,"realtime_end":stamp,"units":"lin",
                "output_type":1,"sort_order":"asc","order_by":"observation_date",
                "offset":0,"count":2,"observations":[
                    {"date":"2026-11-25","value":"4.2","realtime_start":stamp,"realtime_end":stamp},
                    {"date":"2026-11-27","value":"4.3","realtime_start":stamp,"realtime_end":stamp}]}

    def test_fred_api_native_vintage(self):
        q=m.fred_api_rows(json.dumps(self.api_body()).encode(),"DGS10",TODAY,date(2025,1,1))
        self.assertEqual((q["observations"],q["vintage"],q["vintage_date"]),
                         (2,"AS_OF_DATE_NOT_INTRADAY_POINT_IN_TIME",TODAY.isoformat()))

    def test_fred_api_rejects_truncated_or_transformed(self):
        for key,value in (("count",3),("units","pch"),("offset",1),("realtime_start","2020-01-01")):
            b=self.api_body();b[key]=value
            with self.assertRaises(m.ContractError):
                m.fred_api_rows(json.dumps(b).encode(),"DGS10",TODAY,date(2025,1,1))

    def test_fred_api_rejects_wrong_row_vintage(self):
        b=self.api_body();b["observations"][0]["realtime_end"]="2020-01-01"
        with self.assertRaisesRegex(m.ContractError,"FRED_API_ROW_VINTAGE"):
            m.fred_api_rows(json.dumps(b).encode(),"DGS10",TODAY,date(2025,1,1))

    def test_missing_key_no_network(self):
        with patch.object(m,"fetch") as fetch:
            q,h=m.fred_api_probe(Mock(),TODAY,"")
        fetch.assert_not_called()
        self.assertEqual(h["requests_attempted"],0)
        self.assertEqual(len(q),18)
        self.assertTrue(all(v["reason"]=="FRED_API_KEY_REQUIRED" for v in q.values()))

    def test_fred_api_uses_official_host_only(self):
        def provider_response(session,url,params):
            b=self.api_body()
            series=params["series_id"]
            dates={"monthly":("2026-09-01","2026-10-01"),
                   "quarterly":("2026-07-01","2026-10-01"),
                   "weekly":("2026-11-14","2026-11-21")}.get(m.observation_frequency(series))
            if dates:
                for row,day in zip(b["observations"],dates):
                    row["date"]=day
            return json.dumps(b).encode()
        with patch.object(m,"fetch",side_effect=provider_response) as fetch:
            q,h=m.fred_api_probe(Mock(),TODAY,"a"*32)
        self.assertEqual(h["requests_attempted"],18)
        self.assertTrue(all(v["status"]=="PASS" for v in q.values()))
        for call in fetch.call_args_list:
            self.assertEqual(call.args[1],m.FRED_API)
            self.assertEqual(call.args[2]["realtime_start"],TODAY.isoformat())
            self.assertNotIn("frequency",call.args[2])
            self.assertEqual(call.args[2]["observation_start"],
                             m.observation_start(call.args[2]["series_id"],TODAY).isoformat())

    def test_observation_start_respects_native_frequency(self):
        asof=date(2026,11,30)
        self.assertEqual(m.observation_start("DGS10",asof),date(2023,11,26))
        self.assertEqual(m.observation_start("ICSA",asof),date(2023,11,26))
        for series in m.MONTHLY:
            self.assertEqual(m.observation_start(series,asof),date(2023,11,1))
        self.assertEqual(m.observation_start("GDPC1",asof),date(2023,10,1))
        # No incident-date special cases: year/quarter transitions use same rule.
        other=date(2028,3,3)
        start=other-m.timedelta(days=1100)
        self.assertEqual(m.observation_start("CPIAUCSL",other),start.replace(day=1))
        self.assertEqual(m.observation_start("GDPC1",other),
                         start.replace(month=1+3*((start.month-1)//3),day=1))

    def test_native_monthly_and_quarterly_boundary_observations(self):
        for series in sorted(m.MONTHLY|m.QUARTERLY):
            with self.subTest(series=series):
                start=m.observation_start(series,TODAY)
                b=self.api_body()
                b["observations"][0]["date"]=start.isoformat()
                b["observations"][1]["date"]="2026-10-01"
                q=m.fred_api_rows(json.dumps(b).encode(),series,TODAY,start)
                self.assertEqual(q["first_observation"],start.isoformat())
                self.assertEqual(q["observations"],2)

    def test_native_period_rejects_bad_labels_and_out_of_range(self):
        for series,invalid,reason in (
            ("CPIAUCSL","2026-10-02","FRED_API_NATIVE_PERIOD_LABEL"),
            ("GDPC1","2026-08-01","FRED_API_NATIVE_PERIOD_LABEL"),
            ("CPIAUCSL","2023-10-01","FRED_API_OBSERVATION_RANGE"),
            ("GDPC1","2023-07-01","FRED_API_OBSERVATION_RANGE"),
            ("GDPC1","2027-01-01","FRED_API_OBSERVATION_RANGE"),
            ("DGS10","2020-01-01","FRED_API_OBSERVATION_RANGE")):
            with self.subTest(series=series,invalid=invalid):
                b=self.api_body()
                b["observations"][0]["date"]=invalid
                b["observations"][1]["date"]="2026-10-01" if series in m.MONTHLY|m.QUARTERLY else "2026-11-27"
                with self.assertRaisesRegex(m.ContractError,reason):
                    m.fred_api_rows(json.dumps(b).encode(),series,TODAY,m.observation_start(series,TODAY))

    def test_failed_range_diagnostics_are_date_only(self):
        b=self.api_body()
        b["observations"][0]["date"]="2020-01-01"
        details={}
        with self.assertRaisesRegex(m.ContractError,"FRED_API_OBSERVATION_RANGE"):
            m.fred_api_rows(json.dumps(b).encode(),"DGS10",TODAY,date(2023,1,1),details)
        self.assertEqual(details,{"received_first":"2020-01-01","received_last":"2026-11-27",
                                  "before_start":1,"after_end":0})

    def test_fred_api_transport_circuit(self):
        import requests
        with patch.object(m,"fetch",side_effect=requests.ReadTimeout) as fetch:
            q,h=m.fred_api_probe(Mock(),TODAY,"a"*32)
        self.assertEqual(fetch.call_count,2)
        self.assertTrue(h["circuit_open"])
        self.assertEqual(q["GDPC1"]["status"],"BLOCKED")

    def test_fred_api_refusal_no_retries_or_secret(self):
        import requests
        error=requests.HTTPError("key=a-secret",response=Mock(status_code=403))
        with patch.object(m,"fetch",side_effect=error) as fetch:
            q,h=m.fred_api_probe(Mock(),TODAY,"a"*32)
        self.assertEqual(fetch.call_count,1)
        self.assertTrue(h["circuit_open"])
        self.assertNotIn("secret",json.dumps(q))

    def test_core_profile_does_not_fake_full_pass(self):
        with patch.object(m,"fred_api_probe",return_value=({s:{"status":"PASS"} for s in m.SERIES},{})), \
             patch.object(m,"fetch",return_value=b"") as fetch, \
             patch.object(m,"rss_rows",return_value=([],{"status":"PASS"})):
            r=m.probe("core")
        self.assertEqual(fetch.call_count,4)
        self.assertEqual(r["core_gate"],{"qualified":22,"expected":22,"status":"PASS"})
        self.assertEqual(r["extended_gate"]["status"],"NOT_RUN")
        self.assertEqual(r["full_gate"]["status"],"NOT_QUALIFIED")
        self.assertEqual(r["status"],"PASS")

    def test_extended_failure_does_not_call_core(self):
        import requests
        error=requests.HTTPError("refusal",response=Mock(status_code=403))
        with patch.object(m,"fred_api_probe") as fred,patch.object(m,"fetch",side_effect=error) as fetch:
            r=m.probe("extended")
        fred.assert_not_called()
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(r["core_gate"]["status"],"NOT_RUN")
        self.assertEqual(r["status"],"FAIL")
        self.assertEqual(r["official_news"]["BLS"]["status"],"BLOCKED")

    def test_all_requires_every_source(self):
        with patch.object(m,"fred_api_probe",return_value=({s:{"status":"PASS"} for s in m.SERIES},{})), \
             patch.object(m,"fetch",return_value=b""), \
             patch.object(m,"rss_rows",return_value=([],{"status":"PASS"})), \
             patch.object(m,"gdelt_rows",side_effect=m.ContractError("GDELT_SCHEMA")):
            r=m.probe("all")
        self.assertEqual(r["core_gate"]["status"],"PASS")
        self.assertEqual(r["full_gate"]["qualified"],23)
        self.assertEqual(r["status"],"FAIL")

    def test_guarded_does_not_expose_payload(self):
        result=m.guarded(lambda: (_ for _ in ()).throw(ValueError("secret provider payload")))
        self.assertEqual(result,{"status":"FAIL","error_type":"ValueError"})

if __name__=="__main__":
    unittest.main()
