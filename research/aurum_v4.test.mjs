import test from 'node:test';
import {createHash} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('./aurum_hourly.mjs',import.meta.url),'utf8');
const before=source.slice(0,source.indexOf("if(options?.mode==='review')"));
const fixture="const accountId='fixture';"+before+"return {classicPeriod,CLASSIC_PROFILES,v4Study,v4Review,v4Learn,v4Context,v4Products,v4Responses,v4Skill,v4Trade,v4BobSource,v4FreezeReference,v4NetEur,v4Compare,v4Issuer,v4LaunchReceipt,V4_PARENT,V4_LAUNCH};};";
const core=await (await import('data:text/javascript;base64,'+Buffer.from(fixture).toString('base64'))).default();
const now=Date.parse('2026-12-11T12:00Z'),day='2026-12-11',minute=60000;
const bars=Array.from({length:61},(_,i)=>{const open=2000+i/5+Math.sin(i*.6);
return {open,high:open+1.5,low:open-.4,close:open+.2,openTime:now-(61-i)*minute}});
const prod={isin:'DE0000000000',d:1,strike:1900,ko:1999,ratio:.1,fx:.93,fxAt:now};
test('3072 reproducible paths, abstention benchmark, all waits, adverse regimes and product costs',()=>{
 const ps={rows:[prod,{isin:'DE0000000001',reason:'closed'}],completeList:false};
 const run=()=>core.v4Study(bars,ps,'MIXED',42),r=run();
 assert.deepEqual(r,run());assert.equal(r.paths,3072);assert.equal(r.countercases.length,4);
 assert.equal(r.noTradeNetBps,0);assert.equal(r.waiting.length,10);
 assert.equal(r.paperProductChoice.worstUtilityEur>=0,true);assert.equal(r.bestShadow.worstUtility>=0,true);
 assert.deepEqual(r.products[0].modelEur.map(v=>v.wait),[0,1,3,5,10]);assert.ok(r.products[0].koConditional>=0&&r.products[0].koConditional<=1);
 assert.equal(r.products[0].modelEur[0].advantageVsNow,0);assert.equal(r.products[1].reason,'closed');
 for(const a of r.waiting){assert.ok(a.tail<=a.mean);if(a.wait===0)assert.equal(a.pairedMeanVsNowBps,0)}
});
test('review only uses completed minutes, handles gap stops and a touched product barrier',()=>{
 const study={bestShadow:{d:1,wait:0},riskFraction:.01};
 const b=(o,h,l,c)=>({open:o,high:h,low:l,close:c});
 const first=b(100,100.5,99.5,100);
 assert.equal(core.v4Review(study,[first]).status,'holding');
 assert.equal(core.v4Review(study,[first,b(97,100,96,99)]).status,'closed');
 assert.equal(core.v4Review({...study,bestShadow:{d:0}},[first]).status,'no_virtual_position');
 assert.equal(core.v4Review({...study,bestShadow:{d:1,wait:3}},[first]).status,'observing');
 assert.equal(core.v4Review({...study,paperProductChoice:{isin:'x',d:1,wait:0,ko:98}},[first,b(97,100,96,99)]).status,'barrier_hit');
});
test('future, conflicting fixes and aged news cannot enter prospective features',()=>{
 const base={date:day,value:1.08,seen:now,unit:'EURUSD',url:'https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml',digest:'b'.repeat(64)};
 const first=core.v4Context({usd:base},null,now);assert.deepEqual(first.features,{});
 assert.equal(core.v4Context({usd:{...base,seen:now+1}},null,now).status.usd,'invalid_or_stale');
 assert.equal(core.v4Context({usd:{...base,value:1.09}},first.latest,now).status.usd,'older_or_revised');
 const later=core.v4Context({usd:base},{usd:{...base,date:'2026-12-10',value:1.07}},now);
 assert.ok(later.features.usd>0);assert.equal(first.status.yield10,'unavailable');
 const fed={...base,unit:'FOMC',url:'https://www.federalreserve.gov/feeds/press_monetary.xml',date:'2026-12-10',value:now-86400000};
 assert.deepEqual(core.v4Context({fed},null,now).features,{});
});
test('late or missing observations do not train, one date per regime and factor, current date excluded',()=>{
 const book={phases:{},factors:{},missing:0};
 const old={prospective:true,start:now,features:{usd:5},study:{regime:'MIXED',modelUp:.7,riskFraction:.005,bestShadow:{d:0},waiting:[]}};
 assert.equal(core.v4Learn(book,old,bars.slice(-30),false).status,'missing_or_late');
 assert.deepEqual(book.phases,{});core.v4Learn(book,old,bars.slice(-30),true);core.v4Learn(book,old,bars.slice(-30),true);
 assert.equal(book.phases.MIXED.length,1);assert.equal(book.factors.usd.length,1);
 assert.equal(core.v4Skill(book,'MIXED',day).priorDays,0);assert.equal(core.v4Responses(book).usd.days,1);
});
test('product snapshot rejects future membership, wrong day, duplicate rows and unavailable terms',()=>{
 const item={state:'issuer-terms-unconfirmed',isin:prod.isin},packet={realOrders:false,executable:false,scope:'handset-membership-model-only',
   listReferenceAt:new Date(now-minute).toISOString(),items:[item],modelTermsRecovery:{terms:{[prod.isin]:{contractClockVersion:2,
   termsBasis:'dated-issuer',termsDate:day,validBefore:null,checked:now-minute,direction:'LONG',ratio:.1,ko:1999,strike:1900,currency:'EUR',underlying:'XAU/USD'}}}};
 const rows=p=>core.v4Products({row:{day,at:now,payload:JSON.stringify(p)}},now,2000);
 assert.equal(rows(packet).rows[0].fx,null);assert.equal(rows(packet).rows[0].d,1);
 assert.equal(rows({...packet,items:[item,item]}).status,'invalid_product_snapshot');
 assert.equal(rows({...packet,listReferenceAt:new Date(now+1).toISOString()}).status,'invalid_product_snapshot');
 assert.equal(rows({...packet,modelTermsRecovery:null}).rows[0].reason,'contract_terms_unconfirmed');
});

