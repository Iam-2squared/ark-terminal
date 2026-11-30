import {evaluate} from '../ai-score.mjs';
import {readSelection} from '../selection-storage.mjs';
import * as blob from '@vercel/blob';
const pathFor=session=>{if(typeof session!=='string'||!/^20\d{2}-\d{2}-\d{2}$/.test(session)||!Number.isFinite(Date.parse(session))||new Date(session).toISOString().slice(0,10)!==session)throw Error('BAD_SESSION');return 'no11/ai/'+session+'.json'};
export default async function handler(req,res){
 res.setHeader('Cache-Control','private, no-store');
 if(process.env.VERCEL_ENV!=='preview')return res.status(403).json({error:'PREVIEW_ONLY'});
 try{
 if(req.method==='GET'){
   const session=req.query?.session,selection=await readSelection(session,blob);
   if(!selection)return res.status(200).json({saved:null});
   const found=await blob.get(pathFor(session),{access:'private',useCache:false});
   if(!found||found.statusCode===404)return res.status(200).json({saved:null});
   if(found.statusCode!==200||!found.stream)throw Error('AI_READ_FAILED');
   const x=JSON.parse(await new Response(found.stream).text());
   return res.status(200).json({saved:x.selectionHash===selection.chartPlanSha256&&x.sessionDate===session?x:null});
 }
 if(req.method!=='POST')return res.status(405).json({error:'METHOD'});
 if(process.env.ARK_AI_RANK_ENABLED!=='true')return res.status(503).json({error:'AI_RANK_NOT_ENABLED'});
 if(!process.env.OPENAI_API_KEY||!process.env.ARK_AI_MODEL)return res.status(503).json({error:'AI_CONFIG_REQUIRED'});
 const input=typeof req.body==='string'?JSON.parse(req.body):req.body;
 if(!input||JSON.stringify(input).length>200000||!Array.isArray(input.rows))throw Error('INPUT_INVALID');
 const session=input.marketAsOf?.slice(0,10),selection=await readSelection(session,blob);
 if(!selection||input.rows.length!==selection.selected.length||new Set(input.rows.map(r=>r.symbol)).size!==selection.selected.length||!input.rows.every(r=>selection.selected.includes(r.symbol)))return res.status(400).json({error:'DAILY_SCOPE_MISMATCH'});
 const result=await evaluate(input,{key:process.env.OPENAI_API_KEY,model:process.env.ARK_AI_MODEL});
 const saved={...result,selectionHash:selection.chartPlanSha256,savedAt:new Date().toISOString()};
 await blob.put(pathFor(session),JSON.stringify(saved),{access:'private',addRandomSuffix:false,allowOverwrite:true,contentType:'application/json',cacheControlMaxAge:60});
 return res.status(200).json(saved);
 }catch(e){return res.status(400).json({error:/^[A-Z0-9_]{1,80}$/.test(e.message)?e.message:'AI_EVALUATION_FAILED'});}
}
