import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
// Run the exact private functions with a return before any I/O.
const src=readFileSync(new URL('./aurum_hourly.mjs',import.meta.url),'utf8');
const point=src.indexOf('const at=Date.now(),slot=');
assert.ok(point>0);
const fixture="const accountId='fixture';\n"+src.slice(0,point)+'return {phase,startDay,addTrial,decide,attribution,futureArm,checkPlan,planPaths,modelPair,approved,STUDY};};';
const core=await (await import('data:text/javascript;base64,'+Buffer.from(fixture).toString('base64'))).default();
const {phase,startDay,addTrial,decide,attribution,futureArm,checkPlan,planPaths,modelPair,approved,STUDY}=core;
const bar=(i,changes={})=>({instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5',
  isOpen:false,openTime:60000*(i+100),availableAt:60000*(i+101)+50,open:2000,close:2000,
  high:2000.2,low:1999.8,...changes});
test('regimes are decided from observed movement only',()=>{
 assert.equal(phase({maturity:'POSSIBLE_EXHAUSTION'}),'EXHAUSTION');
 assert.equal(phase({maturity:'UNCERTAIN'}),'MIXED');
 for(const dir of [-1,1])assert.equal(phase({maturity:'DIRECTIONAL',vector:[0,0,0,dir]}),dir>0?'UP':'DOWN');
});
test('20 earlier days, no overlap inflation, losses excluded, separate exit policy per side',()=>{
 const b=startDay(null,1);
 for(let d=1;d<=20;d++){
  startDay(b,d);
  for(let j=0;j<7;j++){
   addTrial(b,'UP_30_0',-4);addTrial(b,'UP_30_1',3);
   addTrial(b,'UP_30_LONGHOLD_TRAIL',2);addTrial(b,'UP_30_SHORTHOLD_TRAIL',-1);
  }
  assert.equal(decide(b,'UP',30).choice,12);
 }
 startDay(b,21);const x=decide(b,'UP',30);
 assert.equal(x.choice,1);assert.deepEqual(x.avoid,[0]);
 assert.deepEqual(x.exits,['HOLD_TRAIL','HOLD_FIXED']);
 assert.equal(decide(b,'DOWN',30).choice,12);assert.equal(decide(b,'UP',120).choice,12);
 addTrial(b,'UP_30_0',9000);assert.deepEqual(x,decide(b,'UP',30));
 assert.throws(()=>startDay(b,19));
});
test('negative stress results favor waiting across the entire candidate set',()=>{
 const b=startDay(null,1);
 for(let d=1;d<=20;d++){
  startDay(b,d);for(let i=0;i<12;i++)addTrial(b,'DOWN_60_'+i,-2);
 }
 const x=decide(startDay(b,21),'DOWN',60);
 assert.equal(x.choice,12);assert.equal(x.avoid.length,12);assert.equal(x.reason,'negative_stress_margin');
});
test('opportunity components reconcile, including two losses or a sign change',()=>{
 for(const a of [-10,0,11])for(const b of [-5,0,8]){
   const x=attribution(a,b);
   assert.equal(x.avoided+x.extraProfit-x.missed-x.extraLoss,b-a);
   if(a<=0)assert.equal(x.missed,0);
   if(a>=0)assert.equal(x.avoided,0);
 }
});
test('delayed fills, unfilled triggers, gaps and ambiguous candle risk ordering',()=>{
 const bars=Array.from({length:30},(_,i)=>bar(i)),long={side:'LONG',mode:'NOW'};
 assert.equal(futureArm(bars,1,{...long,mode:'BREAKOUT'}).entered,false);
 bars[0]=bar(0,{high:2005,low:1996});
 const fixed=futureArm(bars,1,long);
 assert.equal(fixed.net,-5-(1+1999/2000));assert.ok(fixed.stress<fixed.net);
 bars[0]=bar(0);bars[1]=bar(1,{open:1990,high:1991,close:1990,low:1989});
 assert.ok(futureArm(bars,1,long).net<-50);
 assert.ok(futureArm(bars,1,{...long,mode:'WAIT5'}).net>-3);
});
test('four exit policies only when still open, returns in basis points, no false trade',()=>{
 const b=startDay(null,1),p={minutes:120,plan:decide(b,'UP',120)};
 const raw=Array.from({length:120},(_,i)=>bar(i));
 const f={study:STUDY,riskFraction:.001,regime:'UP',start:raw[0].openTime};
 const v=checkPlan(b,f,p,raw,{},raw.at(-1).availableAt);
 assert.equal(v.selected.entered,false);
 assert.deepEqual(v.exitChecks.map(e=>e.deltas.length),[4,4]);
 assert.equal(v.comparisons[0].vsChoice.avoided,2);
 raw[0]=bar(0,{low:1980,high:2010});
 const q=checkPlan(b,f,p,raw,{},raw.at(-1).availableAt);
 assert.equal(q.exitChecks.filter(e=>e.deltas).length,0);
});
async function cohort(b,day,good=true){
 startDay(b,day);
 const p={minutes:30,benchmark:{p:day%2?.9:.7,median:1},analog:{p:day%2?.3:.1,median:-1}};
 await planPaths(b,[p],{maturity:'UNCERTAIN'},day);
 const f={day,issuedAt:day*86400000+1,study:STUDY,proof:'0'.repeat(64)};
 const y=(day%2===1)===good?1:-1;
 p.benchmark.median=y+1;p.analog.median=y-1;
 const calc=m=>({brier:(m.p-Number(y>0))**2,mae:1});
 await modelPair(b,f,p,{y,proof:'1'.repeat(64),benchmark:calc(p.benchmark),analog:calc(p.analog)});
 return p;
}
test('matched days freeze the combination before a separate validation period',async()=>{
 const b=startDay(null,1);
 for(let d=1;d<=40;d++){
  const p=await cohort(b,d);await cohort(b,d);
  assert.equal(p.weighted,undefined);
  assert.equal(p.trialWeight!==undefined,d>20);
  assert.equal(b.pairs[30].train,Math.min(d,20));
  assert.equal(b.pairs[30].valid,Math.max(0,d-20));
 }
 const z=b.pairs[30];assert.equal(z.stage,'review_required');
 assert.equal(await approved(z,30,41),false);
 const pair=await crypto.subtle.generateKey({name:'ECDSA',namedCurve:'P-256'},true,['sign','verify']);
 const pub=await crypto.subtle.exportKey('jwk',pair.publicKey);
 const msg=JSON.stringify([STUDY,'shadow-only',30,z.weight,z.evidence,z.closedDay]);
 const sig=Buffer.from(await crypto.subtle.sign({name:'ECDSA',hash:'SHA-256'},pair.privateKey,Buffer.from(msg))).toString('hex');
 const review={signature:sig,evidence:z.evidence,minutes:30};
 assert.equal(await approved(z,30,41,pub,[review]),true);
 assert.equal(await approved(z,30,40,pub,[review]),false);
 assert.equal(await approved({...z,weight:.8},30,41,pub,[review]),false);
 assert.equal(await approved(z,30,41,pub,[review,review]),false);
 assert.equal(await approved(z,30,71,pub,[review]),false);
});
test('underperforming frozen combination stays rejected',async()=>{
 const b=startDay(null,1);for(let d=1;d<=40;d++)await cohort(b,d,d<=20);
 assert.equal(b.pairs[30].stage,'rejected');
});
