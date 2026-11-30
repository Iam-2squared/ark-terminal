import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {fullFridayIdentity,receiptsMatch} from './audit_no11_friday_full_scope.mjs';
const sha=b=>createHash('sha256').update(b).digest('hex');
function fixture(){
 const body={schemaId:'ARK_NO11_RSS_DAILY_CENSUS_PLAN_V1',asOfSession:'2026-11-27',
  expectedSessions:['2026-11-27'],codeSha256:'a'.repeat(64),sourceSymbolsSha256:'b'.repeat(64),
  symbols:Array.from({length:4328},(_,i)=>String(i).padStart(4,'0')+'.T'),
  priceBasisCertified:false,productionReady:false,orderTransmission:false};
 const plan={planId:sha(JSON.stringify(body)),...body};
 return {run:'/synthetic/friday',seed:'/synthetic/friday',asOf:'2026-11-27',sessionDate:'2026-11-30',
  plan,weekly:{plan},expectedSessions:body.expectedSessions,codeSha256:body.codeSha256,originalSymbolsSha256:body.sourceSymbolsSha256};
}
test('Friday full market, Monday target: zero gap is a distinct valid audit route',()=>{
 const f=fixture();assert.doesNotThrow(()=>fullFridayIdentity(f));
});
test('distinct run, wrong prior day, wrong pin, and weekly refresh cannot enter full-market route',()=>{
 const f=fixture();
 for(const changed of [{seed:'/synthetic/other'},{asOf:'2026-11-26'},{codeSha256:'bad'},
  {plan:{...f.plan,weeklySource:{}}},{plan:{...f.plan,symbols:f.plan.symbols.slice(0,4327)}}])
  assert.throws(()=>fullFridayIdentity({...f,...changed}),/ARK_FRIDAY_AUDIT_/);
});
function receipts(){
 const {plan,sessionDate}=fixture(),sourceNames=['synthetic'];
 const expectedMask={planId:plan.planId,observedPassCount:46};
 return {plan,sessionDate,sourceNames,expectedMask,mask:{...expectedMask,sourceManifestSha256:sha(JSON.stringify(sourceNames))},
  chart:{schemaId:'ARK_NO11_CHART50_PRIVATE_EXPORT_RECEIPT_V1',source:'NO_ACCOUNT_STATE_SUPPLIED_CAPACITY_ONLY',
   originalSourceCaptured:4328,noRecapture:true,accountPositionsBrokerVerified:false,
   actualChartFunctionOccupancyVerified:false,selectedRankingEconomicEquivalenceVerified:false,
   selectorLiveConnected:false,shadowOnly:true,productionReady:false,orderTransmission:false,chartPlan:{}},
  observedCount:4328,validateChart:()=>Array(46).fill('synthetic')};
}
test('original mask and chart receipts accepted by structural check',()=>{
 assert.equal(receiptsMatch(receipts()),46);
});
test('changed mask, partial captures, fake broker certification, wrong scope and capacity blocked',()=>{
 const f=receipts();
 for(const changed of [{mask:{...f.mask,observedPassCount:47}},{observedCount:4327},
  {chart:{...f.chart,accountPositionsBrokerVerified:true}},
  {chart:{...f.chart,source:'WEEKLY_POOL_DAILY_REFRESH_ONLY_NOT_CURRENT_FULL_MARKET'}},
  {validateChart:()=>Array(48).fill('synthetic')}])
  assert.throws(()=>receiptsMatch({...f,...changed}),/ARK_FRIDAY_AUDIT_/);
});
