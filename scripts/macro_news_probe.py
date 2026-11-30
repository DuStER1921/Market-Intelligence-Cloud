"""P5A: public macro/news source qualification only; no persistent market data."""
import argparse
import csv
import os
from zoneinfo import ZoneInfo
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urljoin
from xml.etree import ElementTree
import requests

UTC=timezone.utc
MAX_BYTES=4_000_000
FRED="https://fred.stlouisfed.org/graph/fredgraph.csv" # legacy diagnostic only
FRED_API="https://api.stlouisfed.org/fred/series/observations"
CORE_FEEDS=("FED_MONETARY","FED_SPEECHES","BEA","ECB")
PROFILES=("core","extended","all")
FRED_LIMIT=1200
GDELT="https://api.gdeltproject.org/api/v2/doc/doc"
# Conservative age limits in calendar days, not publication-delay guarantees.
SERIES={
    "VIXCLS":10,"DGS2":10,"DGS10":10,"DFF":10,"DTWEXBGS":14,
    "BAMLH0A0HYM2":14,"DCOILWTICO":14,"DCOILBRENTEU":14,
    "CPIAUCSL":75,"CPILFESL":75,"PCEPI":90,"PCEPILFE":90,
    "PAYEMS":75,"UNRATE":75,"ICSA":21,"INDPRO":75,"RSAFS":90,"GDPC1":180,
}
# Explicit native observation labels. Never request a frequency conversion.
MONTHLY=frozenset(("CPIAUCSL","CPILFESL","PCEPI","PCEPILFE","PAYEMS","UNRATE","INDPRO","RSAFS"))
QUARTERLY=frozenset(("GDPC1",))

def observation_frequency(series):
    require(series in SERIES,"UNKNOWN_SERIES")
    return "monthly" if series in MONTHLY else "quarterly" if series in QUARTERLY else "weekly" if series=="ICSA" else "daily"

def observation_start(series,asof):
    start=asof-timedelta(days=1100)
    frequency=observation_frequency(series)
    if frequency=="monthly":
        return start.replace(day=1)
    if frequency=="quarterly":
        return start.replace(month=1+3*((start.month-1)//3),day=1)
    return start

# Group only like frequencies; no resampling, aggregation or forward filling.
FRED_GROUPS=(
    ("VIXCLS","DGS2","DGS10","DFF"),
    ("DTWEXBGS","BAMLH0A0HYM2","DCOILWTICO","DCOILBRENTEU"),
    ("CPIAUCSL","CPILFESL","PCEPI","PCEPILFE","PAYEMS","UNRATE","INDPRO","RSAFS"),
    ("ICSA",),
    ("GDPC1",),
)
FEEDS={
    "FED_MONETARY":"https://www.federalreserve.gov/feeds/press_monetary.xml",
    "FED_SPEECHES":"https://www.federalreserve.gov/feeds/speeches.xml",
    "BLS":"https://www.bls.gov/feed/bls_latest.rss",
    "BEA":"https://apps.bea.gov/rss/rss.xml",
    "ECB":"https://www.ecb.europa.eu/rss/press.html",
}
QUERY='("central bank" OR inflation OR tariffs OR sanctions OR "oil prices" OR "crypto regulation" OR "trade war" OR ceasefire)'
GDELT_LIMIT=250

class ContractError(ValueError):
    pass

def require(ok,code):
    if not ok:
        raise ContractError(code)

def now_utc():
    return datetime.now(UTC)

def aware(value):
    require(isinstance(value,datetime) and value.tzinfo is not None,"NAIVE_CLOCK")
    return value.astimezone(UTC)

def fetch(session,url,params=None):
    # Fixed endpoints only; do not dereference article URLs or follow redirects.
    require(url in {FRED,FRED_API,GDELT,*FEEDS.values()},"UNAPPROVED_ENDPOINT")
    with session.get(url,params=params,timeout=(5,60 if url==GDELT else 35 if url in (FRED,FRED_API) else 20),stream=True,
                     allow_redirects=False,headers={"User-Agent":"MarketIntelligenceCloud-Research/1.0"}) as response:
        if response.status_code!=200:
            raise requests.HTTPError("provider HTTP failure",response=response)
        chunks=[];total=0
        for chunk in response.iter_content(chunk_size=65536):
            total+=len(chunk)
            require(total<=MAX_BYTES,"RESPONSE_SIZE_CAP")
            chunks.append(chunk)
        return b"".join(chunks)

def number(text):
    require(isinstance(text,str) and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)",text) is not None
            and len(text)<=64,"INVALID_MACRO_NUMBER")
    try:
        value=Decimal(text)
    except InvalidOperation:
        raise ContractError("INVALID_MACRO_NUMBER") from None
    require(value.is_finite(),"INVALID_MACRO_NUMBER")
    return text

def fred_rows(raw,series,today,require_fresh=True):
    require(series in SERIES,"UNKNOWN_SERIES")
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
    header=next(reader,[])
    require(header in (["observation_date",series],["DATE",series]),"FRED_HEADER")
    rows=[];seen=set();previous=None;missing=0
    for row in reader:
        require(len(row)==2,"FRED_ROW_SCHEMA")
        day=date.fromisoformat(row[0])
        require(day.isoformat()==row[0] and day<=today and day not in seen
                and (previous is None or day>previous),"FRED_DATE_GRID")
        seen.add(day);previous=day
        if row[1] in ("","."):
            missing+=1;continue
        rows.append((day.isoformat(),number(row[1])))
    require(len(rows)>=2,"FRED_INSUFFICIENT_HISTORY")
    age=(today-date.fromisoformat(rows[-1][0])).days
    require(age>=0 and (not require_fresh or age<=SERIES[series]),"FRED_STALE_SERIES")
    return rows,{"status":"PASS","observations":len(rows),"missing_values":missing,
                 "first_observation":rows[0][0],"last_observation":rows[-1][0],
                 "age_calendar_days":age,"vintage":"LATEST_NOT_POINT_IN_TIME"}

def fred_batch(raw,series,today):
    require(len(series)>0 and len(set(series))==len(series) and set(series)<=set(SERIES),"UNKNOWN_SERIES")
    reader=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""))
    header=next(reader,[])
    require(len(header)==len(series)+1 and header[0] in ("observation_date","DATE")
            and set(header[1:])==set(series),"FRED_BATCH_HEADER")
    columns={s:header.index(s) for s in series}
    buffers={s:io.StringIO(newline="") for s in series}
    writers={s:csv.writer(buf,lineterminator="\n") for s,buf in buffers.items()}
    for s,w in writers.items():
        w.writerow(("observation_date",s))
    for row in reader:
        require(len(row)==len(header),"FRED_BATCH_ROW_SCHEMA")
        for s,w in writers.items():
            w.writerow((row[0],row[columns[s]]))
    # Validate independently: a stale series cannot mark a healthy series as failed.
    return {s:guarded(lambda s=s:fred_rows(buffers[s].getvalue().encode(),s,today)[1]) for s in series}

