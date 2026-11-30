"""P7A original-source numerical integration; in-memory only, no storage."""
import json
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests

from scripts import bls_source_probe as bls, treasury_source_probe as treasury
from scripts import bea_source_probe as bea, fed_h41_source_probe as fed
from scripts.bls_source_probe import ContractError, require

SCHEMA = "original-macro-observations-v1"
LATEST = "LATEST_OBSERVED_NOT_HISTORICAL_PIT"
CURRENT = "CURRENT_RELEASE_ONLY_NOT_HISTORICAL_PIT"
# Native source identities are separate from the existing FRED registry.
REGISTRY = {
    "BLS": {
        "CUSR0000SA0": ("cpi", "MONTHLY", "INDEX_LEVEL"),
        "CUSR0000SA0L1E": ("core_cpi", "MONTHLY", "INDEX_LEVEL"),
        "CES0000000001": ("nonfarm_payrolls", "MONTHLY", "THOUSAND_JOBS"),
        "LNS14000000": ("unemployment_rate", "MONTHLY", "PERCENT"),
    },
    "TREASURY": {
        **{key: (key.lower(), "DAILY_OBSERVED", "PERCENT")
           for key in treasury.NOMINAL + treasury.REAL},
        **{key: (key, "DAILY_OBSERVED", "PERCENTAGE_POINTS") for key in treasury.SPREADS},
    },
    "BEA": {
        "A191RX": ("real_gdp", "QUARTERLY", "MILLION_CHAINED_USD_SAAR"),
        "DPCERG": ("pce_price_index", "MONTHLY", "INDEX_LEVEL"),
        "DPCCRG": ("core_pce_price_index", "MONTHLY", "INDEX_LEVEL"),
        "A065RC": ("personal_income", "MONTHLY", "MILLION_CURRENT_USD_SAAR"),
        "DPCERC": ("personal_consumption", "MONTHLY", "MILLION_CURRENT_USD_SAAR"),
        "A067RX": ("real_disposable_income", "MONTHLY", "MILLION_CHAINED_USD_SAAR"),
    },
    "FED": {key: (key, "WEEKLY_WEDNESDAY", "MILLION_USD")
            for key in set(fed.TABLE1.values()) | set(fed.TABLE5.values())},
}
SOURCES = {"BLS": "BLS_PUBLIC_API_V1", "TREASURY": "US_TREASURY_OFFICIAL_XML",
           "BEA": "BEA_NIPA_API", "FED": "FED_BOARD_H41_CURRENT_HTML"}


