const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const code=fs.readFileSync(path.join(__dirname,'real_trade_journal.js'),'utf8');
const ctx={window:{addEventListener(){}},document:{addEventListener(){}},localStorage:{getItem(){return null}},setInterval(){},console};
vm.runInNewContext(code,ctx);
const v=ctx.window.BobRealTrades.gainV3,now=Date.parse('2026-12-23T12:00:20Z'),source='biquote · XAU/USD Broker/MT5';
const stamp=t=>new Date(t).toISOString();
const product={isin:'DE0000000001',direction:'LONG',currency:'CHF',entry:10,quantity:4,ko:2750,goldReference:2800,referenceAt:stamp(now-3600000),referenceConfirmed:true,simpleSpotTurbo:true};
const ident=[product.isin,product.direction,product.currency,product.entry,product.quantity];
const snapshot={tradeId:'fixture',active:true,dir:'LONG',product,purchaseIdentity:ident,purchase:{at:stamp(now-3600000),totalCHF:42,feesCHF:2}};
const pos=(at=now,bid=14,ask=14.1,s=source)=>({id:'fixture',active:true,snapshot,pushDevices:1,observedProductProtection:{dataAt:at,bid,ask,source:s,brokerVerified:false,profitGross:(bid-10)*4}});
function bars(step,n,price=i=>2800+i*.1){
 const close=Math.floor(now/step)*step;return Array.from({length:n},(_,i)=>{const c=price(i);return {openTime:close-(n-i)*step,open:c,high:c+.5,low:c-.5,close:c,instrument:'XAU/USD',source,isOpen:false};});
}
function bundle(side='LONG'){
 const p=side==='LONG'?1:-1;
 return {spots:{spot_price_as_of:stamp(now-5000),xaus:2800,is_genuine_xauusd_spot:true},history:{bars_by_tf:{
  '1m':bars(60000,7,i=>2800+p*[0,1,2,3,3,2,1][i]),
  '5m':bars(300000,100,i=>2800+p*(i<76?Math.sin(i/3)*5+i*.12:[0,1,2,3,4,3,2,1,0,-1,-2,-1,0,1,2,3,4,5,4,3,2,1,0,-1][i-76])),
  '15m':bars(900000,3,i=>2800-p*i)}}};
}
test('1m momentum and acceleration are directional and original, both sides',()=>{
 for(const side of ['LONG','SHORT']){
  const s={...snapshot,dir:side,product:{...product,direction:side,ko:side==='LONG'?2750:2850}};
  const r=v.technical(s,bundle(side),now);
  assert.equal(r.momentum.weakening,true);assert.equal(r.accel.against,true);
  assert.ok(Number.isFinite(r.trend.adx));assert.ok(r.trend.adx>=0&&r.trend.adx<=100);
  assert.equal(r.ko.distance,50);assert.equal(r.ko.status,'warning');
  assert.equal(r.fib.levels.length,3);
 }
});
test('reject stale/future spot, estimated/partial/derived or gapped source candles',()=>{
 for(const delta of [-60001,1]){const b=bundle();b.spots.spot_price_as_of=stamp(now+delta);assert.equal(v.technical(snapshot,b,now).status,'insufficient-original-market-data');}
 for(const change of [r=>r[3].estimated=true,r=>r[3].providerIsOpen=true,r=>r[3].source='unknown',r=>r[3].derivedFrom='5m',r=>r[3].openTime-=60000,r=>r[3].low=9000,r=>r[3].instrument='GC=F',r=>r[3].isOpen=true]){
  const a=bars(60000,7);change(a);assert.equal(v.frame(a,60000,7,now),null);
 }
 const b=bundle();b.history.bars_by_tf['1m'][2].source='unknown';const result=v.technical(snapshot,b,now);assert.equal(result.momentum,null);assert.equal(result.trend,null);
});
test('native same-source 5m and 15m required for combined trend',()=>{
 const b=bundle();b.history.bars_by_tf['15m'].forEach(x=>x.source='XAUS · datierte XAU/USD-Historie');
 assert.equal(v.technical(snapshot,b,now).trend,null);
});
test('KO is saved-term reference only, correct LONG/SHORT and boundary',()=>{
 for(const side of ['LONG','SHORT']){
  const s={...snapshot,dir:side,product:{...product,direction:side,ko:side==='LONG'?2790:2810,goldReference:2800}};
  const b=bundle(side);assert.equal(v.technical(s,b,now).ko.status,'critical');
  b.spots.xaus=s.product.ko;assert.equal(v.technical(s,b,now).ko.status,'stored-barrier-crossed');
  s.product.referenceConfirmed=false;assert.equal(v.technical(s,b,now).status,'insufficient-original-market-data');
 }
});
test('exact active identity, original product quote age and gross check',()=>{
 assert.ok(v.quote(pos(),now));
 for(const p of [pos(now-90001),pos(now+1),pos(now,14,13),{...pos(),active:false},{...pos(),id:'wrong'},
  {...pos(),observedProductProtection:{...pos().observedProductProtection,brokerVerified:true}},
  {...pos(),observedProductProtection:{...pos().observedProductProtection,profitGross:999}},
  {...pos(),snapshot:{...snapshot,product:{...product,quantity:3}}}])assert.equal(v.quote(p,now),null);
});
test('three distinct quotes, trailing and gain ladder ratchet, mark crossing, no execution',()=>{
 let s=null,r;
 for(let i=0;i<6;i++){r=v.protect(s,v.quote(pos(now+(i-5)*25000,11+i,.1+11+i),now+(i-5)*25000));s=r.state;}
 assert.ok(s.stop>10);assert.ok(s.ladder>10);assert.ok(s.stage>=1);
 const before=s;
 const q={key:s.key,at:now+25000,bid:16.1,ask:16.2,entry:10,quantity:4};
 r=v.protect(s,q);assert.ok(r.state.stop>=before.stop);assert.ok(r.state.ladder>=before.ladder);
 r=v.protect(r.state,{...q,at:q.at+25000,bid:10.5,ask:10.6});assert.equal(r.status,'observed-model-level-crossed');assert.equal(r.state.hit,true);
 assert.ok(!('ordersPlaced' in r));assert.equal(v.protect(r.state,null).status,'no-current-quote');
});
test('source change, gap, duplicate and conflicting timestamps never ratchet on invalid data',()=>{
 const q=v.quote(pos(),now),r=v.protect(null,q);
 assert.equal(v.protect(r.state,q).state.points.length,1);
 assert.equal(v.protect(r.state,{...q,at:q.at-1}).status,'out-of-order');
 const bad=v.protect(r.state,{...q,bid:13});assert.equal(bad.status,'conflicting-quote');
 assert.equal(v.protect(bad.state,q).status,'conflicting-quote');
 for(const next of [{...q,key:'another'},{...q,at:q.at+180001},{...q,at:q.at+1}]){
  const result=v.protect(bad.state,next);assert.equal(result.state.points.length,1);assert.equal(result.state.stop,null);
 }
});
test('spread anomaly detected against prior original quotes and no fresh ratchet',()=>{
 let s=null,r;for(let i=0;i<4;i++){r=v.protect(s,{key:'a',at:1000+i*1000,bid:11+i*.1,ask:11+i*.1+.1,entry:10});s=r.state;}
 const result=v.protect(s,{key:'a',at:5000,bid:16,ask:17,entry:10});
 assert.equal(result.spreadWarning,true);assert.equal(result.state.stop,s.stop);assert.equal(result.state.ladder,s.ladder);
});
test('cached stop comparison stays unverified, identity, currency and fresh journal timestamp required',()=>{
 const evidence={kind:'observation',at:stamp(now-10000),payload:{planAfter:snapshot,cachedStopReview:{status:'cached-unverified-stop-comparison',brokerVerified:false,activeStopVerified:false,currency:'CHF',cachedStop:11,modelStop:12,retrievedAt:now-20000}}};
 let a=v.stopCheck(pos(),evidence,now,{available:true,currency:'CHF',stop:13});assert.equal(a.difference,-2);assert.equal(a.live,false);
 for(const e of [{...evidence,at:stamp(now-90001)},{...evidence,payload:{...evidence.payload,planAfter:{...snapshot,tradeId:'other'}}}])assert.equal(v.stopCheck(pos(),e,now),null);
 evidence.payload.cachedStopReview.activeStopVerified=true;assert.equal(v.stopCheck(pos(),evidence,now),null);
});
test('handy data freshness and local receipt separate from registered push',()=>{
 const good=v.health(pos(),now,now,true,'granted',[{key:JSON.stringify(['fixture',now-1000,'stop-hit']),at:now,state:'clicked'}]);
 assert.equal(good.data,true);assert.equal(good.connected,true);assert.equal(good.receipt.state,'clicked');
 assert.equal(v.health(pos(),now,now,false,'granted',[]).data,false);
 assert.equal(v.health(pos(),now,now-90001,true,'granted',[]).data,false);
 assert.equal(v.health(pos(),now,now,true,'denied',[{key:'["other",1,"stop-hit"]',at:now,state:'clicked'}]).receipt,null);
});
function historical(){
 const end=now-20000,s={...snapshot,active:false,closedAt:stamp(end)},t={id:'fixture',active:false,snapshot:s};
 const marks=[0,8,16,12,4],points=marks.map((mark,i)=>{const at=now-300000+i*60000,bid=10+(mark+2)/4;return {seq:i+1,kind:'observation',at:stamp(at+100),payload:{productProfitEvidence:{tradeId:'fixture',identity:ident,status:'observed-gross-only',source,brokerVerified:false,dataAt:at,bid,ask:bid+.1},acquisitionEvidence:{status:'estimated-before-sale-costs',series:[...ident,42,2,source],fxOriginalClockVerified:true,quoteAt:at,beforeSaleCostsCHF:mark}}};});
 const review={rankingStatus:'bounded-observed-marks-only',observations:5};return {t,points,review};
}
test('partial scenario from exactly observed original marks, fee for each sale, odd and one-piece positions',()=>{
 const {t,points,review}=historical(),replay=v.replayPoints(t,points,review,false);assert.ok(replay);
 const r=v.partial(replay,1);assert.equal(r.units,2);assert.equal(r.hold,3);assert.equal(r.split,4);assert.equal(r.delta,1);
 assert.equal(v.partial(replay,-1),null);assert.equal(v.partial(replay,NaN),null);assert.equal(v.partial(replay,100).status,'no-observed-trigger');
 assert.equal(v.partial({...replay,quantity:1},1),null);assert.equal(v.partial({...replay,quantity:3},1).units,1);
});
test('replay refuses missing pages, mismatched FX, identity, contradictory timestamps or missing bounds',()=>{
 const {t,points,review}=historical();
 assert.equal(v.replayPoints(t,points,review,true),null);
 assert.equal(v.replayPoints(t,points,{...review,observations:6},false),null);
 assert.equal(v.replayPoints({...t,snapshot:{...t.snapshot,closedAt:null}},points,review,false),null);
 const bad=JSON.parse(JSON.stringify(points));bad[2].payload.acquisitionEvidence.fxOriginalClockVerified=false;
 assert.equal(v.replayPoints(t,bad,review,false),null);
 const conflict=JSON.parse(JSON.stringify(points[2]));conflict.seq=10;conflict.payload.productProfitEvidence.bid+=1;
 assert.equal(v.replayPoints(t,[...points,conflict],review,false),null);
});
test('chronological out-of-sample shadow comparison no changing real rule',()=>{
 const {t,points,review}=historical(),r=v.replayLadder(v.replayPoints(t,points,review,false));assert.ok(Number.isFinite(r.delta));
 const cases=Array.from({length:12},(_,i)=>({start:1000+i*1000,end:1500+i*1000,delta:i-5}));
 assert.equal(v.learning(cases.slice(0,9)).status,'insufficient-chronological-cases');
 const result=v.learning(cases);assert.equal(result.earlier.n,6);assert.equal(result.later.n,6);assert.equal(result.ruleChanged,false);
 assert.equal(v.learning(cases.map(x=>({...x,start:1,end:2}))).cases,1);
});
test('V3 contains no network, new timer, order, capture or push calls',()=>{
 const block=code.slice(code.indexOf('const gainV3=(()=>{'),code.indexOf('function reviewProtection(r)'));
 assert.ok(!/\b(fetch|setInterval|setTimeout|XMLHttpRequest|sendBeacon|capture|request|showNotification)\s*\(/.test(block));
});
test('current cached broker comparison uses existing read payload without opening history',()=>{
 const t={...pos(),cachedStopReview:{status:'cached-unverified-stop-comparison',brokerVerified:false,activeStopVerified:false,currency:'CHF',cachedStop:11,modelStop:12,retrievedAt:now-20000,productQuoteAt:now}};
 assert.equal(v.stopCheck(t,null,now).difference,-1);
 assert.equal(v.stopCheck({...t,cachedStopReview:{...t.cachedStopReview,productQuoteAt:now-1000}},null,now),null);
});
test('integrated existing workflow renders V3 and local offline status without extra reads or writes',async()=>{
 class Node{
  constructor(tag='div'){this.tagName=tag.toUpperCase();this.childNodes=[];this._text='';this.style={};}
  append(...v){this.childNodes.push(...v);}
  replaceChildren(...v){this._text='';this.childNodes=[...v];}
  set textContent(x){this._text=String(x);this.childNodes=[];}
  get textContent(){return this._text+this.childNodes.map(x=>typeof x==='string'?x:x.textContent).join(' ');}
  setAttribute(){} addEventListener(){} querySelector(){return null;}
 }
 const el=Object.fromEntries(['bobPurchaseRecord','purchaseList','purchaseStatus','tradeWorkflow'].map(k=>[k,new Node()]));
 const handlers={},docEvents={},calls=[],intervals=[];
 const t=pos(now),localNow=Date.now(),local=localNow-now;
 t.observedProductProtection.dataAt+=local;
 const b=bundle();b.spots.spot_price_as_of=stamp(localNow-1000);
 for(const [tf,rs] of Object.entries(b.history.bars_by_tf)){const step={'1m':60000,'5m':300000,'15m':900000}[tf],end=Math.floor(localNow/step)*step;rs.forEach((r,i)=>r.openTime=end-(rs.length-i)*step);}
 const c={window:{addEventListener:(k,cb)=>handlers[k]=cb,liveBundleCache:b,BobTradeSync:{current:()=>snapshot,plan:()=>({available:true,stop:12,target:16,currency:'CHF'}),restore:()=>true}},
  document:{getElementById:id=>el[id],createElement:tag=>new Node(tag),createTextNode:x=>String(x),addEventListener:(k,cb)=>docEvents[k]=cb},localStorage:{getItem(){return null},setItem(){}},navigator:{onLine:true},Notification:{permission:'granted'},setInterval:(cb,ms)=>intervals.push(ms),AbortSignal,console,
  fetch:async(url,options)=>{calls.push([url,options.method,JSON.parse(options.body)]);return {ok:true,json:async()=>({trades:[t]})};},
  caches:{open:async()=>({match:async()=>null})}};
 vm.runInNewContext(code,c);docEvents.DOMContentLoaded();
 for(let i=0;i<5;i++)await new Promise(resolve=>setImmediate(resolve));
 assert.match(el.tradeWorkflow.textContent,/Gewinnschutz V3/);assert.match(el.tradeWorkflow.textContent,/Broker-Stopp: nicht aktuell belegt/);
 assert.equal(calls.length,1);assert.equal(calls[0][0],'/api/real-trades/read');assert.deepEqual(intervals,[30000]);
 c.navigator.onLine=false;handlers.offline();
 assert.match(el.tradeWorkflow.textContent,/GRAU – Datenabdeckung eingeschränkt/);assert.match(el.tradeWorkflow.textContent,/Browser offline/);
 assert.equal(calls.length,1);
});
test('historical replay assembles only already opened contiguous pages, bounded to 2000 rows',()=>{
 const {t,points,review}=historical();
 const first=v.historyPage(null,{events:points.slice(3),evaluation:{protectionReplay:review},more:true,nextBefore:4},null);
 assert.equal(first.complete,false);assert.equal(v.historyPage(first,{events:points.slice(0,3),more:false},2),null);
 const second=v.historyPage(first,{events:points.slice(0,3),more:false},4);
 assert.equal(second.complete,true);assert.equal(v.replayPoints(t,second.events,second.review,false).points.length,5);
 assert.equal(v.historyPage({...first,count:2000},{events:[points[0]],more:false},4),null);
 assert.equal(v.historyPage(second,{events:[points[0]],more:false},4),null);
});
