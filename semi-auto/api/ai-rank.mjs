import {evaluate,prepare,POLICY,SLOTS,activeSlot,carryMorning,AI_BATCH_SIZE,batchSymbols,resolveBatchIndex,appendBatch} from '../ai-score.mjs';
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
  const all=await Promise.all(SLOTS.map(s=>read(pathFor(session,s))));const history=all.filter(x=>match(x,selection));const baseline=new Set(history.flatMap(x=>x.fullSymbols??(x.fullEvaluation===true||x.slot==='08:50'?x.rows.map(r=>r.symbol):[])));const current=history.find(x=>x.slot===slot);return res.status(200).json({saved:history.at(-1)??null,history:history.map(x=>({slot:x.slot,savedAt:x.savedAt,usage:x.usage,complete:x.complete!==false})),slot:session===today?slot:null,enabled,scope:publicScope(selection),fullEvaluationNeeded:selection.selected.some(s=>!baseline.has(s)),ready:session===today,serverTime:now,asOf:selection.asOf,completed:history.filter(x=>x.complete!==false).map(x=>x.slot),nextBatch:current?.complete===false?current.batchCount:0,batchSize:AI_BATCH_SIZE,protocol:'ARK_AI_BATCH_4_V2'});
 }
 if(req.method!=='POST')return res.status(405).json({error:'METHOD'});
 if(!enabled)return res.status(503).json({error:'AI_RANK_NOT_ENABLED'});
 const input=typeof req.body==='string'?JSON.parse(req.body):req.body;
 const started=input?.startedAt,requestedSlot=input?.slot;
 if(!input||JSON.stringify(input).length>200000||!Array.isArray(input.rows)||!slot||!SLOTS.includes(requestedSlot)||typeof started!=='string'||started.slice(0,10)!==today||activeSlot(started)!==requestedSlot||!Number.isFinite(Date.parse(started))||Date.parse(started)>Date.now()||Date.now()-Date.parse(started)>15*60000||input.marketAsOf?.slice(0,10)!==today||Date.parse(input.marketAsOf)<Date.parse(started))throw Error('INPUT_OR_SLOT_INVALID');
 const selection=await scopeFor(today,today,input.scopeKind==='PC_FALLBACK');
 if(!selection||input.selectionHash!==selection.chartPlanSha256)throw Error('DAILY_SCOPE_MISMATCH');
 const index=resolveBatchIndex(selection.selected,input.rows,input.batchIndex),expected=batchSymbols(selection.selected,index);
 const path=pathFor(today,requestedSlot),old=await read(path);
 if(old&&!match(old,selection))throw Error('SLOT_ALREADY_USED');
 if(old&&old.complete!==false)return res.status(200).json(old);
 const next=old?.batchCount??0;
 if(index<next)return res.status(200).json(old);
 if(index!==next)throw Error('BATCH_OUT_OF_ORDER');
 if(!old&&await read(path+'.claim'))throw Error('LEGACY_SLOT_LOCKED');
 const history=await Promise.all(SLOTS.slice(0,SLOTS.indexOf(requestedSlot)).map(s=>read(pathFor(today,s))));
 const baseline=new Map();
 for(const x of history.filter(x=>match(x,selection))){const full=new Set(x.fullSymbols??(x.fullEvaluation===true||x.slot==='08:50'?x.rows.map(r=>r.symbol):[]));for(const r of x.rows)if(full.has(r.symbol)&&!baseline.has(r.symbol))baseline.set(r.symbol,r)}
 const numericOnly=expected.every(s=>baseline.has(s));
 const safe=numericOnly?{...input,rows:input.rows.map(r=>({...r,board:null,disclosure:null}))}:input;
 prepare(safe);
 const batchPath=path+'.batch-'+index;
 let result=await read(batchPath);
 if(result&&!match(result,selection))throw Error('SLOT_ALREADY_USED');
 if(!result){
   try{await put(batchPath+'.claim',{selectionHash:selection.chartPlanSha256,at:now})}catch{throw Error('BATCH_LOCKED_OR_STORAGE_ERROR')}
   result=await evaluate(safe,{key:process.env.OPENAI_API_KEY,model:'gpt-6-luna',numericOnly});
   if(numericOnly)result=carryMorning(result,{rows:[...baseline.values()]});
   result={...result,slot:requestedSlot,scopeKind:selection.scopeKind,sourceSession:selection.sourceSession,fullEvaluation:!numericOnly,selectionHash:selection.chartPlanSha256,savedAt:new Date().toISOString()};
   await put(batchPath,result);
 }
 const saved=appendBatch(old,result,selection.selected,index);
 await put(path,saved,!!old);
 console.info((saved.complete?'ARK_AI_SLOT_SAVED ':'ARK_AI_BATCH_SAVED ')+JSON.stringify({session:today,slot:requestedSlot,batch:index,usage:saved.usage,rows:saved.rows.length,apiCalls:saved.apiCalls}));
 return res.status(200).json(saved);
 }catch(e){const error=/^[A-Z0-9_]{1,80}$/.test(e.message)?e.message:'AI_EVALUATION_FAILED';console.warn('ARK_AI_REQUEST_STOP '+JSON.stringify({method:req.method,error}));return res.status(400).json({error});}
}