def fred_probe(session,today):
    results={};attempts=0;consecutive_transport_failures=0;stop=False
    start=(today-timedelta(days=1100)).isoformat()
    for series in FRED_GROUPS:
        if stop:
            results.update({s:{"status":"BLOCKED","reason":"FRED_CIRCUIT_OPEN"} for s in series})
            continue
        attempts+=1
        try:
            raw=fetch(session,FRED,{"id":",".join(series),
                "cosd":",".join([start]*len(series)),"coed":",".join([today.isoformat()]*len(series))})
            results.update(fred_batch(raw,series,today))
            consecutive_transport_failures=0
        except Exception as exc:
            failure=guarded(lambda: (_ for _ in ()).throw(exc))
            results.update({s:dict(failure) for s in series})
            if isinstance(exc,(requests.Timeout,requests.ConnectionError)):
                consecutive_transport_failures+=1
            else:
                consecutive_transport_failures=0
            stop=consecutive_transport_failures>=2 or (
                isinstance(exc,requests.HTTPError) and exc.response is not None
                and exc.response.status_code in (401,403,429))
    return results,{"requests_attempted":attempts,"planned_requests":len(FRED_GROUPS),
                    "circuit_open":stop,"method":"FREQUENCY_GROUPED_CSV"}

def fred_api_rows(raw,series,asof,start,diagnostics=None,require_fresh=True):
    body=json.loads(raw)
    require(isinstance(body,dict),"FRED_API_SCHEMA")
    stamp=asof.isoformat()
    require(body.get("realtime_start")==stamp and body.get("realtime_end")==stamp,
            "FRED_API_VINTAGE_MISMATCH")
    require(body.get("units")=="lin" and body.get("output_type")==1
            and body.get("sort_order")=="asc" and body.get("order_by")=="observation_date",
            "FRED_API_TRANSFORM_MISMATCH")
    rows=body.get("observations")
    require(isinstance(rows,list) and type(body.get("count")) is int
            and body["count"]==len(rows) and body.get("offset")==0
            and 0<len(rows)<=FRED_LIMIT,"FRED_API_INCOMPLETE_RESPONSE")
    frequency=observation_frequency(series)
    # Collect date-only diagnostics before range validation. No response bodies,
    # observation values or credentials in public reports.
    days=[]
    for row in rows:
        require(isinstance(row,dict) and isinstance(row.get("date"),str)
                and isinstance(row.get("value"),str),"FRED_API_ROW_SCHEMA")
        day=date.fromisoformat(row["date"])
        require(day.isoformat()==row["date"],"FRED_API_DATE_FORMAT")
        days.append(day)
    if diagnostics is not None:
        diagnostics.update(received_first=min(days).isoformat(),received_last=max(days).isoformat(),
                           before_start=sum(d<start for d in days),after_end=sum(d>asof for d in days))
    buffer=io.StringIO(newline="")
    writer=csv.writer(buffer,lineterminator="\n")
    writer.writerow(("observation_date",series))
    for row,day in zip(rows,days):
        require(start<=day<=asof,"FRED_API_OBSERVATION_RANGE")
        if frequency in ("monthly","quarterly"):
            require(day.day==1 and (frequency!="quarterly" or day.month in (1,4,7,10)),
                    "FRED_API_NATIVE_PERIOD_LABEL")
        first=date.fromisoformat(row["realtime_start"])
        last=date.fromisoformat(row["realtime_end"])
        require(first<=asof<=last,"FRED_API_ROW_VINTAGE")
        writer.writerow((row["date"],row["value"]))
    _,q=fred_rows(buffer.getvalue().encode(),series,asof,require_fresh=require_fresh)
    q.update(vintage="AS_OF_DATE_NOT_INTRADAY_POINT_IN_TIME",
             vintage_date=stamp,provider="FRED_API_V1",
             freshness_policy="CORE" if require_fresh else "HISTORICAL_NOT_GATED")
    return q

