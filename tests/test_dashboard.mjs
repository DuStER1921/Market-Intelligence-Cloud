import test from "node:test";
import assert from "node:assert/strict";
import {parseReport,newsUrl,freshStatus,displayNumber,MAX_BYTES} from "../docs/dashboard.mjs";
const t="2026-11-30T14:00:00+00:00";
function fixture(){
 const features=Object.fromEntries(Array.from({length:27},(_,i)=>["feature_"+i,{status:"AVAILABLE",value:"1.25",unit:"PERCENT",period_date:"2026-11-01",available_at_utc:t}]));
 return {schema:"mic-private-market-context-v1",scope:"PRIVATE_RESEARCH_ONLY",generated_at_utc:t,historical_pit:false,trade_signals:false,macro:{status:"AVAILABLE",capture_available_at:t,features},news:{status:"AVAILABLE",latest_observed_at:t,entries:[{source:"ECB",title:"<script>unsafe</script>",url:"https://www.ecb.europa.eu/press/pr/date/2026/html/example.en.html",published:t,published_precision:"TIMESTAMP",first_observed_in_window_utc:t,observed_at_utc:t}]},crypto:{status:"BLOCKED"},stocks:{status:"BLOCKED"},dex:{status:"BLOCKED"},risk_regime:{status:"UNAVAILABLE"}};
}
test("valid snapshot and literal headline",()=>{const q=parseReport(JSON.stringify(fixture()));assert.equal(q.news.entries[0].title,"<script>unsafe</script>");assert.equal(Object.keys(q.macro.features).length,27)});
test("reject malformed and oversized",()=>{for(const x of ["{}", "x".repeat(MAX_BYTES+1)])assert.throws(()=>parseReport(x))});
test("reject future macro observation",()=>{const q=fixture();q.macro.features.feature_0.available_at_utc="2026-12-01T00:00:00Z";assert.throws(()=>parseReport(JSON.stringify(q)))});
test("reject unapproved host and active scheme",()=>{for(const u of ["javascript:alert(1)","https://www.ecb.europa.eu.evil.test/press/pr/date/x","https://www.ecb.europa.eu/press/key/x","https://www.ecb.europa.eu:444/press/pr/date/x"])assert.equal(newsUrl("ECB",u),null)});
test("staleness does not become available",()=>{assert.equal(freshStatus("AVAILABLE",t,1000,Date.parse(t)+1001),"STALE");assert.equal(freshStatus("UNAVAILABLE",t,1000,Date.parse(t)),"UNAVAILABLE");assert.equal(freshStatus("AVAILABLE",t,1000,Date.parse(t)),"AVAILABLE")});
test("number format finite",()=>assert.match(displayNumber("1.25"),/1[,.]25/));
