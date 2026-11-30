import assert from 'node:assert/strict';
import {saveSelection,readSelection,selectionPath} from './selection-storage.mjs';
const mem=new Map();const blob={put:async(p,b,o)=>{assert.equal(o.access,'private');mem.set(p,b)},get:async(p,o)=>{assert.equal(o.access,'private');return mem.has(p)?{statusCode:200,stream:new Response(mem.get(p)).body}:null}};
const x={schema:'ARK_SEMI_AUTO_DAILY_SELECTION_V1',session:'2026-12-01',asOf:'2026-11-30',weeklyCount:2,counts:{PASS:2,WAIT:0,REJECT:0,UNKNOWN:0},selected:['1234.T','5678.T'],orderTransmission:false,productionReady:false};
assert.equal(await readSelection(x.session,blob),null);const saved=await saveSelection(x,blob);assert.deepEqual(await readSelection(x.session,blob),saved);
assert.throws(()=>selectionPath('../bad'),/BAD_SESSION/);await assert.rejects(saveSelection({...x,orderTransmission:true},blob),/BAD_SAVED_RESULT/);await assert.rejects(saveSelection({...x,selected:['1234.T','1234.T']},blob),/BAD_SAVED_SYMBOLS/);
console.log('Private storage contract tests PASS');