def fred_api_probe(session,asof,key,series_ids=None,capture=None,require_fresh=True):
    series_ids=tuple(SERIES) if series_ids is None else tuple(series_ids)
    require(bool(series_ids) and len(set(series_ids))==len(series_ids) and set(series_ids)<=set(SERIES),"UNKNOWN_SERIES")
    health={"method":"FRED_API_V1","requests_attempted":0,
            "planned_requests":len(series_ids),"circuit_open":False}
    if not isinstance(key,str) or re.fullmatch(r"[a-z0-9]{32}",key) is None:
        reason="FRED_API_KEY_REQUIRED" if not key else "FRED_API_KEY_FORMAT"
        return {s:{"status":"BLOCKED","reason":reason} for s in series_ids},health
    results={};failures=0
    for series in series_ids:
        if health["circuit_open"]:
            results[series]={"status":"BLOCKED","reason":"FRED_API_CIRCUIT_OPEN"}
            continue
        health["requests_attempted"]+=1
        start=observation_start(series,asof)
        details={"frequency":observation_frequency(series),"requested_start":start.isoformat(),
                 "requested_end":asof.isoformat()}
        try:
            raw=fetch(session,FRED_API,{"series_id":series,"api_key":key,"file_type":"json",
                "observation_start":start.isoformat(),"observation_end":asof.isoformat(),
                "realtime_start":asof.isoformat(),"realtime_end":asof.isoformat(),
                "units":"lin","output_type":1,"sort_order":"asc","limit":FRED_LIMIT,"offset":0})
            results[series]=fred_api_rows(raw,series,asof,start,details,require_fresh=require_fresh)
            if capture is not None:
                body=json.loads(raw)
                fields=("realtime_start","realtime_end","units","output_type","sort_order","order_by","offset","count")
                capture[series]={"observed_at":now_utc().isoformat(),
                    "response":{**{k:body[k] for k in fields},
                        "observations":[{k:row[k] for k in ("date","value","realtime_start","realtime_end")}
                                        for row in body["observations"]]}}
            failures=0
        except Exception as exc:
            results[series]=guarded(lambda: (_ for _ in ()).throw(exc))
            http=results[series].get("http_status")
            if isinstance(exc,(requests.Timeout,requests.ConnectionError)) or http in (500,502,503,504):
                failures+=1
            else:
                failures=0
            # 400 may be an invalid key or request; preserve failure, stop the batch
            # rather than submit the same broken credentials/contract repeatedly.
            health["circuit_open"]=failures>=2 or http in (400,401,403,429)
        results[series].update(details)
    return results,health

