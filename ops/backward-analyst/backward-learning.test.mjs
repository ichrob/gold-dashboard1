import assert from 'node:assert/strict';
import run from './backward-learning.mjs';
const MIN=60000, LEARN='backward-learning-v1';
globalThis.accountId='synthetic';
const state=new Map();let now=0,writes=0, gap=false, future=false;
const dayAt=t=>new Date(t).toISOString().slice(0,10);
const dayKey=d=>'day-'+(Math.floor(Date.parse(d+'T00:00:00Z')/86400000)%120);
const k=(name,key)=>name+':'+key;
Date.now=()=>now;
function rows(a,b){const out=[];for(let at=a;at<b;at+=MIN){if(gap&&at===b-10*MIN)continue;const v=3800+(at-a)/MIN*.01;out.push({open_time:at,d1_first_seen_ms:at+MIN+500,digest:'test-'+at,payload:JSON.stringify({instrument:'XAU/USD',openTime:at,isOpen:false,open:v,close:v+.01,low:v-.02,high:v+.02})});}return out}
function product(){const at=future?now+MIN:now-90*MIN,day=dayAt(now),t=new Date(at).toISOString();return {day,at,state:'modeled',payload:JSON.stringify({scope:'handset-membership-model-only',realOrders:false,executable:false,listReferenceAt:t,recordedAt:t,items:[{isin:'DE000TEST009',state:'intrinsic-only',currency:'EUR',termsBasis:'dated-issuer',termsDate:day,basis:{direction:'LONG',ko:3500,strike:3500,ratio:.1,usdEur:.92},goldAt:t,fxAt:t,fxEffectiveAt:t}]})}}
globalThis.cloudflare={request:async({body:{sql,params=[]}})=>{let results=[],n=0;
if(sql.includes("name='backward-analyst-learning' AND key IN"))results=[params[0],'latest'].map(key=>({key,payload:state.get(k('learn',key))})).filter(x=>x.payload);
else if(sql.includes("name='backward-analyst-learning' AND key LIKE"))results=[...state].filter(([a])=>a.startsWith('learn:day-')).map(([a,payload])=>({key:a.slice(6),payload}));
else if(sql.includes("FROM bob_candle_d1_head"))results=[{latest:Math.floor((now-2*MIN)/MIN)*MIN-MIN,revision:1,digest:'test'}];
else if(sql.includes("FROM bob_classic_morning"))results=[product()];
else if(sql.includes("FROM bob_candle_d1_revision"))results=rows(...params);
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning',?,?,?")){state.set(k('learn',params[0]),params[2]);n=1;}
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst-learning','latest'")){state.set(k('learn','latest'),params[1]);n=1;}
else if(sql.startsWith("INSERT INTO")&&sql.includes("'backward-analyst'")){const old=state.get(k('original',params[0]));if(!old||JSON.parse(old).hourKey!==params[5]||JSON.parse(old).status!=='evaluated'){state.set(k('original',params[0]),params[2]);n=2;}}
else if(sql.includes("name='backward-analyst-learning' AND key='latest'")){let p=state.get(k('learn','latest'));if(p)results=[{payload:p}]}
else if(sql.includes("name='backward-analyst' AND key=?")){let p=state.get(k('original',params[0]));if(p)results=[{payload:p}]}
else throw Error(sql);
writes+=n;return {result:[{success:true,results,meta:{rows_read:results.length,rows_written:n}}]}}};
function getLearning(){return JSON.parse(state.get(k('learn','latest')))}
function setDaily(d,vals){const days={schema:LEARN,day:d,slots:Array.from({length:12},(_,i)=>({at:Date.parse(d+'T08:00:00Z')+i*30*MIN,sides:{LONG:{state:'paired',results:vals.map(v=>({entered:true,net:v,stress:v,ko:false}))},SHORT:{state:'no-eligible-product'}}}))};state.set(k('learn',dayKey(d)),JSON.stringify(days))}
const dates=(start,n)=>Array.from({length:n},(_,i)=>dayAt(Date.parse(start+'T00:00:00Z')+i*86400000));
now=Date.parse('2026-12-10T15:28:00Z');
let r=await run();assert.equal(r.status,'evaluated');let l=getLearning();assert.equal(l.modelOnly,true);assert.equal(l.realOrders,false);assert.equal(l.sides.LONG.phase,'development');assert.equal(l.sides.LONG.todayPaired,0);assert.equal(l.inputSnapshots,1);assert.equal(l.sides.SHORT.todayPaired,0);
now=Date.parse('2026-12-10T16:58:00Z');await run();l=getLearning();assert.ok(l.sides.LONG.todayPaired>0);assert.equal(l.sides.SHORT.todayPaired,0);assert.equal(l.inputSnapshots,2);
const prevWrites=writes;const rr=await run();assert.equal(rr.status,'already-recorded');assert.equal(writes,prevWrites);
const slots=JSON.parse(state.get(k('learn',dayKey('2026-12-10')))).slots;assert.equal(new Set(slots.map(x=>x.at)).size,slots.length);assert.ok(slots.every(x=>x.at%(30*MIN)===0));assert.ok(slots.some(x=>x.sides.LONG.state==='product-not-yet-known'));
state.clear();future=true;await run();assert.equal(getLearning().sides.LONG.todayPaired,0);future=false;
state.clear();gap=true;await run();assert.equal(getLearning().sides.LONG.phase,'development');gap=false;
state.clear();
for(const d of dates('2026-12-10',10))setDaily(d,[-3,5,1,0,2]);
now=Date.parse('2026-12-21T15:58:00Z');await run();l=getLearning();assert.equal(l.sides.LONG.frozen.selected,'ema-15');assert.equal(l.sides.LONG.phase,'holdout');assert.equal(l.sides.LONG.holdoutSlots,0);assert.equal(l.sides.LONG.final,null);
const frozen=l.sides.LONG.frozen;
for(const d of dates('2026-12-22',10))setDaily(d,[0,5,100,100,100]); // Alternative holdout winners must not change frozen selection.
now=Date.parse('2027-01-04T15:58:00Z');await run();l=getLearning();assert.equal(l.sides.LONG.frozen.selected,frozen.selected);assert.equal(l.sides.LONG.final.status,'historically-superior-model-candidate');assert.equal(l.sides.LONG.final.realTradingApproved,false);
state.clear();for(const d of dates('2026-12-10',10))setDaily(d,[-3,5,1,0,2]);now=Date.parse('2026-12-21T15:58:00Z');await run();for(const d of dates('2026-12-22',10))setDaily(d,[2,-1,100,100,100]);now=Date.parse('2027-01-04T15:58:00Z');await run();assert.equal(getLearning().sides.LONG.final.status,'no-validated-superiority');
console.log('PASS: learning idempotence, fixed slots, missing/future products, directional isolation, frozen candidate, chronological holdout, negative test and no orders.');
