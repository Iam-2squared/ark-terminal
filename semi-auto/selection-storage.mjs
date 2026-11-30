const need=(ok,code)=>{if(!ok)throw Error(code)};
const day=x=>typeof x==='string'&&/^20\d{2}-\d{2}-\d{2}$/.test(x)&&Number.isFinite(Date.parse(x))&&new Date(x).toISOString().slice(0,10)===x;
export const selectionPath=session=>{need(day(session),'BAD_SESSION');return 'no11/daily/'+session+'.json'};
export function validateSaved(x,session){
 need(x?.schema==='ARK_SEMI_AUTO_DAILY_SELECTION_V1'&&x.orderTransmission===false&&x.productionReady===false&&x.session===session&&day(x.asOf)&&x.asOf<session,'BAD_SAVED_RESULT');
 need(Array.isArray(x.selected)&&x.selected.length>=1&&x.selected.length<=47&&new Set(x.selected).size===x.selected.length&&x.selected.every(s=>typeof s==='string'&&/^[0-9A-Z]{4}\.T$/.test(s)),'BAD_SAVED_SYMBOLS');
 need(Number.isInteger(x.weeklyCount)&&x.weeklyCount>=x.selected.length&&x.weeklyCount<=500&&['PASS','WAIT','REJECT','UNKNOWN'].every(k=>Number.isInteger(x.counts?.[k])&&x.counts[k]>=0)&&Object.values(x.counts).reduce((a,b)=>a+b,0)===x.weeklyCount&&x.counts.PASS>=x.selected.length,'BAD_SAVED_COUNTS');
 return x;
}
export async function saveSelection(x,blob){
 validateSaved(x,x.session);
 const saved={...x,savedAt:new Date().toISOString()};
 await blob.put(selectionPath(x.session),JSON.stringify(saved),{access:'private',addRandomSuffix:false,allowOverwrite:true,contentType:'application/json',cacheControlMaxAge:60});
 return saved;
}
export async function readSelection(session,blob){
 const found=await blob.get(selectionPath(session),{access:'private',useCache:false});
 if(found===null||found.statusCode===404)return null;
 need(found.statusCode===200&&found.stream,'BLOB_READ_FAILED');
 return validateSaved(JSON.parse(await new Response(found.stream).text()),session);
}