def source_url(value):
    require(isinstance(value,str) and 1<=len(value)<=4096 and not any(c.isspace() for c in value),"NEWS_URL")
    url=urlsplit(value)
    require(url.scheme in ("http","https") and bool(url.hostname) and not url.username and not url.password,"NEWS_URL")
    return value

def rss_url(fields,source):
    value=fields.get("link")
    if not value:
        value=fields.get("permalink_guid")
    require(isinstance(value,str) and bool(value),"NEWS_LINK_MISSING")
    # Only BEA's relative links are resolved, using its declared feed URL.
    # Do not treat a non-permalink GUID as a URL.
    if source=="BEA" and not urlsplit(value).scheme:
        require(not value.startswith("//") and "\\" not in value and not any(c.isspace() for c in value),
                "NEWS_RELATIVE_URL")
        value=urljoin(FEEDS[source],value)
        require(urlsplit(value).hostname=="apps.bea.gov","NEWS_RELATIVE_URL")
    return source_url(value)

def title_text(value):
    require(isinstance(value,str),"NEWS_TITLE")
    title=" ".join(value.split())
    require(0<len(title)<=2000,"NEWS_TITLE")
    return title

def source_time(value,observed):
    # Never attach a timezone to a date-only or naive source timestamp.
    if not value:
        return None,"MISSING"
    value=value.strip()
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",value):
        date.fromisoformat(value)
        return value,"DATE_ONLY"
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError:
        try:
            parsed=parsedate_to_datetime(value)
        except (ValueError,TypeError,OverflowError):
            return None,"UNPARSEABLE"
    if parsed.tzinfo is None:
        return None,"TIMEZONE_UNKNOWN"
    stamp=aware(parsed)
    require(stamp<=aware(observed)+timedelta(minutes=5),"NEWS_FUTURE_TIME")
    return stamp.isoformat(),"TIMESTAMP"

def localname(tag):
    return tag.rsplit("}",1)[-1]

def rss_rows(raw,source,observed):
    require(source in FEEDS,"UNKNOWN_FEED")
    # Refuse DTD/entity declarations rather than parse untrusted XML expansion.
    require(b"<!DOCTYPE" not in raw.upper() and b"<!ENTITY" not in raw.upper(),"XML_DECLARATION_FORBIDDEN")
    root=ElementTree.fromstring(raw)
    require(localname(root.tag) in ("rss","feed","RDF"),"RSS_ROOT")
    items=[e for e in root.iter() if localname(e.tag) in ("item","entry")]
    require(0<len(items)<=1000,"RSS_ITEM_COUNT")
    rows=[];seen=set()
    for item in items:
        fields={}
        for e in item:
            key=localname(e.tag)
            if key=="link":
                link=e.attrib.get("href") or "".join(e.itertext()).strip()
                if link and e.attrib.get("rel","alternate")=="alternate":
                    fields.setdefault("link",link)
            elif key=="guid" and e.attrib.get("isPermaLink","").lower()=="true":
                fields.setdefault("permalink_guid","".join(e.itertext()).strip())
            elif key in ("title","pubDate","published","date"):
                fields.setdefault(key,"".join(e.itertext()).strip())
        link=rss_url(fields,source)
        title=title_text(fields.get("title"))
        # Atom updated is not publication; do not silently substitute it.
        stamp,precision=source_time(fields.get("pubDate") or fields.get("published") or fields.get("date"),observed)
        identity=(link,stamp,precision)
        if identity in seen:
            continue
        seen.add(identity)
        rows.append({"source":source,"url":link,"title":title,
                     "published":stamp,"published_precision":precision,"observed_at":aware(observed).isoformat()})
    return rows,{"status":"PASS","entries":len(rows),"duplicate_entries":len(items)-len(rows),
                 "with_source_timestamp":sum(r["published_precision"]=="TIMESTAMP" for r in rows),
                 "without_source_timestamp":sum(r["published_precision"]!="TIMESTAMP" for r in rows),
                 "coverage":"ROLLING_FEED_NOT_COMPLETE_HISTORY"}

