"""Qualify first-party official RSS metadata only; no storage or article fetches."""
import json
from datetime import date, datetime, timezone
from urllib.parse import urlsplit, urlunsplit
import requests

from scripts import macro_news_probe as m

RIGHTS = {
    "FED_MONETARY": "https://www.federalreserve.gov/disclaimer.htm",
    "FED_SPEECHES": "https://www.federalreserve.gov/disclaimer.htm",
    "BEA": "https://www.bea.gov/about/policies-and-information/linking",
    "ECB": "https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html",
}
# Scope intentionally narrower than the rolling RSS feeds. Speech titles and
# links are metadata only; no speech text, working papers or named-author documents.
PATHS = {
    "FED_MONETARY": {"www.federalreserve.gov": ("/newsevents/pressreleases/monetary",)},
    "FED_SPEECHES": {"www.federalreserve.gov": ("/newsevents/speech/",)},
    "BEA": {"www.bea.gov": ("/news/", "/newsreleases/"),
            "apps.bea.gov": ("/news/", "/newsreleases/")},
    "ECB": {"www.ecb.europa.eu": ("/press/pr/date/",)},
}
FIELDS = {"source","url","title","published","published_precision","observed_at"}

def canonical_link(source,value):
    # Only remove redundant leading slashes in the path of the exact ECB HTTPS
    # origin. Never decode percent escapes, resolve dot segments or change origin.
    u=urlsplit(m.source_url(value))
    if (source=="ECB" and u.scheme=="https" and
            u.hostname=="www.ecb.europa.eu" and u.port in (None,443) and
            u.path.startswith("//") and
            u.path.lstrip("/").startswith("press/pr/date/")):
        path="/"+u.path.lstrip("/")
        if (not any(x in path for x in ("%", "\\", "//")) and
                not any(x in (".","..") for x in path.split("/"))):
            return urlunsplit(u._replace(path=path))
    return value

def allowed_link(source, value):
    url = urlsplit(m.source_url(value))
    path = url.path
    return (url.scheme == "https" and url.port in (None,443) and
            not any(x in path for x in ("%", "\\", "//")) and
            not any(x in (".","..") for x in path.split("/")) and
            any(path.startswith(prefix) and len(path)>len(prefix)
                for prefix in PATHS[source].get(url.hostname, ())))

def diagnostic(source,rows):
    # Fixed buckets only; never log article links, headlines, or arbitrary path strings.
    counts={}
    for row in rows:
        u=urlsplit(row["url"])
        if u.hostname not in PATHS[source]:
            key="other_host"
        elif u.scheme!="https":
            key="non_https"
        elif "%" in u.path:
            key="percent_encoded_path"
        elif u.port not in (None,443) or "\\" in u.path or "//" in u.path or any(x in (".","..") for x in u.path.split("/")):
            key="unsafe_path_or_port"
        elif any(u.path.startswith(x) for x in PATHS[source][u.hostname]):
            key="allowed_path"
        elif source=="ECB":
            key=next((label for prefix,label in (
                ("/press/pr/","ecb_press_release_other"),("/press/stats/","ecb_statistics"),
                ("/press/key/","ecb_speech"),("/press/inter/","ecb_interview"),
                ("/press/accounts/","ecb_accounts"),("/press/govcdec/","ecb_governing_council"),
                ("/press/press_conference/","ecb_press_conference"),("/press/","ecb_other_press"))
                if u.path.startswith(prefix)),"other_path")
        else:
            key="other_path"
        counts[key]=counts.get(key,0)+1
    return counts

def select(raw,source,observed):
    m.require(source in RIGHTS,"NEWS_RIGHTS_SCOPE")
    rows,quality=m.rss_rows(raw,source,observed)
    eligible=[]; normalized=0; seen=set(); canonical_duplicates=0
    for row in rows:
        m.require(set(row)==FIELDS and row["source"]==source,"NEWS_METADATA_FIELDS")
        original=row["url"]
        link=canonical_link(source,original)
        if not allowed_link(source,link):
            continue
        normalized+=int(link!=original)
        row={**row,"url":link}
        identity=(link,row["published"],row["published_precision"])
        if identity in seen:
            canonical_duplicates+=1
            continue
        seen.add(identity)
        if row["published_precision"]=="DATE_ONLY":
            m.require(date.fromisoformat(row["published"])<=observed.date(),"NEWS_FUTURE_DATE")
        eligible.append(row)
    return eligible,{"status":"PASS" if eligible else "FAIL",
                     **({} if eligible else {"reason":"NEWS_NO_ELIGIBLE_FIRST_PARTY_METADATA",
                                             "link_classes":diagnostic(source,rows)}),"feed_entries":quality["entries"],
                     "eligible_entries":len(eligible),"excluded_entries":len(rows)-len(eligible)-canonical_duplicates,
                     "normalized_links":normalized,"canonical_duplicates":canonical_duplicates,
                     "duplicate_entries":quality["duplicate_entries"],
                     "with_source_timestamp":sum(r["published_precision"]=="TIMESTAMP" for r in eligible),
                     "without_source_timestamp":sum(r["published_precision"]!="TIMESTAMP" for r in eligible),
                     "scope":"FIRST_PARTY_TITLE_LINK_PUBLICATION_METADATA_ONLY",
                     "coverage":"FILTERED_ROLLING_FEED_NOT_COMPLETE_HISTORY"}

def run(session,clock=lambda:datetime.now(timezone.utc)):
    report={"mode":"official_news_metadata_qualification","providers":{},
            "market_data_written":False,"production_schedule":"NOT_ENABLED",
            "article_fetches":0}
    for source in RIGHTS:
        def check():
            _,quality=select(m.fetch(session,m.FEEDS[source]),source,clock())
            return quality
        result=m.guarded(check)
        if result.get("http_status") in (401,403,429,500,502,503,504):
            result["status"]="BLOCKED"
        report["providers"][source]=result
    report["qualified_sources"]=sum(x["status"]=="PASS" for x in report["providers"].values())
    report["status"]="PASS" if report["qualified_sources"]==len(RIGHTS) else "NOT_READY"
    return report

def main():
    with requests.Session() as session:
        report=run(session)
    print(json.dumps(report,indent=2,allow_nan=False))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    raise SystemExit(main())
