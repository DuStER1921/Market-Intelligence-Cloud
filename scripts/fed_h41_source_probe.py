"""P7A: original Fed Board H.4.1 release qualification; no storage."""
import json
import re
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import requests
from lxml import html
from scripts.bls_source_probe import ContractError, require

URL = "https://www.federalreserve.gov/releases/h41/current/"
MAX_BYTES = 2_000_000
DATE = r"[A-Za-z]{3,9}\.?\s+\d{1,2},\s+\d{4}"
TABLE1 = {
    "securities held outright": "securities_held_outright",
    "reverse repurchase agreements": "reverse_repo_total",
    "u.s. treasury, general account": "treasury_general_account",
    "treasury, general account": "treasury_general_account",
    "reserve balances with federal reserve banks": "reserve_balances",
}
TABLE5 = {
    "securities held outright": "securities_held_outright",
    "reverse repurchase agreements": "reverse_repo_total",
    "u.s. treasury, general account": "treasury_general_account",
    "treasury, general account": "treasury_general_account",
    "total assets": "total_assets",
}

def norm(value):
    return " ".join(value.split())

def label(value):
    return re.sub(r"\s*\d+$", "", norm(value)).casefold()

def parse_date(text):
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(norm(text).replace(".", ""), fmt).date()
        except ValueError:
            pass
    raise ContractError("FED_DATE_FORMAT")

def integer(value):
    value = norm(value)
    require(re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)", value) is not None,
            "FED_VALUE")
    require(len(value) <= 20, "FED_VALUE")
    return int(value.replace(",", ""))

def rows(table):
    return [[norm(" ".join(c.itertext())) for c in row.xpath("./th|./td")]
            for row in table.xpath(".//tr")
            if row.xpath("ancestor::table[1]")[0] == table]

def parse(raw, today, *, capture=None):
    require(len(raw) <= MAX_BYTES, "FED_RESPONSE_CAP")
    root = html.fromstring(raw, parser=html.HTMLParser(no_network=True, recover=True))
    page = norm(" ".join(root.itertext()))
    require("Factors Affecting Reserve Balances" in page and "H.4.1" in page,
            "FED_RELEASE_IDENTITY")
    require("Millions of dollars" in page, "FED_UNIT")
    release_dates = {parse_date(x) for x in re.findall(r"Release Date:\s*("+DATE+")", page)}
    require(len(release_dates) == 1, "FED_RELEASE_DATE")
    released = release_dates.pop()
    require(0 <= (today-released).days <= 10, "FED_RELEASE_STALE_OR_FUTURE")
    found = {1: {}, 5: {}}
    observation_dates = set()
    for table in root.xpath("//table"):
        rr = rows(table)
        if not rr:
            continue
        # Identify the layout from semantic column headings, not table order.
        header = norm(" ".join(" ".join(row) for row in rr[:6])).casefold()
        if "averages of daily figures" in header and "wednesday" in header:
            kind, specs, col = 1, TABLE1, 4
        elif "eliminations from consolidation" in header and "wednesday" in header:
            kind, specs, col = 5, TABLE5, 2
        else:
            continue
        matching = [row for row in rr if row and label(row[0]) in specs]
        if not matching:
            continue
        dates = re.findall(r"Wednesday\s+("+DATE+")",
                           norm(" ".join(" ".join(row) for row in rr[:6])), re.I)
        require(bool(dates), "FED_WEDNESDAY_HEADER")
        observed = parse_date(dates[0])
        require(observed.weekday() == 2 and 1 <= (released-observed).days <= 3,
                "FED_OBSERVATION_DATE")
        observation_dates.add(observed)
        for row in matching:
            key = specs[label(row[0])]
            require(len(row) == 5, "FED_COLUMN_COUNT")
            require(key not in found[kind], "FED_DUPLICATE_ROW")
            found[kind][key] = integer(row[col])
    require(len(observation_dates) == 1, "FED_OBSERVATION_ALIGNMENT")
    require(set(found[1]) == set(TABLE1.values()) and
            set(found[5]) == set(TABLE5.values()), "FED_SERIES_COVERAGE")
    for key in set(found[1]) & set(found[5]):
        require(found[1][key] == found[5][key], "FED_CROSS_TABLE_MISMATCH")
    values = {**found[1], **found[5]}
    require(values["total_assets"] > 0 and values["securities_held_outright"] > 0 and
            values["securities_held_outright"] <= values["total_assets"], "FED_ASSET_LEVEL")
    observed = observation_dates.pop()
    if capture is not None:
        capture.update({key: {observed: value} for key, value in values.items()})
    return {"status": "PASS", "source": "FED_BOARD_H41_CURRENT_HTML",
            "qualified_series": len(values), "observation_date": observed.isoformat(),
            "release_date": released.isoformat(), "release_age_days": (today-released).days,
            "frequency": "WEEKLY_WEDNESDAY_LEVEL", "unit": "USD_MILLION",
            "cross_table_checks": 3,
            "series": {key: {"status": "PASS", "observations": 1}
                       for key in sorted(values)},
            "reverse_repo_scope": "TOTAL_NOT_DOMESTIC_ON_RRP",
            "vintage": "CURRENT_RELEASE_ONLY_NOT_HISTORICAL_PIT"}

def probe(session, today, *, capture=None):
    with session.get(URL, timeout=(5, 35), stream=True, allow_redirects=False,
                     headers={"User-Agent": "MarketIntelligenceCloud-Research/1.0"}) as response:
        if response.status_code != 200:
            raise requests.HTTPError("Fed HTTP error", response=response)
        raw = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            require(len(raw)+len(chunk) <= MAX_BYTES, "FED_RESPONSE_CAP")
            raw.extend(chunk)
    return parse(bytes(raw), today, capture=capture)

def main():
    report = {"mode": "original_source_probe", "status": "FAIL",
              "production_schedule": "NOT_ENABLED", "market_data_written": False}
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
            elif exc.response.status_code in (500, 502, 503, 504):
                report.update(status="BLOCKED", reason="PROVIDER_TEMPORARILY_UNAVAILABLE")
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