def validate(provider, report, captured, observed_at):
    require(observed_at.tzinfo is not None and observed_at.utcoffset() is not None,
            "MACRO_OBSERVED_AT")
    observed_at = observed_at.astimezone(timezone.utc)
    today = observed_at.astimezone(ZoneInfo("America/New_York")).date()
    specs = REGISTRY[provider]
    require(report.get("status") == "PASS" and report.get("source") == SOURCES[provider],
            "MACRO_SOURCE_STATUS")
    vintage = CURRENT if provider == "FED" else LATEST
    require(report.get("vintage") == vintage, "MACRO_VINTAGE")
    metadata = dict(report["series"])
    native = len(specs) - (len(treasury.SPREADS) if provider == "TREASURY" else 0)
    require(report.get("qualified_series") == native and len(metadata) == native,
            "MACRO_NATIVE_COUNT")
    if provider == "TREASURY":
        derived = report.get("derived", {})
        require(set(derived) == set(treasury.SPREADS) and not set(derived) & set(metadata),
                "MACRO_DERIVED_IDENTITY")
        metadata.update(derived)
    require(set(captured) == set(specs) == set(metadata), "MACRO_SERIES_IDENTITY")
    release = date.fromisoformat(report["release_date"]) if provider == "FED" else None
    if release is not None:
        require(release <= today, "MACRO_RELEASE_FUTURE")
    rows = []
    for code in sorted(specs):
        concept, frequency, unit = specs[code]
        values = captured[code]
        info = metadata[code]
        require(bool(values) and info.get("observations") == len(values), "MACRO_COUNT")
        require(info.get("status") == "PASS" or
                (provider == "TREASURY" and code in treasury.SPREADS), "MACRO_SERIES_STATUS")
        require(all(type(day) is date for day in values), "MACRO_PERIOD_TYPE")
        first, last = min(values), max(values)
        if provider == "FED":
            require(first == last == date.fromisoformat(report["observation_date"]) and
                    1 <= (release-last).days <= 3, "MACRO_FED_DATE")
        else:
            require(first.isoformat() == info.get("first_observation") and
                    last.isoformat() == info.get("last_observation"), "MACRO_BOUNDS")
        for day, value in sorted(values.items()):
            require(day <= today, "MACRO_FUTURE")
            require((frequency != "MONTHLY" or day.day == 1) and
                    (frequency != "QUARTERLY" or (day.day == 1 and day.month in (1,4,7,10))) and
                    (frequency != "WEEKLY_WEDNESDAY" or day.weekday() == 2) and
                    (frequency != "DAILY_OBSERVED" or day.weekday() < 5), "MACRO_PERIOD")
            require(type(value) in (Decimal, int) and Decimal(value).is_finite(), "MACRO_VALUE")
            rows.append({"schema": SCHEMA, "provider": provider, "series": code,
                         "concept": concept, "frequency": frequency, "unit": unit,
                         "period_date": day.isoformat(), "value": format(Decimal(value), "f"),
                         "observed_at_utc": observed_at.isoformat(),
                         "release_date": release.isoformat() if release else None,
                         "vintage": vintage,
                         "derived": provider == "TREASURY" and code in treasury.SPREADS})
    return rows


def run(session, key, clock=lambda: datetime.now(timezone.utc)):
    # Separate failures, no retries, no fallback, no storage, no raw logging.
    probes = {"BLS": bls.probe, "TREASURY": treasury.probe, "BEA": bea.probe, "FED": fed.probe}
    report = {"mode": "original_macro_in_memory_integration", "schema": SCHEMA,
              "production_schedule": "NOT_ENABLED", "market_data_written": False,
              "providers": {}}
    all_rows = []
    for name, fn in probes.items():
        captured = {}
        try:
            today = clock().astimezone(ZoneInfo("America/New_York")).date()
            if name == "BEA":
                source = fn(session, today, key, capture=captured)
            else:
                source = fn(session, today, capture=captured)
            if source.get("status") != "PASS":
                report["providers"][name] = {"status": "BLOCKED"}
                continue
            rows = validate(name, source, captured, clock())
            all_rows.extend(rows)
            report["providers"][name] = {"status": "PASS", "native_series": source["qualified_series"],
                                         "normalized_series": len(captured), "observations": len(rows),
                                         "missing_values_inferred": False}
        except Exception as exc:
            detail = {"status": "FAIL", "error_type": type(exc).__name__}
            if isinstance(exc, ContractError):
                # Only static contract reasons, not raw response text.
                detail["reason"] = str(exc)
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                detail["http_status"] = exc.response.status_code
                if exc.response.status_code in (401,403,429,500,502,503,504):
                    detail["status"] = "BLOCKED"
            report["providers"][name] = detail
    report["status"] = "PASS" if all(x["status"] == "PASS" for x in report["providers"].values()) else "NOT_READY"
    report["normalized_series"] = len({(r["provider"], r["series"]) for r in all_rows})
    report["observations"] = len(all_rows)
    report["native_series"] = sum(x.get("native_series", 0) for x in report["providers"].values())
    # A partial result cannot be mistaken for a complete snapshot.
    return report, all_rows if report["status"] == "PASS" else []


def main():
    with requests.Session() as session:
        report, _ = run(session, os.environ.get("BEA_API_KEY"))
    print(json.dumps(report, indent=2, allow_nan=False))
    return 0 if report["status"] == "PASS" else 1

if __name__ == "__main__":
    raise SystemExit(main())
