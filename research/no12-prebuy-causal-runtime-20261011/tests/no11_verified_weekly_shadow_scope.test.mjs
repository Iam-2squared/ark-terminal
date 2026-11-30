import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import {verifyWeeklyShadowScope,fullFridayIdentity,receiptsMatch} from '../tools/no11_verified_weekly_shadow_scope.mjs';
const code=fs.readFileSync(new URL('../tools/no11_verified_weekly_shadow_scope.mjs',import.meta.url),'utf8');
test('original weekly seeded daily refresh must have genuine complete source and real next-session chart receipts',()=>{
 for(const must of [
  'verifyWeeklySource(seed)','tradingGap(weekly.plan.asOfSession,asOf)',
  'loadCaptures(run,plan)','summarizeDailyCaptures(plan,observed)',
  'makeObservedPassWatchMask(plan,observed)',
  'validateNo11Chart50Plan({chartPlan:chart.chartPlan,mask,sessionDate})',
  'plan.codeSha256===codeIdentity()','sourceManifestSha256===sha(JSON.stringify(sourceNames))',
  'mask.weeklyOriginalAsOfSession===weekly.plan.asOfSession',
  'plan.weeklySource?.originalPlanId===weekly.plan.planId',
  'currentRefreshAsOfSession===asOf',
  'NO11_WEEKLY_SHADOW_SCOPE=PASS_OBSERVED_NOT_EXTERNALLY_REVIEWED'
 ])assert.ok(code.includes(must),must);
});
test('works without nighttime-only calendar, while never promoting external evidence',()=>{
 assert.doesNotMatch(code,/nightlyWindow|currentAsOf\(\)|RssStockOrder\s*\(/);
 for(const marker of ['externalReviewCertified:false','fullShadowPreflightPassed:false',
   'orderTransmission:false','NO11_WEEKLY_SHADOW_FULL_PREFLIGHT=NOT_PASSED'])
  assert.ok(code.includes(marker));
 assert.throws(()=>verifyWeeklyShadowScope({}),/NO11_WEEKLY_SHADOW_ABSOLUTE_SOURCE_REQUIRED/);
});

test('same-directory Friday admission rejects non-Friday, partial, mismatched or certified data',()=>{
 const asOf='2026-11-27',sessionDate='2026-11-30';
 const body={schemaId:'ARK_NO11_RSS_DAILY_CENSUS_PLAN_V1',asOfSession:asOf,
  codeSha256:'code',sourceSymbolsSha256:'symbols',
  symbols:Array.from({length:4328},(_,i)=>String(i)),expectedSessions:[asOf],
  priceBasisCertified:false,productionReady:false,orderTransmission:false};
 const base={run:'r',seed:'r',asOf,sessionDate,expectedSessions:[asOf],
  codeSha256:'code',originalSymbolsSha256:'symbols'};
 const make=changes=>{
  const b={...body,...changes};
  const plan={...b,planId:createHash('sha256').update(JSON.stringify(b)).digest('hex')};
  return {...base,plan,weekly:{plan}};
 };
 assert.doesNotThrow(()=>fullFridayIdentity(make({})));
 for(const bad of [{symbols:body.symbols.slice(1)},{productionReady:true},
   {weeklySource:{}},{asOfSession:'2026-11-26'},{symbols:Array(4328).fill('x')}])
  assert.throws(()=>fullFridayIdentity(make(bad)),/NO11_WEEKLY_SHADOW_/);
 assert.throws(()=>fullFridayIdentity({...make({}),seed:'other'}),/NO11_WEEKLY_SHADOW_/);
});
test('same-directory branch keeps original mask and rejects changed chart flags',()=>{
 const plan={symbols:Array(4328).fill('x')},sourceNames=['one'];
 const expectedMask={observedPassCount:2};
 const mask={...expectedMask,sourceManifestSha256:createHash('sha256').update(JSON.stringify(sourceNames)).digest('hex')};
 const chart={schemaId:'ARK_NO11_CHART50_PRIVATE_EXPORT_RECEIPT_V1',
 source:'NO_ACCOUNT_STATE_SUPPLIED_CAPACITY_ONLY',originalSourceCaptured:4328,
 noRecapture:true,accountPositionsBrokerVerified:false,actualChartFunctionOccupancyVerified:false,
 selectedRankingEconomicEquivalenceVerified:false,selectorLiveConnected:false,shadowOnly:true,
 productionReady:false,orderTransmission:false};
 const args={plan,mask,expectedMask,chart,sessionDate:'2026-11-30',sourceNames,
 observedCount:4328,validateChart:()=>['x']};
 assert.equal(receiptsMatch(args),1);
 assert.throws(()=>receiptsMatch({...args,mask:{...mask,observedPassCount:3}}),/MASK_NOT_ORIGINAL/);
 assert.throws(()=>receiptsMatch({...args,chart:{...chart,orderTransmission:true}}),/FULL_MARKET_CHART/);
});