test('one legacy parent can restore its immutable transition, unrelated hours do no I/O, tamper blocks',async()=>{
 const parent={sha:core.V4_PARENT,hour:now,last_modified:new Date(now+minute).toISOString()};
 const issuedAt=now+6*minute+1000,data={version:4,parent:parent.sha,action:'WAIT',realOrders:false,prospective:true,issuedAt,start:now+7*minute};
 const bytes=gzipSync(JSON.stringify(data)),sha=createHash('sha256').update(bytes).digest('hex'),o={key:core.V4_LAUNCH+sha+'.json.gz',size:bytes.length,last_modified:new Date(issuedAt+500).toISOString()};
 let n=0;
 globalThis.cloudflare={request:async x=>{n++;return x.query?{success:true,result:[o]}:bytes}};
 try{
  assert.equal(await core.v4LaunchReceipt({sha:'other'}),null);assert.equal(n,0);
  const got=await core.v4LaunchReceipt(parent);assert.equal(got.sha,sha);assert.deepEqual(got.v,data);
  bytes[2]^=1;await assert.rejects(core.v4LaunchReceipt(parent),/launch_digest/);
 }finally{delete globalThis.cloudflare}
});

test('same capital, fees, adverse gap and intrabar KO, cash and absent Bob are distinct',()=>{
 const raw=Array.from({length:30},()=>({open:2000,high:2000.1,low:1999.9,close:2000}));
 const c={...prod,wait:0},r=core.v4NetEur(c,raw,.01);
 const units=Math.floor(999/(100*.1*.93*1.0055));
 assert.equal(r.units,units);assert.equal(r.feesEur,2);
 assert.ok(Math.abs(r.netEur-(units*9.3*(.9945-1.0055)-2))<.0001);
 const snap={study:{paperProductChoice:c,riskFraction:.01}};
 const gap=core.v4Compare(snap,raw);assert.equal(gap.deltaVsBobEur,null);assert.equal(gap.cashNetEur,0);
 assert.equal(gap.costSensitivity[0].feePerOrderEur,.5);assert.equal(gap.costSensitivity[0].bobEur,null);
 assert.ok(gap.costSensitivity[0].aurumEur>r.netEur);assert.ok(gap.costSensitivity[1].aurumEur<r.netEur);
 snap.reference={status:'original_signal',choice:{isin:null}};
 assert.equal(core.v4Compare(snap,raw).deltaVsBobEur,r.netEur);
 raw[2].low=1998;assert.equal(core.v4NetEur(c,raw,.01).state,'knockout');
 assert.equal(core.v4NetEur({...c,wait:5},raw,.01).units,0);
});
test('Bob reference must exist before issue, be unambiguous, recent and carry the production rule',()=>{
 const r={origin:'background',recordedAt:new Date(now-1000).toISOString(),priceAt:now-2000,price:2000,
   ruleVersion:'intraday-trend-follow-v7',id:'a'.repeat(64),build:'b'.repeat(40),marketEvaluable:true,startEvidenceStatus:'valid',direction:'LONG'};
 const get=(records,clock=now)=>core.v4BobSource([{at:now/1000,payload:JSON.stringify({readOnly:true,records})}],clock);
 const b=get([r]);assert.equal(b.status,'original_signal');
 assert.equal(core.v4FreezeReference(b,{rows:[prod]},now).choice.isin,prod.isin);
 assert.equal(core.v4FreezeReference(b,{rows:[prod]},now+121000).status,'bob_signal_expired');
 assert.notEqual(get([r,{...r,direction:'SHORT'}]).status,'original_signal');
 assert.notEqual(get([{...r,recordedAt:new Date(now+1).toISOString()}]).status,'original_signal');
 assert.notEqual(get([r],now+121000).status,'original_signal');
 assert.equal(get([{...r,direction:'NEUTRAL'}]).d,0);
});
test('issuer packet is attached to the exact private list, time and content digests',()=>{
 const h='a'.repeat(64),r={isin:prod.isin,id:1,day,checked:now,state:'dated_issuer',sourceTimeRaw:day+'T01:00:00',
  direction:'LONG',ko:1999,strike:1900,ratio:.1,hashes:[h,h]};
 const read=(rows,snapshot=h,at=now)=>core.v4Issuer({snapshot,rows},{sha:h},at);
 assert.equal(read([r]).size,1);assert.equal(read([r],'b'.repeat(64)).size,0);
 assert.equal(read([r,r]).size,0);assert.equal(read([r],h,now+16*minute).size,0);
 assert.equal(read([{...r,hashes:[]}]).size,0);
});

