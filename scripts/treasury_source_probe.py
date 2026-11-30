"""P7A Treasury source qualification; no persistent market data."""
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests
from lxml import etree

from scripts.bls_source_probe import ContractError, require

URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
MAX_BYTES = 2_000_000
NS = {"a": "http://www.w3.org/2005/Atom",
      "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
      "d": "http://schemas.microsoft.com/ado/2007/08/dataservices"}
NOMINAL = ("BC_3MONTH", "BC_2YEAR", "BC_5YEAR", "BC_10YEAR", "BC_30YEAR")
REAL = ("TC_5YEAR", "TC_10YEAR", "TC_30YEAR")
SOURCES = {
    "nominal": ("daily_treasury_yield_curve", "DailyTreasuryYieldCurveRateData", NOMINAL),
    "real": ("daily_treasury_real_yield_curve", "DailyTreasuryRealYieldCurveRateData", REAL),
}
SPREADS = {"10y_2y_pp": ("BC_10YEAR", "BC_2YEAR"),
           "10y_3m_pp": ("BC_10YEAR", "BC_3MONTH"),
           "10y_inflation_compensation_proxy_pp": ("BC_10YEAR", "TC_10YEAR")}


def parse(raw, kind, year, today):
    require(len(raw) <= MAX_BYTES, "TREASURY_RESPONSE_CAP")
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True,
                             recover=False, huge_tree=False)
    root = etree.fromstring(raw, parser)
    require(not root.getroottree().docinfo.doctype, "TREASURY_DTD")
    require(root.tag == "{%s}feed" % NS["a"], "TREASURY_FEED")
    _, title, fields = SOURCES[kind]
    require(root.findtext("a:title", namespaces=NS) == title, "TREASURY_IDENTITY")
    require(not root.xpath("a:link[@rel='next']", namespaces=NS), "TREASURY_PAGINATION")
    entries = root.findall("a:entry", NS)
    require(len(entries) <= 366, "TREASURY_ROW_COUNT")
    out = {}
    for entry in entries:
        props = entry.findall("a:content/m:properties", NS)
        require(len(props) == 1, "TREASURY_PROPERTIES")
        props = props[0]
        dates = props.findall("d:NEW_DATE", NS)
        require(len(dates) == 1, "TREASURY_DATE")
        stamp = dates[0].text or ""
        require(re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00(?:Z)?", stamp) is not None,
                "TREASURY_DATE")
        day = date.fromisoformat(stamp[:10])
        require(day.year == year and day <= today and day.weekday() < 5, "TREASURY_DATE_RANGE")
        require(day not in out, "TREASURY_DUPLICATE_DATE")
        row = {}
        for field in fields:
            nodes = props.findall("d:" + field, NS)
            require(len(nodes) <= 1, "TREASURY_DUPLICATE_FIELD")
            if not nodes:
                row[field] = None
                continue
            node = nodes[0]
            require(len(node) == 0, "TREASURY_VALUE")
            value = (node.text or "").strip()
            null = node.get("{%s}null" % NS["m"])
            if null == "true":
                require(not value, "TREASURY_NULL_CONFLICT")
                row[field] = None
            elif not value:
                row[field] = None
            else:
                require(null in (None, "false"), "TREASURY_NULL_FLAG")
                require(len(value) <= 32 and
                        re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value) is not None,
                        "TREASURY_VALUE")
                number = Decimal(value)
                require(number.is_finite(), "TREASURY_VALUE")
                row[field] = number
        out[day] = row
    return out


def download(session, kind, year):
    data, _, _ = SOURCES[kind]
    with session.get(URL, params={"data": data, "field_tdr_date_value": str(year)},
                     timeout=(5, 25), stream=True, allow_redirects=False,
                     headers={"User-Agent": "MarketIntelligenceCloud-Research/1.0"}) as response:
        if response.status_code != 200:
            raise requests.HTTPError("Treasury HTTP error", response=response)
        raw = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            require(len(raw) + len(chunk) <= MAX_BYTES, "TREASURY_RESPONSE_CAP")
            raw.extend(chunk)
    return bytes(raw)


def summarize(values, today):
    require(len(values) >= 2, "TREASURY_INSUFFICIENT_HISTORY")
    first, last = min(values), max(values)
    require((today - last).days <= 7, "TREASURY_STALE")
    return {"observations": len(values), "first_observation": first.isoformat(),
            "last_observation": last.isoformat(), "age_days": (today-last).days}


def spreads(nominal, real):
    merged = {day: {**row, **real.get(day, {})} for day, row in nominal.items()}
    return {name: {day: row[a] - row[b] for day, row in merged.items()
                   if row.get(a) is not None and row.get(b) is not None}
            for name, (a, b) in SPREADS.items()}


def probe(session, today, *, capture=None):
    # Previous and current calendar year ensure January/holiday continuity.
    datasets, series, captured = {}, {}, {}
    for kind, (_, _, fields) in SOURCES.items():
        rows = {}
        for year in (today.year - 1, today.year):
            rows.update(parse(download(session, kind, year), kind, year, today))
        datasets[kind] = rows
        for field in fields:
            valid = {day: row[field] for day, row in rows.items() if row[field] is not None}
            captured[field] = valid
            series[field] = {**summarize(valid, today), "status": "PASS",
                             "explicit_missing": len(rows)-len(valid), "unit": "percent"}
    spread_values = spreads(datasets["nominal"], datasets["real"])
    derived = {name: {**summarize(values, today), "unit": "percentage_points"}
               for name, values in spread_values.items()}
    if capture is not None:
        capture.update(captured)
        capture.update(spread_values)
    return {"status": "PASS", "source": "US_TREASURY_OFFICIAL_XML",
            "qualified_series": len(series), "series": series,
            "derived": derived,
            "nominal_only_dates": len(datasets["nominal"].keys()-datasets["real"].keys()),
            "real_only_dates": len(datasets["real"].keys()-datasets["nominal"].keys()),
            "vintage": "LATEST_OBSERVED_NOT_HISTORICAL_PIT",
            "coverage": "OBSERVED_DATES_ONLY_NOT_FULL_CALENDAR_PROOF"}


def main():
    report = {"mode": "original_source_probe", "market_data_written": False,
              "production_schedule": "NOT_ENABLED", "status": "FAIL"}
    try:
        today = datetime.now(timezone.utc).astimezone(ZoneInfo("America/New_York")).date()
        with requests.Session() as session:
            report.update(probe(session, today))
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        if isinstance(exc, ContractError):
            report["reason"] = str(exc)
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            report["http_status"] = exc.response.status_code
            if exc.response.status_code in (401, 403, 429):
                report.update(status="BLOCKED", reason="PROVIDER_ACCESS_REFUSED")
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