def gdelt_rows(raw,observed):
    body=json.loads(raw)
    require(isinstance(body,dict) and isinstance(body.get("articles"),list),"GDELT_SCHEMA")
    articles=body["articles"]
    require(0<len(articles)<=GDELT_LIMIT,"GDELT_SAMPLE_COUNT")
    rows=[];seen=set()
    for article in articles:
        require(isinstance(article,dict),"GDELT_ARTICLE_SCHEMA")
        url=source_url(article.get("url"));title=title_text(article.get("title"))
        stamp=article.get("seendate")
        require(isinstance(stamp,str) and re.fullmatch(r"[0-9]{8}T[0-9]{6}Z",stamp),"GDELT_SEEN_TIME")
        dt=datetime.strptime(stamp,"%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
        require(aware(observed)-timedelta(hours=26)<=dt<=aware(observed)+timedelta(minutes=5),"GDELT_SEEN_WINDOW")
        if (url,stamp) in seen:
            continue
        seen.add((url,stamp))
        rows.append({"source":"GDELT_DOC","url":url,"title":title,"provider_seen_at":dt.isoformat(),
                     "published":None,"observed_at":aware(observed).isoformat()})
    return rows,{"status":"PASS","entries":len(rows),"duplicate_entries":len(articles)-len(rows),
                 "response_at_cap":len(articles)==GDELT_LIMIT,"coverage":"QUERY_SAMPLE_ONLY",
                 "time_semantics":"GDELT_SEEN_NOT_PUBLICATION","publication_time":"UNKNOWN"}

def guarded(fn):
    try:
        return fn()
    except Exception as exc:
        result={"status":"FAIL","error_type":type(exc).__name__}
        if isinstance(exc,ContractError):
            result["reason"]=str(exc)
        if isinstance(exc,requests.HTTPError) and exc.response is not None:
            result["http_status"]=exc.response.status_code
        return result

def gate(results):
    return {"qualified":sum(v["status"]=="PASS" for v in results),
            "expected":len(results),
            "status":"PASS" if all(v["status"]=="PASS" for v in results) else
                     "NOT_RUN" if all(v["status"]=="NOT_RUN" for v in results) else "NOT_QUALIFIED"}

def probe(profile="core"):
    require(profile in PROFILES,"INVALID_PROFILE")
    report={"mode":"source_probe","profile":profile,
            "macro":{s:{"status":"NOT_RUN"} for s in SERIES},
            "official_news":{s:{"status":"NOT_RUN"} for s in FEEDS},
            "geopolitics":{"GDELT_DOC":{"status":"NOT_RUN"}},
            "alfred":"HISTORICAL_VINTAGE_QUALIFICATION_PENDING","consensus":"NOT_AVAILABLE",
            "production_schedule":"NOT_ENABLED","market_data_written":False}
    with requests.Session() as session:
        if profile in ("core","all"):
            asof=now_utc().astimezone(ZoneInfo("America/Chicago")).date()
            report["macro"],report["fred_request_health"]=fred_api_probe(session,asof,os.environ.get("FRED_API_KEY","").strip())
        sources=CORE_FEEDS if profile=="core" else ("BLS",) if profile=="extended" else tuple(FEEDS)
        for source in sources:
            def check():
                raw=fetch(session,FEEDS[source])
                _,quality=rss_rows(raw,source,now_utc())
                return quality
            result=guarded(check)
            if result.get("http_status") in (401,403,429):
                result.update(status="BLOCKED",reason="PROVIDER_ACCESS_REFUSED")
            report["official_news"][source]=result
        if profile in ("extended","all"):
            def check_gdelt():
                raw=fetch(session,GDELT,{"query":QUERY,"mode":"artlist","format":"json",
                           "timespan":"24h","maxrecords":GDELT_LIMIT,"sort":"datedesc"})
                _,quality=gdelt_rows(raw,now_utc())
                return quality
            result=guarded(check_gdelt)
            if result.get("http_status") in (401,403,429):
                result.update(status="BLOCKED",reason="PROVIDER_ACCESS_REFUSED")
            report["geopolitics"]["GDELT_DOC"]=result
    core=[*report["macro"].values(),*(report["official_news"][s] for s in CORE_FEEDS)]
    extended=[report["official_news"]["BLS"],report["geopolitics"]["GDELT_DOC"]]
    report["core_gate"]=gate(core)
    report["extended_gate"]=gate(extended)
    report["full_gate"]=gate(core+extended)
    report["qualified_sources"]=report["full_gate"]["qualified"]
    report["expected_sources"]=report["full_gate"]["expected"]
    selected={"core":core,"extended":extended,"all":core+extended}[profile]
    report["selected_gate"]=gate(selected)
    report["status"]="PASS" if report["selected_gate"]["status"]=="PASS" else "FAIL"
    return report

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--profile",choices=PROFILES,default="core")
    result=probe(parser.parse_args().profile)
    print(json.dumps(result,indent=2,allow_nan=False))
    raise SystemExit(0 if result["status"]=="PASS" else 1)
