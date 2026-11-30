export const MAX_BYTES=2000000;
const SCHEMA="mic-private-market-context-v1";
const BLOCKED=["crypto","stocks","dex","risk_regime"];
const SOURCE_NAMES={FED_MONETARY:"FED — monetarna politika",FED_SPEECHES:"FED — govori",BEA:"BEA",ECB:"ECB"};
const LABELS={cpi_yoy_pct:"CPI · godišnja stopa",core_cpi_yoy_pct:"Core CPI · godišnja stopa",pce_yoy_pct:"PCE · godišnja stopa",core_pce_yoy_pct:"Core PCE · godišnja stopa",pce_mom_pct:"PCE · mjesečna stopa",core_pce_mom_pct:"Core PCE · mjesečna stopa",real_disposable_income_mom_pct:"Realni raspoloživi dohodak · mjesečno",real_gdp_qoq_annualized_pct:"Realni BDP · kvartalno, annualizirano",payrolls_mom_thousand_jobs:"Promjena zaposlenosti · mjesečno",unemployment_mom_pp:"Promjena nezaposlenosti · mjesečno",unemployment_pct:"Stopa nezaposlenosti",bc_2year:"Treasury 2g",bc_10year:"Treasury 10g",tc_10year:"Realni Treasury 10g","10y_2y_pp":"Spread 10g–2g","10y_3m_pp":"Spread 10g–3m","10y_inflation_compensation_proxy_pp":"Inflacijska kompenzacija 10g (proxy)",fed_reserve_balances_million_usd:"FED · rezerve banaka",fed_reverse_repo_total_million_usd:"FED · ukupni reverse repo",fed_securities_held_outright_million_usd:"FED · vrijednosni papiri",fed_total_assets_million_usd:"FED · ukupna aktiva",fed_treasury_general_account_million_usd:"FED · TGA"};
const UNITS={PERCENT:"%",PERCENTAGE_POINTS:"p.p.",THOUSAND_JOBS:"hiljada radnih mjesta",MILLION_USD:"miliona USD"};
const STATUS={AVAILABLE:"Dostupno",STALE:"Zastarjelo",BLOCKED:"Blokirano",UNAVAILABLE:"Nedostupno"};
function ensure(ok){if(!ok)throw new Error("Neispravan ili nepodržan izvještaj.");}
function dateMs(value){ensure(typeof value==="string"&&/Z$|\+00:00$/.test(value));const t=Date.parse(value);ensure(Number.isFinite(t));return t;}
export function newsUrl(source,value){
  try {
    const u=new URL(value);
    if(u.protocol!=="https:"||u.username||u.password||u.port||/%|\\|\/\//.test(u.pathname))return null;
    if(source==="FED_MONETARY"&&u.hostname==="www.federalreserve.gov"&&u.pathname.startsWith("/newsevents/pressreleases/monetary"))return u.href;
    if(source==="FED_SPEECHES"&&u.hostname==="www.federalreserve.gov"&&u.pathname.startsWith("/newsevents/speech/"))return u.href;
    if(source==="BEA"&&["www.bea.gov","apps.bea.gov"].includes(u.hostname)&&/^\/(news|newsreleases)\//.test(u.pathname))return u.href;
    if(source==="ECB"&&u.hostname==="www.ecb.europa.eu"&&u.pathname.startsWith("/press/pr/date/"))return u.href;
  }catch{}
  return null;
}
export function parseReport(text){
  ensure(typeof text==="string"&&text.length<=MAX_BYTES);
  const q=JSON.parse(text);
  ensure(q&&q.schema===SCHEMA&&q.scope==="PRIVATE_RESEARCH_ONLY"&&q.historical_pit===false&&q.trade_signals===false);
  const asof=dateMs(q.generated_at_utc);
  ensure(q.macro&&["AVAILABLE","STALE"].includes(q.macro.status)&&dateMs(q.macro.capture_available_at)<=asof);
  const features=Object.entries(q.macro.features||{});
  ensure(features.length===27);
  for(const [key,f] of features){
    ensure(/^[a-z0-9_]+$/.test(key)&&key.length<=100&&f&&Object.hasOwn(UNITS,f.unit));
    ensure(["AVAILABLE","UNAVAILABLE"].includes(f.status));
    if(f.status==="AVAILABLE")ensure(typeof f.value==="string"&&/^[+-]?\d+(\.\d+)?$/.test(f.value)&&Number.isFinite(Number(f.value))&&dateMs(f.available_at_utc)<=asof&&/^\d{4}-\d{2}-\d{2}$/.test(f.period_date));
  }
  ensure(q.news&&["AVAILABLE","STALE","UNAVAILABLE"].includes(q.news.status)&&Array.isArray(q.news.entries)&&q.news.entries.length<=100);
  if(q.news.status!=="UNAVAILABLE")ensure(dateMs(q.news.latest_observed_at)<=asof);
  else ensure(q.news.entries.length===0);
  for(const e of q.news.entries){
    ensure(Object.hasOwn(SOURCE_NAMES,e.source)&&typeof e.title==="string"&&e.title.length<=2000&&newsUrl(e.source,e.url));
    ensure(["TIMESTAMP","DATE_ONLY","MISSING","UNPARSEABLE","TIMEZONE_UNKNOWN"].includes(e.published_precision));
    if(e.published_precision==="TIMESTAMP")dateMs(e.published);
    else if(e.published_precision==="DATE_ONLY")ensure(/^\d{4}-\d{2}-\d{2}$/.test(e.published));
    else ensure(e.published===null);
    ensure(dateMs(e.first_observed_in_window_utc)<=dateMs(e.observed_at_utc)&&dateMs(e.observed_at_utc)<=asof);
  }
  for(const name of BLOCKED)ensure(q[name]&&["BLOCKED","UNAVAILABLE"].includes(q[name].status));
  return q;
}
export function freshStatus(status,stamp,limit,now=Date.now()){
  if(status!=="AVAILABLE")return status;
  const age=now-dateMs(stamp);
  return age<0||age>limit?"STALE":status;
}
export function displayNumber(value){
  return new Intl.NumberFormat("bs-BA",{maximumFractionDigits:4}).format(Number(value));
}
function label(key){
  if(Object.hasOwn(LABELS,key))return LABELS[key];
  if(key.startsWith("fed_")&&key.endsWith("_wow_million_usd"))return (LABELS[key.replace("_wow","")]||key)+" · sedmična promjena";
  return key;
}
function elem(tag,text,cls){const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;}
function render(q){
  const now=Date.now();
  document.querySelector("#generated").textContent="Izvještaj generiran: "+q.generated_at_utc+" · UTC";
  const statuses=document.querySelector("#status");statuses.replaceChildren();
  for(const [name,caption] of [["macro","Makro"],["news","Vijesti"],["crypto","Kripto"],["stocks","Sektori"],["dex","DEX / on-chain"],["risk_regime","Risk režim"]]){
    const v=q[name];let status=v.status;
    if(name==="macro")status=freshStatus(status,v.capture_available_at,36*3600000,now);
    if(name==="news"&&status!=="UNAVAILABLE")status=freshStatus(status,v.latest_observed_at,30*60000,now);
    const tile=elem("div",undefined,"tile");tile.append(elem("small",caption),elem("strong",STATUS[status],status.toLowerCase()));statuses.append(tile);
  }
  document.querySelector("#macro-note").textContent="Posljednja kompletna observacija: "+q.macro.capture_available_at+". Nedostupne metrike nisu procijenjene.";
  const tbody=document.querySelector("#macro");tbody.replaceChildren();
  for(const [key,f] of Object.entries(q.macro.features)){
    const row=elem("tr");row.append(elem("td",label(key)),elem("td",f.status==="AVAILABLE"?displayNumber(f.value):"N/D"),elem("td",UNITS[f.unit]),elem("td",f.period_date||"—"));tbody.append(row);
  }
  document.querySelector("#news-note").textContent=q.news.status==="UNAVAILABLE"?"Nema kompletne observacije u prozoru.":"Posljednji poll: "+q.news.latest_observed_at+" · prikazano "+q.news.entries.length+" zapisa. Prvi uočeni trenutak odnosi se samo na posmatrani prozor.";
  const news=document.querySelector("#news");news.replaceChildren();
  for(const e of q.news.entries){
    const row=elem("div",undefined,"news-row");
    const a=elem("a",e.title);a.href=newsUrl(e.source,e.url);a.rel="noopener noreferrer";a.target="_blank";
    row.append(elem("small",SOURCE_NAMES[e.source]+" · "+(e.published||"vrijeme objave nepoznato")),a,elem("small","Prvi put zabilježeno: "+e.first_observed_in_window_utc));news.append(row);
  }
  document.querySelector("#report").hidden=false;
}
if(typeof document!=="undefined"){
  const input=document.querySelector("#file");let generation=0;
  input.addEventListener("change",async()=>{
    const id=++generation;document.querySelector("#report").hidden=true;
    const message=document.querySelector("#message");message.textContent="Nijedan izvještaj nije učitan.";
    const file=input.files?.[0];if(!file)return;
    try{ensure(file.size<=MAX_BYTES);const q=parseReport(await file.text());if(id!==generation)return;render(q);message.textContent="Privatni izvještaj učitan lokalno.";}
    catch{if(id!==generation)return;document.querySelector("#report").hidden=true;message.textContent="Izvještaj nije učitan: pogrešan format ili veličina.";}
  });
}
