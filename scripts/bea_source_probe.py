"""Manual original BEA NIPA source qualification, no storage."""
import json
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import requests
from scripts.bls_source_probe import ContractError, require

URL = "https://apps.bea.gov/api/data/"
MAX_BYTES = 4_000_000
TABLES = {
    "T10106": ("Q", {"A191RX": ("real_gdp", "gross domestic product", "chained dollars", "1")}),
    "T20804": ("M", {"DPCERG": ("pce_price_index", "personal consumption expenditures", "fisher price index", "1"),
                     "DPCCRG": ("core_pce_price_index", "pce excluding food and energy", "fisher price index", "25")}),
    "T20600": ("M", {"A065RC": ("personal_income", "personal income", "current dollars", "1"),
                     "DPCERC": ("personal_consumption", "personal consumption expenditures", "current dollars", "29"),
                     "A067RX": ("real_disposable_income", "total, billions of chained", "chained dollars", "37")}),
}

def period(label, frequency, startyear, today):
    match = re.fullmatch(r"(\d{4})M(0[1-9]|1[0-2])" if frequency == "M"
                         else r"(\d{4})Q([1-4])", label or "")
    require(match is not None, "BEA_PERIOD")
    year, part = map(int, match.groups())
    require(startyear <= year <= today.year, "BEA_YEAR")
    month = part if frequency == "M" else (part-1)*3+1
    day = date(year, month, 1)
    require(day <= today, "BEA_FUTURE")
    return day

def parse(raw, table, today, startyear, *, capture=None):
    body = json.loads(raw)["BEAAPI"]
    require(isinstance(body, dict), "BEA_BODY")
    results = body.get("Results")
    if isinstance(results, dict) and "Error" in results:
        raise ContractError("BEA_API_REJECTED")
    require(isinstance(results, dict), "BEA_RESULTS")
    frequency, specs = TABLES[table]
    rows = results.get("Data")
    require(isinstance(rows, list) and 0 < len(rows) <= 10000, "BEA_ROWS")
    selected = {code: {} for code in specs}
    metadata = {}
    for row in rows:
        require(isinstance(row, dict) and row.get("TableName") == table, "BEA_TABLE")
        code = row.get("SeriesCode")
        if code not in specs:
            continue
        name, description, metric, expected_line = specs[code]
        desc = row.get("LineDescription", "")
        metric_name = row.get("METRIC_NAME", "")
        line = row.get("LineNumber", "")
        unit = row.get("CL_UNIT", "")
        multiplier = str(row.get("UNIT_MULT", ""))
        require(isinstance(desc, str) and description in desc.lower(), "BEA_DESCRIPTION")
        require(isinstance(metric_name, str) and metric == metric_name.strip().lower(), "BEA_METRIC")
        require(isinstance(line, str) and re.fullmatch(r"\d+", line) is not None
                and (expected_line is None or line == expected_line), "BEA_LINE")
        require(isinstance(unit, str) and unit.strip().lower() == "level" and
                multiplier == ("0" if metric == "fisher price index" else "6"), "BEA_UNIT")
        meta = (line, metric_name, unit, multiplier)
        require(code not in metadata or metadata[code] == meta, "BEA_METADATA_CHANGE")
        metadata[code] = meta
        day = period(row.get("TimePeriod"), frequency, startyear, today)
        require(day not in selected[code], "BEA_DUPLICATE")
        value = row.get("DataValue")
        if value in ("", "(NA)", "(NM)", "(D)", "---", "--"):
            selected[code][day] = None
            continue
        require(isinstance(value, str) and len(value) <= 64 and
                re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", value) is not None,
                "BEA_VALUE")
        number = Decimal(value.replace(",", ""))
        require(number.is_finite() and number > 0, "BEA_VALUE")
        selected[code][day] = number
    report = {}
    for code, rows in selected.items():
        valid = [day for day, val in rows.items() if val is not None]
        require(len(valid) >= 2, "BEA_INSUFFICIENT_HISTORY")
        first, last = min(valid), max(valid)
        require((today-last).days <= (75 if frequency == "M" else 180), "BEA_STALE")
        expected = ((last.year-first.year)*12+last.month-first.month)//(1 if frequency=="M" else 3)+1
        line, metric, unit, multiplier = metadata[code]
        report[code] = {"status": "PASS", "concept": specs[code][0], "table": table,
                        "frequency": frequency, "line": line, "metric": metric,
                        "unit": unit, "unit_multiplier": multiplier, "observations": len(valid),
                        "explicit_missing": len(rows)-len(valid),
                        "unavailable_periods_between_first_last": expected-len(valid),
                        "first_observation": first.isoformat(), "last_observation": last.isoformat(),
                        "age_days": (today-last).days}
    if capture is not None:
        capture.update({code: {day: value for day, value in rows.items() if value is not None}
                        for code, rows in selected.items()})
    return report

def probe(session, today, key, *, capture=None):
    if not isinstance(key, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", key):
        return {"status": "BLOCKED", "reason": "BEA_API_KEY_MISSING_OR_INVALID"}
    startyear = today.year-2
    series = {}; captured = {}
    for table, (freq, _) in TABLES.items():
        try:
            series.update(fetch_table(session, today, key, startyear, table, freq, capture=captured))
        except (requests.RequestException, ContractError, ValueError, KeyError, TypeError) as exc:
            exc.bea_table = table
            raise
    if capture is not None:
        capture.update(captured)
    return {"status": "PASS", "source": "BEA_NIPA_API", "qualified_series": len(series),
            "series": series, "vintage": "LATEST_OBSERVED_NOT_HISTORICAL_PIT"}

def fetch_table(session, today, key, startyear, table, freq, *, capture=None):
    with session.get(URL, params={"UserID": key, "method": "GetData", "DataSetName": "NIPA",
                    "TableName": table, "Frequency": freq,
                    "Year": ",".join(map(str, range(startyear, today.year+1))),
                    "ResultFormat": "JSON"}, timeout=(5, 35), stream=True,
                    allow_redirects=False) as response:
        if response.status_code != 200:
            raise requests.HTTPError("BEA HTTP error", response=response)
        raw = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            require(len(raw)+len(chunk) <= MAX_BYTES, "BEA_RESPONSE_CAP")
            raw.extend(chunk)
    return parse(bytes(raw), table, today, startyear, capture=capture)

def main():
    report = {"mode": "original_source_probe", "status": "FAIL",
              "production_schedule": "NOT_ENABLED", "market_data_written": False}
    try:
        today = datetime.now(timezone.utc).astimezone(ZoneInfo("America/New_York")).date()
        with requests.Session() as session:
            report.update(probe(session, today, os.environ.get("BEA_API_KEY")))
    except Exception as exc:
        report["error_type"] = type(exc).__name__
        if getattr(exc, "bea_table", None) in TABLES:
            report["failed_table"] = exc.bea_table
        if isinstance(exc, ContractError):
            report["reason"] = str(exc)
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            report["http_status"] = exc.response.status_code
            if exc.response.status_code in (401, 403, 429):
                report.update(status="BLOCKED", reason="PROVIDER_ACCESS_REFUSED")
            elif exc.response.status_code in (500, 502, 503, 504):
                report.update(status="BLOCKED", reason="PROVIDER_TEMPORARILY_UNAVAILABLE")
    # Never emit exception strings, URLs, raw responses, or keys.
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
