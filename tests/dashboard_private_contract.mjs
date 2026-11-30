import {parseReport,MAX_BYTES} from "../docs/dashboard.mjs";
try{
  const chunks=[];let bytes=0;
  for await(const chunk of process.stdin){bytes+=chunk.length;if(bytes>MAX_BYTES)throw new Error();chunks.push(chunk);}
  const q=parseReport(Buffer.concat(chunks).toString("utf8"));
  console.log(JSON.stringify({status:"PASS",macro_features:Object.keys(q.macro.features).length,news_entries:q.news.entries.length}));
}catch{console.error("DASHBOARD_PRIVATE_CONTRACT_FAIL");process.exitCode=1;}
