/** Read-only Friday full-market handoff audit, independent of the LIVE launcher.
 * Never writes inputs or receipts, starts Excel, opens broker transport, or
 * grants trading authorization. Keep the original weekly-only validator intact.
 */
import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
const sha=b=>createHash('sha256').update(b).digest('hex');
function need(ok,code){if(!ok)throw Error('ARK_FRIDAY_AUDIT_'+code)}
function safe(p,dir=false){
 need(typeof p==='string'&&path.isAbsolute(p),'ABSOLUTE_PATH');
 const full=path.resolve(p);
 for(let cur=full;;){
  need(!fs.lstatSync(cur).isSymbolicLink(),'REPARSE_PATH');
  const parent=path.dirname(cur);if(parent===cur)break;cur=parent;
 }
 const st=fs.statSync(full);
 need(dir?st.isDirectory():st.isFile()&&st.size>0&&st.size<=8_000_000,'SOURCE_TYPE');
 return full;
}
function read(p){const bytes=fs.readFileSync(safe(p));return {bytes,value:JSON.parse(bytes.toString('utf8').replace(/^\uFEFF/,''))}}
function receipt(p,kind){
 const r=read(p);
 need(path.basename(p)===kind+'-'+sha(r.bytes).slice(0,16)+'.json','RECEIPT_HASH');
 return r.value;
}
export function fullFridayIdentity({run,seed,asOf,plan,weekly,sessionDate,expectedSessions,codeSha256,originalSymbolsSha256}){
 need(run===seed,'DISTINCT_SOURCE_NOT_FULL_FRIDAY');
 need(new Date(asOf+'T00:00:00Z').getUTCDay()===5,'PREVIOUS_SESSION_NOT_FRIDAY');
 need(plan.asOfSession===asOf&&weekly.plan.asOfSession===asOf&&sessionDate>asOf,'SESSION_DATE');
 need(plan.schemaId==='ARK_NO11_RSS_DAILY_CENSUS_PLAN_V1'&&
  plan.refreshSchemaId===undefined&&plan.weeklySource===undefined&&
  plan.yahooFridayRssConfirmation===undefined&&plan.sourceProvider===undefined&&
  plan.priceBasisCertified===false&&plan.productionReady===false&&plan.orderTransmission===false,
  'FULL_MARKET_PLAN_REQUIRED');
 const {planId,...body}=plan;
 need(planId===sha(JSON.stringify(body))&&planId===weekly.plan.planId&&
  plan.codeSha256===codeSha256&&plan.sourceSymbolsSha256===originalSymbolsSha256&&
  Array.isArray(plan.symbols)&&plan.symbols.length===4328&&new Set(plan.symbols).size===4328&&
  isDeepStrictEqual(plan.expectedSessions,expectedSessions),'PLAN_LINEAGE');
}
export function receiptsMatch({plan,mask,expectedMask,chart,sessionDate,sourceNames,observedCount,validateChart}){
 const recomputed={...expectedMask,sourceManifestSha256:sha(JSON.stringify(sourceNames))};
 need(isDeepStrictEqual(mask,recomputed),'MASK_NOT_ORIGINAL_RECOMPUTATION');
 need(chart.schemaId==='ARK_NO11_CHART50_PRIVATE_EXPORT_RECEIPT_V1'&&
  ['NO_ACCOUNT_STATE_SUPPLIED_CAPACITY_ONLY','USER_SUPPLIED_PRIVATE_PINS_NOT_BROKER_CERTIFIED'].includes(chart.source)&&
  chart.originalSourceCaptured===observedCount&&observedCount===plan.symbols.length&&
  chart.noRecapture===true&&chart.accountPositionsBrokerVerified===false&&
  chart.actualChartFunctionOccupancyVerified===false&&chart.selectedRankingEconomicEquivalenceVerified===false&&
  chart.selectorLiveConnected===false&&chart.shadowOnly===true&&chart.productionReady===false&&chart.orderTransmission===false,
  'FULL_MARKET_CHART_RECEIPT_REQUIRED');
 const selected=validateChart({chartPlan:chart.chartPlan,mask,sessionDate});
 need(selected.length>=1&&selected.length<=47,'CHART_CAPACITY');
 return selected.length;
}
export async function audit({engine,runDir,seedDir,maskFile,chartFile,sessionDate}){
 engine=safe(engine,true);
 const run=safe(runDir,true),seed=safe(seedDir,true);
 const mp=safe(maskFile),cp=safe(chartFile);
 need(path.dirname(mp)===run&&path.dirname(cp)===run&&mp!==cp,'RECEIPT_SCOPE');
 const mod=p=>import(pathToFileURL(safe(path.join(engine,p))).href);
 const {verifyWeeklyPool}=await mod('tools/no11_weekly_g1_refresh.mjs');
 const {codeIdentity,loadCaptures}=await mod('tools/no11_rss_daily_trend_census.mjs');
 const {ORIGINAL_SYMBOLS_SHA256,requiredDailySessions,summarizeDailyCaptures}=await mod('runtime/no11_rss_daily_trend_census.mjs');
 const {makeObservedPassWatchMask}=await mod('runtime/no11_observed_pass_watch_gate.mjs');
 const {validateNo11Chart50Plan}=await mod('runtime/no11_rss_chart_50_prescreen.mjs');
 const {previousJpxCashTradingDays,isJpxCashTradingDay}=await mod('runtime/jpx_cash_calendar_2026_2027.mjs');
 need(isJpxCashTradingDay(sessionDate),'SESSION_NOT_CASH_DAY');
 const asOf=previousJpxCashTradingDays(sessionDate,1)[0];
 need(run===seed,'DISTINCT_SOURCE_NOT_FULL_FRIDAY');
 const weekly=verifyWeeklyPool(seed),plan=read(path.join(run,'plan.json')).value;
 fullFridayIdentity({run,seed,asOf,plan,weekly,sessionDate,expectedSessions:requiredDailySessions(asOf),
  codeSha256:codeIdentity(),originalSymbolsSha256:ORIGINAL_SYMBOLS_SHA256});
 const observed=loadCaptures(run,plan);
 need(observed.length===4328&&summarizeDailyCaptures(plan,observed).summary.status==='COMPLETE_OBSERVED_STRUCTURE_ONLY','CAPTURE_INCOMPLETE');
 const mask=receipt(mp,'no11-observed-pass-watch'),chart=receipt(cp,'no11-chart50-private');
 const expectedMask=makeObservedPassWatchMask(plan,observed);
 const sourceNames=fs.readdirSync(path.join(run,'sources')).filter(n=>n.endsWith('.json')).sort();
 const count=receiptsMatch({plan,mask,expectedMask,chart,sessionDate,sourceNames,observedCount:observed.length,validateChart:validateNo11Chart50Plan});
 return {schemaId:'ARK_FRIDAY_FULL_MARKET_AUDIT_V1',status:'FULL_FRIDAY_OBSERVED_STRUCTURE_VERIFIED',
  sessionDate,asOfSession:asOf,capturedCount:observed.length,passCount:mask.observedPassCount,selectedCount:count,
  readOnly:true,productionReady:false,externalReviewCertified:false,orderTransmission:false};
}
if(process.argv[1]&&import.meta.url===pathToFileURL(path.resolve(process.argv[1])).href){
 try{
  const a=process.argv.slice(2),f={};
  const keys={'--engine':'engine','--run-dir':'runDir','--weekly-source-run':'seedDir','--mask':'maskFile','--chart':'chartFile','--session':'sessionDate'};
  need(a.length===12,'USAGE');
  for(let i=0;i<a.length;i+=2){need(Object.hasOwn(keys,a[i])&&!Object.hasOwn(f,keys[a[i]]),'USAGE');f[keys[a[i]]]=a[i+1]}
  console.log(JSON.stringify(await audit(f)));
 }catch(e){console.log('ARK_FRIDAY_AUDIT=BLOCKED|'+(/^(ARK_FRIDAY_AUDIT|NO11)_[A-Z0-9_]+$/.test(e.message)?e.message:'SOURCE_OR_RUNTIME_UNVERIFIED'));process.exitCode=2}
 console.log('ORDER_TRANSMISSION=False');
}
