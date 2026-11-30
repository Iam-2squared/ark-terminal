import {evaluate} from '../ai-score.mjs';
import fs from 'node:fs';
import path from 'node:path';
export default async function handler(req,res){
 res.setHeader('Cache-Control','no-store');
 if(req.method!=='POST')return res.status(405).json({error:'POST_ONLY'});
 // Never run paid inference from public production or without explicit deployment opt-in.
 if(process.env.VERCEL_ENV!=='preview'||process.env.ARK_AI_RANK_ENABLED!=='true')return res.status(503).json({error:'AI_RANK_NOT_ENABLED'});
 if(!process.env.OPENAI_API_KEY||!process.env.ARK_AI_MODEL)return res.status(503).json({error:'AI_CONFIG_REQUIRED'});
 try{
 const seed=JSON.parse(fs.readFileSync(path.join(process.cwd(),'week-seed.json'),'utf8'));
 const input=typeof req.body==='string'?JSON.parse(req.body):req.body;
 if(JSON.stringify(input).length>200000||!Array.isArray(input?.rows)||input.rows.length!==seed.daily.symbols.length||input.marketAsOf?.slice(0,10)!==seed.daily.session||!input.rows.every(r=>seed.daily.symbols.includes(r.symbol)))return res.status(400).json({error:'DAILY_SCOPE_MISMATCH'});
 const result=await evaluate(input,{key:process.env.OPENAI_API_KEY,model:process.env.ARK_AI_MODEL});
 return res.status(200).json(result);
 }catch(e){return res.status(400).json({error:/^[A-Z0-9_]{1,80}$/.test(e.message)?e.message:'AI_EVALUATION_FAILED'});}
}
