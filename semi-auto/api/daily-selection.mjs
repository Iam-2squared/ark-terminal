import fs from 'node:fs';
import * as blob from '@vercel/blob';
import {saveSelection,readSelection} from '../selection-storage.mjs';
import path from 'node:path';
import {selectDaily} from '../select-daily.mjs';
import * as calendar from '../original/runtime/jpx_cash_calendar_2026_2027.mjs';
import * as census from '../original/runtime/no11_rss_daily_trend_census.mjs';
import * as yahoo from '../original/tools/no11_yahoo_weekly_seed.mjs';
import * as chart from '../original/runtime/no11_rss_chart_50_prescreen.mjs';
import * as gate from '../original/runtime/no11_observed_pass_watch_gate.mjs';
const o={...calendar,...census,...yahoo,...chart,...gate};
function target(seed,now){
 const date=now.slice(0,10),shift=(d,n)=>new Date(Date.parse(d+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
 let asOf=now.slice(11,16)>='19:00'?date:shift(date,-1);
 while(!o.isJpxCashTradingDay(asOf))asOf=shift(asOf,-1);
 let session=shift(asOf,1);
 while(!o.isJpxCashTradingDay(session))session=shift(session,1);
 if(session<seed.weekStart||session>seed.weekEnd)throw Error('WEEK_SEED_EXPIRED');
 return {asOf,session};
}
export default async function handler(req,res){
 res.setHeader('Cache-Control','no-store');
 if(process.env.VERCEL_ENV!=='preview')return res.status(403).json({error:'PREVIEW_ONLY'});
 try{
 const seed=JSON.parse(fs.readFileSync(path.join(process.cwd(),'week-seed.json'),'utf8'));
 if(req.method==='GET'&&typeof req.query?.session==='string')return res.status(200).json({saved:await readSelection(req.query.session,blob)});
 if(req.method==='GET'&&req.query?.quoteClock==='1'){
  const today=o.jstNow().slice(0,10),asOf=o.previousJpxCashTradingDays(today,1)[0];
  return res.status(200).json({asOf,comparisonDate:o.previousJpxCashTradingDays(asOf,1)[0],today});
 }
 const t=target(seed,o.jstNow());
 if(req.method==='GET')return res.status(200).json({...t,comparisonDate:o.previousJpxCashTradingDays(t.asOf,1)[0],weeklyCount:seed.weekly.length,yahooEnabled:process.env.ARK_YAHOO_ACCESS_CONFIRMED==='true',storageReady:!!process.env.BLOB_READ_WRITE_TOKEN});
 if(req.method!=='POST')return res.status(405).json({error:'METHOD'});
 const input=typeof req.body==='string'?JSON.parse(req.body):req.body;
 if(!input||input.asOf!==t.asOf||input.session!==t.session||!Array.isArray(input.observations)||JSON.stringify(input).length>3500000)throw Error('INPUT_OR_TARGET_INVALID');
 const result=selectDaily({seed,...t,observations:input.observations},o);
 const saved=await saveSelection(result,blob);
 console.info('ARK_PRIVATE_SELECTION_SAVED '+JSON.stringify({session:saved.session,asOf:saved.asOf,counts:saved.counts,selected:saved.selected,chartPlanSha256:saved.chartPlanSha256,savedAt:saved.savedAt}));
 return res.status(200).json(saved);
 }catch(e){return res.status(400).json({error:/^[A-Z0-9_]{1,120}$/.test(e.message)?e.message:'SELECTION_FAILED'});}
}
