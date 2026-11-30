import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
export const PIN='8d7f610d31815ac237724a99c5d504e02f9bc9a9';
const BASE='research/no12-prebuy-causal-runtime-20261011';
const need=(ok,code)=>{if(!ok)throw Error(code)};
const hash=x=>createHash('sha256').update(JSON.stringify(x)).digest('hex');
const symbol=s=>typeof s==='string'&&/^[0-9A-Z]{4}\.T$/.test(s);
const day=s=>typeof s==='string'&&/^20\d{2}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
export async function originals(root){
 root=path.resolve(root);
 const git=(...a)=>execFileSync('git',['-C',root,...a],{encoding:'utf8'}).trim();
 need(git('rev-parse','HEAD')===PIN,'ORIGINAL_COMMIT_MISMATCH');
 need(!git('status','--porcelain','--untracked-files=all','--',BASE),'ORIGINAL_SOURCE_CHANGED');
 const dir=path.join(root,BASE);
 const load=p=>import(pathToFileURL(path.join(dir,p)).href);
 const [calendar,census,yahoo,chart,gate]=await Promise.all([load('runtime/jpx_cash_calendar_2026_2027.mjs'),load('runtime/no11_rss_daily_trend_census.mjs'),load('tools/no11_yahoo_weekly_seed.mjs'),load('runtime/no11_rss_chart_50_prescreen.mjs'),load('runtime/no11_observed_pass_watch_gate.mjs')]);
 return {...calendar,...census,...yahoo,...chart,...gate};
}
export function selectDaily({seed,asOf,session,observations},o){
 need(seed?.schema==='ARK_SEMI_AUTO_WEEK_SEED_V1'&&seed.orderTransmission===false,'WEEK_SEED_INVALID');
 need(day(seed.asOf)&&day(seed.weekStart)&&day(seed.weekEnd)&&seed.asOf<seed.weekStart&&new Date(seed.weekStart).getUTCDay()===1&&Date.parse(seed.weekEnd)-Date.parse(seed.weekStart)===4*86400000,'WEEK_WINDOW_INVALID');
 need(Array.isArray(seed.weekly)&&seed.weekly.length>=1&&seed.weekly.length<=500&&seed.weekly.every(symbol)&&new Set(seed.weekly).size===seed.weekly.length,'WEEK_SCOPE_INVALID');
 need(day(asOf)&&day(session)&&session>=seed.weekStart&&session<=seed.weekEnd&&asOf>=seed.asOf&&o.isJpxCashTradingDay(session)&&o.previousJpxCashTradingDays(session,1)[0]===asOf,'SESSION_MISMATCH');
 need(Array.isArray(observations)&&observations.length===seed.weekly.length,'FULL_SCOPE_REQUIRED');
 const map=new Map();
 for(const p of observations){need(p&&seed.weekly.includes(p.symbol)&&!map.has(p.symbol),'FOREIGN_OR_DUPLICATE_SYMBOL');need(Date.parse(p.receivedAtJst)<=Date.now(),'FUTURE_RECEIPT');map.set(p.symbol,p)}
 const expected=o.requiredDailySessions(asOf),counts={PASS:0,WAIT:0,REJECT:0,UNKNOWN:0},priorityRows=[];
 for(const s of seed.weekly){const p=map.get(s),r=o.assessYahooSymbol(p,expected,asOf);counts[r.status]++;if(r.status==='PASS')priorityRows.push({symbol:s,...o.dailyG1CapacityPriority(expected,p.rows)});}
 // Preserve the original Yahoo weekly-source coverage guard. This is an input gate, not a ranking rule.
 need(counts.UNKNOWN<=Math.floor(seed.weekly.length/10),'YAHOO_UNKNOWN_COVERAGE_EXCEEDS_10_PERCENT');
 const pass=priorityRows.map(x=>x.symbol);
 need(pass.length>0,'NO_PASS');
 const sourceId=hash({seedHash:hash(seed),asOf,observations:seed.weekly.map(s=>map.get(s))});
 // Same compatibility schema as original Yahoo mask, without claiming RSS provenance.
 const mask={schemaId:o.OBSERVED_PASS_GATE_ID,asOfSession:asOf,planId:sourceId,source:'YAHOO_UNOFFICIAL_DAILY_G1_PROVISIONAL_NOT_RSS',observedPassSymbols:pass,observedPassCount:pass.length,strictNoUnknownFallback:true,shadowOnly:true,productionReady:false,orderTransmission:false,priceBasisCertified:false,corporateActionsCertified:false};
 const chart=o.makeNo11G1Chart50Plan({mask,priorityRows,sessionDate:session});
 const selected=o.validateNo11Chart50Plan({chartPlan:chart,mask,sessionDate:session});
 const previous=o.previousJpxCashTradingDays(asOf,1)[0];
 const closeQuotes=selected.flatMap(symbol=>{const rows=map.get(symbol).rows,a=Number(rows.find(r=>r.session===asOf)?.close),b=Number(rows.find(r=>r.session===previous)?.close);return Number.isFinite(a)&&a>0&&Number.isFinite(b)&&b>0?[{symbol,price:a,previousClose:b,changePct:100*(a/b-1),marketTime:asOf+'T15:30:00+09:00',currency:'JPY',kind:'PREVIOUS_CLOSE',comparisonDate:previous}]:[]});
 return {schema:'ARK_SEMI_AUTO_DAILY_SELECTION_V1',asOf,session,closeQuotes,weeklyCount:seed.weekly.length,counts,selected:[...selected],selectionMethod:chart.selectionMethod,originalCommit:PIN,sourceId,chartPlanSha256:chart.planSha256,source:'YAHOO_UNOFFICIAL_RESEARCH',priceBasisCertified:false,rssParityVerified:false,minuteArchiveExclusionApplied:false,masterScopeApplied:false,productionReady:false,orderTransmission:false};
}
if(process.argv[1]&&path.resolve(process.argv[1])===path.resolve(new URL(import.meta.url).pathname)){
 const [root,input,out]=process.argv.slice(2);
 need(root&&input&&out,'USAGE: node select-daily.mjs ORIGINAL_CHECKOUT PRIVATE_INPUT_JSON PRIVATE_OUTPUT_JSON');
 const result=selectDaily(JSON.parse(fs.readFileSync(input,'utf8')),await originals(root));
 fs.writeFileSync(out,JSON.stringify(result,null,2)+'\n',{flag:'wx',mode:0o600});
 console.log('SELECTION_RESEARCH_ONLY='+result.selected.length);
}