test('original account cash flows, partial exits, zero, open positions and broken receipts',async()=>{
 const h=s=>createHash('sha256').update(s).digest('hex'),start=now-30*minute;
 const anchor={profile:'normal1000dec',campaign:'classic-model-price-20261210',minute:start-minute,
   startAt:start-3*minute,checkedAt:start-1000,status:'verified_flat',cash:1000,sha:h('anchor')};
 const empty=Object.fromEntries(core.CLASSIC_PROFILES.map(x=>[x,[]]));
 const entry={kind:'model-entry',caseId:h('position'),isin:prod.isin,modelOnly:true,executable:false,units:5,costModelEur:1.05,modelEntryPrice:20};
 const exit={...entry,kind:'model-target',modelExitPrice:22};
 let rows,events;
 function set(fills){
   events=[];rows=Array.from({length:30},(_,i)=>{
     const t=start+i*minute,sha=h(String(i)),prior=i?h(String(i-1)):anchor.sha;
     const ev=fills[i],packet=ev?{...empty,normal1000dec:[{...ev,at:t+5000}]}:empty,raw=JSON.stringify(packet);
     if(ev)events.push([t,raw]);
     return [t,sha,prior,JSON.stringify({receiptSha:sha,priorSha:prior,checked:8,priceCount:2,goldAt:t+1000,fxAt:t,inputSha:h('input'),eventSha:h(raw)})];
   });
 }
 globalThis.cloudflare={request:async({path})=>path==='/graphql'?{data:{viewer:{accounts:[{usage:[{sum:{rowsRead:2500}}],calls:[{sum:{requests:120}}]}]}}}:({result:{results:[rows,events].map(rows=>({rows,meta:{rows_written:0}}))}})};
 const score=a=>core.classicPeriod(start,a??anchor,0);
 try{
   set({1:entry,3:{...exit,units:2,costModelEur:1.022},4:{...exit,units:3,costModelEur:1.033}});
   const actual=await score();assert.equal(actual.netEur,6.895);assert.equal(actual.aurumMinusBobPer1000Eur,-6.895);
   assert.equal(actual.fills,3);assert.equal((await score({...anchor,cash:2000})).netPer1000Eur,3.4475);
   events.pop();assert.equal((await score()).netEur,null);
   set({1:entry});assert.equal((await score()).status,'position_open_at_end');
   set({});assert.equal((await score()).netEur,0);rows[15][2]=h('foreign state');assert.equal((await score()).netEur,null);
   set({});rows.splice(4,1);assert.equal((await score()).netEur,null);
   set({});const later={...anchor,minute:start+29*minute,sha:rows.at(-1)[1],entries:0,fees:0};
   assert.equal((await core.classicPeriod(start,later,0,true)).scope,'retrospective_account');
   assert.equal((await core.classicPeriod(start,{...later,entries:1},0,true)).netEur,null);
   assert.equal((await score({...anchor,checkedAt:start})).netEur,null);
 }finally{delete globalThis.cloudflare}
});
