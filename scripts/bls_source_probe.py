"""P7A: qualify original BLS public-domain numerical series; no storage."""
import json
import re
from datetime import datetime, date, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import requests

URL="https://api.bls.gov/publicAPI/v1/timeseries/data/"
SERIES={"CUSR0000SA0":"CPIAUCSL","CUSR0000SA0L1E":"CPILFESL",
        "CES0000000001":"PAYEMS","LNS14000000":"UNRATE"}
MAX_BYTES=1_000_000

class ContractError(ValueError):
    pass

def require(ok,reason):
    if not ok:
        raise ContractError(reason)

def parse(raw,today,startyear,*,capture=None):
    body=json.loads(raw)
    require(isinstance(body,dict) and body.get("status")=="REQUEST_SUCCEEDED","BLS_REQUEST_STATUS")
    items=body.get("Results",{}).get("series")
    require(isinstance(items,list) and len(items)==len(SERIES),"BLS_SERIES_COVERAGE")
    result={}; captured={}
    for item in items:
        name=item.get("seriesID")
        require(name in SERIES and name not in result,"BLS_SERIES_IDENTITY")
        rows=item.get("data")
        require(isinstance(rows,list) and 0<len(rows)<=39,"BLS_ROW_COUNT")
        seen=set();values={};missing=annual=0
        for row in rows:
            year=row.get("year");period=row.get("period")
            require(isinstance(year,str) and re.fullmatch(r"[0-9]{4}",year)
                    and startyear<=int(year)<=today.year,"BLS_YEAR")
            require(isinstance(period,str) and re.fullmatch(r"M(?:0[1-9]|1[0-3])",period),"BLS_PERIOD")
            require((year,period) not in seen,"BLS_DUPLICATE_PERIOD")
            seen.add((year,period))
            if period=="M13":
                annual+=1
                continue
            day=date(int(year),int(period[1:]),1)
            require(day<=today,"BLS_FUTURE_PERIOD")
            value=row.get("value")
            if value in ("","-","."):
                missing+=1
                continue
            require(isinstance(value,str) and len(value)<=64 and
                    re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)",value),"BLS_VALUE")
            require(Decimal(value).is_finite() and Decimal(value)>=0,"BLS_VALUE")
            values[day]=value
        require(len(values)>=2,"BLS_INSUFFICIENT_HISTORY")
        last=max(values);first=min(values)
        require((today-last).days<=75,"BLS_STALE")
        expected_months=(last.year-first.year)*12+last.month-first.month+1
        captured[name]={day:Decimal(value) for day,value in values.items()}
        result[name]={"status":"PASS","concept_reference":SERIES[name],"observations":len(values),
                      "explicit_missing":missing,"unavailable_months_between_first_last":expected_months-len(values),
                      "annual_averages_excluded":annual,"first_observation":first.isoformat(),
                      "last_observation":last.isoformat(),"age_days":(today-last).days}
    require(set(result)==set(SERIES),"BLS_SERIES_COVERAGE")
    if capture is not None:
        capture.update(captured)
    return result

def probe(session,today,*,capture=None):
    startyear=today.year-2
    payload={"seriesid":list(SERIES),"startyear":str(startyear),"endyear":str(today.year)}
    # One documented public API request, no retries, alternate hosts or RSS fallback.
    with session.post(URL,json=payload,timeout=(5,35),stream=True,allow_redirects=False,
                      headers={"User-Agent":"MarketIntelligenceCloud-Research/1.0"}) as response:
        if response.status_code!=200:
            raise requests.HTTPError("BLS HTTP error",response=response)
        chunks=[];size=0
        for chunk in response.iter_content(chunk_size=65536):
            size+=len(chunk)
            require(size<=MAX_BYTES,"BLS_RESPONSE_CAP")
            chunks.append(chunk)
    return {"status":"PASS","source":"BLS_PUBLIC_API_V1","qualified_series":4,
            "series":parse(b"".join(chunks),today,startyear,capture=capture),
            "vintage":"LATEST_OBSERVED_NOT_HISTORICAL_PIT","market_data_written":False}

def main():
    report={"mode":"original_source_probe","production_schedule":"NOT_ENABLED","market_data_written":False}
    try:
        with requests.Session() as session:
            today=datetime.now(timezone.utc).astimezone(ZoneInfo("America/New_York")).date()
            report.update(probe(session,today))
    except Exception as exc:
        report.update(status="FAIL",error_type=type(exc).__name__)
        if isinstance(exc,ContractError):
            report["reason"]=str(exc)
        if isinstance(exc,requests.HTTPError) and exc.response is not None:
            report["http_status"]=exc.response.status_code
            if exc.response.status_code in (401,403,429):
                report.update(status="BLOCKED",reason="PROVIDER_ACCESS_REFUSED")
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
