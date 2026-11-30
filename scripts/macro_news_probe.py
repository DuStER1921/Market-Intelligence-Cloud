"""P5A: public macro/news source qualification only; no persistent market data."""
import csv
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
FRED="https://fred.stlouisfed.org/graph/fredgraph.csv"
GDELT="https://api.gdeltproject.org/api/v2/doc/doc"
# Conservative age limits in calendar days, not publication-delay guarantees.
SERIES={
    "VIXCLS":10,"DGS2":10,"DGS10":10,"DFF":10,"DTWEXBGS":14,
    "BAMLH0A0HYM2":14,"DCOILWTICO":14,"DCOILBRENTEU":14,
    "CPIAUCSL":75,"CPILFESL":75,"PCEPI":90,"PCEPILFE":90,
    "PAYEMS":75,"UNRATE":75,"ICSA":21,"INDPRO":75,"RSAFS":90,"GDPC1":180,
}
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
    require(url in {FRED,GDELT,*FEEDS.values()},"UNAPPROVED_ENDPOINT")
    with session.get(url,params=params,timeout=(5,60 if url==GDELT else 35 if url==FRED else 20),stream=True,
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

def fred_rows(raw,series,today):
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
    require(0<=age<=SERIES[series],"FRED_STALE_SERIES")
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

def probe():
    report={"mode":"source_probe","macro":{},"official_news":{},"geopolitics":{},
            "alfred":"PENDING_API_KEY_AND_VINTAGE_QUALIFICATION","consensus":"NOT_AVAILABLE",
            "production_schedule":"NOT_ENABLED","market_data_written":False}
    with requests.Session() as session:
        report["macro"],report["fred_request_health"]=fred_probe(session,now_utc().date())
        for source,url in FEEDS.items():
            def check():
                raw=fetch(session,url)
                _,quality=rss_rows(raw,source,now_utc())
                return quality
            result=guarded(check)
            if result.get("http_status") in (401,403,429):
                result.update(status="BLOCKED",reason="PROVIDER_ACCESS_REFUSED")
            report["official_news"][source]=result
        def check_gdelt():
            raw=fetch(session,GDELT,{"query":QUERY,"mode":"artlist","format":"json",
                       "timespan":"24h","maxrecords":GDELT_LIMIT,"sort":"datedesc"})
            _,quality=gdelt_rows(raw,now_utc())
            return quality
        report["geopolitics"]["GDELT_DOC"]=guarded(check_gdelt)
    groups=[report["macro"],report["official_news"],report["geopolitics"]]
    report["qualified_sources"]=sum(r["status"]=="PASS" for g in groups for r in g.values())
    report["expected_sources"]=sum(len(g) for g in groups)
    report["status"]="PASS" if report["qualified_sources"]==report["expected_sources"] else "FAIL"
    return report

if __name__=="__main__":
    result=probe()
    print(json.dumps(result,indent=2,allow_nan=False))
    raise SystemExit(0 if result["status"]=="PASS" else 1)
