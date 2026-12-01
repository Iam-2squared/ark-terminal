import {evaluate,prepare,POLICY,SLOTS,activeSlot,carryMorning} from '../ai-score.mjs';
import fs from 'node:fs';
import {createHash} from 'node:crypto';
import path from 'node:path';
import {readSelection} from '../selection-storage.mjs';
import * as blob from '@vercel/blob';
import * as calendar from '../original/runtime/jpx_cash_calendar_2026_2027.mjs';
const day=s=>typeof s==='string'&&/^20\d{2}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s))&&new Date(s).toISOString().slice(0,10)===s;
const jst=()=>new Date(Date.now()+9*3600000).toISOString().replace('Z','+09:00');
const pathFor=(session,slot)=>{if(!day(session)||!SLOTS.includes(slot))throw Error('BAD_SLOT');return 'no11/ai-v3/'+session+'/'+slot.replace(':','')+'.json'};
async function read(path){const found=await blob.get(path,{access:'private',useCache:false});if(!found||found.statusCode===404)return null;if(found.statusCode!==200||!found.stream)throw Error('AI_READ_FAILED');return JSON.parse(await new Response(found.stream).text())}
const put=(path,x,overwrite=false)=>blob.put(path,JSON.stringify(x),{access:'private',addRandomSuffix:false,allowOverwrite:overwrite,contentType:'application/json',cacheControlMaxAge:60});
const match=(x,s)=>x?.policy===POLICY&&x.selectionHash===s.chartPlanSha256&&x.sessionDate===s.session;
async function scopeFor(session,today,allowPC){
 const saved=await readSelection(session,blob);
 if(saved)return {...saved,scopeKind:'DAILY',sourceSession:saved.session};
 if(!allowPC||session!==today||!calendar.isJpxCashTradingDay(session))return null;
 const seed=JSON.parse(fs.readFileSync(path.join(process.cwd(),'week-seed.json'),'utf8'));
 const selected=seed.daily?.symbols,sourceSession=seed.daily?.session;
 if(seed.schema!=='ARK_SEMI_AUTO_WEEK_SEED_V1'||seed.orderTransmission!==false||!day(sourceSession)||sourceSession>session||session<seed.weekStart||session>seed.weekEnd||!Array.isArray(selected)||!selected.length||selected.length>47||new Set(selected).size!==selected.length||!selected.every(s=>typeof s==='string'&&/^[0-9A-Z]{4}\.T$/.test(s)&&seed.weekly.includes(s)))throw Error('PC_SCOPE_INVALID');
 const asOf=calendar.previousJpxCashTradingDays(session,1)[0];
 const chartPlanSha256=createHash('sha256').update(JSON.stringify({scopeKind:'PC_FALLBACK',session,sourceSession,asOf,selected})).digest('hex');
 return {session,asOf,selected,scopeKind:'PC_FALLBACK',sourceSession,chartPlanSha256};
}
const publicScope=s=>({session:s.session,asOf:s.asOf,selected:s.selected,scopeKind:s.scopeKind,sourceSession:s.sourceSession,chartPlanSha256:s.chartPlanSha256});
export default async function handler(req,res){
 res.setHeader('Cache-Control','private, no-store');
 if(process.env.VERCEL_ENV!=='preview')return res.status(403).json({error:'PREVIEW_ONLY'});
 try{
 const now=jst(),today=now.slice(0,10),slot=calendar.isJpxCashTradingDay(today)?activeSlot(now):null;
 const enabled=process.env.ARK_AI_RANK_ENABLED==='true'&&!!process.env.OPENAI_API_KEY;
 if(req.method==='GET'){
  const session=req.query?.session;if(!day(session))throw Error('BAD_SESSION');const selection=await scopeFor(session,today,req.query?.fallback==='1');
  if(!selection)return res.status(200).json({saved:null,slot:null,enabled,ready:false,serverTime:now});
  const all=await Promise.all(SLOTS.map(s=>read(pathFor(session,s))));const history=all.filter(x=>match(x,selection));const baseline=history.find(x=>x.fullEvaluation===true||x.slot==='08:50');return res.status(200).json({saved:history.at(-1)??null,history:history.map(x=>({slot:x.slot,savedAt:x.savedAt,usage:x.usage})),slot:session===today?slot:null,enabled,scope:publicScope(selection),fullEvaluationNeeded:!baseline,ready:session===today,serverTime:now,asOf:selection.asOf,completed:history.map(x=>x.slot)});
 }
 if(req.method!=='POST')return res.status(405).json({error:'METHOD'});
 if(!enabled)return res.status(503).json({error:'AI_RANK_NOT_ENABLED'});
 const input=typeof req.body==='string'?JSON.parse(req.body):req.body;
 const started=input?.startedAt,requestedSlot=input?.slot;
 if(!input||JSON.stringify(input).length>200000||!Array.isArray(input.rows)||!slot||!SLOTS.includes(requestedSlot)||typeof started!=='string'||started.slice(0,10)!==today||activeSlot(started)!==requestedSlot||!Number.isFinite(Date.parse(started))||Date.parse(started)>Date.now()||Date.now()-Date.parse(started)>15*60000||input.marketAsOf?.slice(0,10)!==today||Date.parse(input.marketAsOf)<Date.parse(started))throw Error('INPUT_OR_SLOT_INVALID');
 const selection=await scopeFor(today,today,input.scopeKind==='PC_FALLBACK');if(!selection||input.selectionHash!==selection.chartPlanSha256||input.rows.length!==selection.selected.length||new Set(input.rows.map(r=>r.symbol)).size!==selection.selected.length||!input.rows.every(r=>selection.selected.includes(r.symbol)))throw Error('DAILY_SCOPE_MISMATCH');
 const path=pathFor(today,requestedSlot),old=await read(path);if(match(old,selection))return res.status(200).json(old);if(old)throw Error('SLOT_ALREADY_USED');
 const history=await Promise.all(SLOTS.map(s=>read(pathFor(today,s))));
 const morning=history.find(x=>match(x,selection)&&(x.fullEvaluation===true||x.slot==='08:50'))??null;
 const numericOnly=!!morning;
 const safe=numericOnly?{...input,rows:input.rows.map(r=>({...r,board:null,disclosure:null}))}:input;
 prepare(safe);
 // A non-overwritable claim limits paid execution to one attempt per trading-day slot.
 try{await put(path+'.claim',{selectionHash:selection.chartPlanSha256,at:now})}catch{throw Error('SLOT_LOCKED_OR_STORAGE_ERROR')}
 let result=await evaluate(safe,{key:process.env.OPENAI_API_KEY,model:'gpt-6-luna',numericOnly});
 if(numericOnly)result=carryMorning(result,match(morning,selection)?morning:null);
 const saved={...result,slot:requestedSlot,scopeKind:selection.scopeKind,sourceSession:selection.sourceSession,fullEvaluation:!numericOnly,selectionHash:selection.chartPlanSha256,savedAt:new Date().toISOString()};
 await put(path,saved);console.info('ARK_AI_SLOT_SAVED '+JSON.stringify({session:today,slot:requestedSlot,usage:saved.usage,rows:saved.rows.length,apiCalls:saved.apiCalls}));return res.status(200).json(saved);
 }catch(e){return res.status(400).json({error:/^[A-Z0-9_]{1,80}$/.test(e.message)?e.message:'AI_EVALUATION_FAILED'});}
}
