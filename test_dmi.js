const assert=require('assert'),fs=require('fs'),vm=require('vm');
const html=fs.readFileSync(__dirname+'/Bob.html','utf8');
for(const m of html.matchAll(/<script>([\s\S]*?)<\/script>/g))new vm.Script(m[1]);
const source=html.slice(html.indexOf('function dmiCalc('),html.indexOf('function confirmedMarketStructure'));
const ctx={};vm.createContext(ctx);vm.runInContext(source,ctx);
const now=1800000000000;
function rows(step,sign=1){const end=Math.floor(now/step)*step;return Array.from({length:100},(_,i)=>{const price=2000+sign*i;return {openTime:end-(100-i)*step,open:price,close:price,high:price+1,low:price-1,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5',isOpen:false};});}
const up=ctx.dmiCalc(rows(300000)),down=ctx.dmiCalc(rows(300000,-1));
assert(up.plusDI>up.minusDI);assert(down.minusDI>down.plusDI);assert(Math.abs(up.adx-down.adx)<1e-10);assert.equal(up.adx,100);
assert.equal(ctx.dmiCalc([]).available,false);
const flat=rows(300000).map(b=>({...b,open:2000,high:2000,low:2000,close:2000}));assert.equal(ctx.dmiCalc(flat).adx,0);
const bundle={history:{bars_by_tf:Object.fromEntries(Object.entries({'5m':300000,'15m':900000,'1h':3600000}).map(([k,v])=>[k,rows(v)]))}};
const baseline=JSON.stringify(ctx.dmiContext(bundle,now));assert(ctx.dmiContext(bundle,now).available);
const recovered=JSON.parse(JSON.stringify(bundle));
// An old session break must not invalidate 79 subsequent confirmed candles.
recovered.history.bars_by_tf['1h'].splice(20,1);
assert(ctx.dmiContext(recovered,now).available);
const recentGap=JSON.parse(JSON.stringify(bundle));
recentGap.history.bars_by_tf['1h'].splice(80,1);
assert.equal(ctx.dmiContext(recentGap,now).available,false);
const gapFrame=ctx.dmiContext(recentGap,now).frames['1h'];
assert.equal(gapFrame.boundary.previousOpenAt,recentGap.history.bars_by_tf['1h'][79].openTime);
assert.equal(gapFrame.boundary.nextOpenAt,recentGap.history.bars_by_tf['1h'][80].openTime);
assert.equal(gapFrame.boundary.missingIntervals,1);
assert.equal(gapFrame.boundary.reason,'unconfirmed-session-gap');
assert.equal(gapFrame.boundary.previousSource,'biquote · XAU/USD Broker/MT5');
assert.equal(gapFrame.boundary.nextSource,'biquote · XAU/USD Broker/MT5');
bundle.history.bars_by_tf['5m'].push({...rows(300000).at(-1),openTime:now,close:99999,isOpen:true});assert.equal(JSON.stringify(ctx.dmiContext(bundle,now)),baseline);
bundle.history.bars_by_tf['15m'].splice(90,1);
const subhour=ctx.dmiContext(bundle,now).frames['15m'];
assert.equal(subhour.available,true);
assert.equal(subhour.inputKind,'derived-complete-ohlc');
assert.equal(subhour.derivedFrom,'5m');
assert.equal(subhour.nativeConfirmedClosedBars,9);
const noChildren=JSON.parse(JSON.stringify(bundle));delete noChildren.history.bars_by_tf['5m'];
assert.equal(ctx.dmiContext(noChildren,now).frames['15m'].available,false);
const frozenSubhour=JSON.stringify(bundle);
const boundary=subhour.nativeBoundary;
for(const mutate of [
 a=>a.splice(a.findIndex(b=>b.openTime===boundary.previousOpenAt+900000),1),
 a=>a.push({...a.find(b=>b.openTime===boundary.previousOpenAt+900000)}),
 a=>a.find(b=>b.openTime===boundary.previousOpenAt+900000).providerIsOpen=true,
 a=>a.find(b=>b.openTime===boundary.previousOpenAt+900000).estimated=true,
 a=>a.find(b=>b.openTime===boundary.previousOpenAt+900000).source='XAUS · datierte XAU/USD-Historie',
 a=>a.find(b=>b.openTime===boundary.previousOpenAt+900000).instrument='GC=F'
]){
 const invalid=JSON.parse(frozenSubhour);mutate(invalid.history.bars_by_tf['5m']);
 assert.equal(ctx.dmiContext(invalid,now).frames['15m'].available,false);
}
// Corrupted off-grid native slots are not absent parent candles.
// Exact child data must never silently discard an explicitly malformed original.
const offGridParent=JSON.parse(frozenSubhour);
offGridParent.history.bars_by_tf['15m'][80].openTime+=1000;
assert.equal(ctx.dmiContext(offGridParent,now).frames['15m'].available,false);
assert.equal(JSON.stringify(bundle),frozenSubhour);
const fiveGap=JSON.parse(JSON.stringify(bundle));
fiveGap.history.bars_by_tf['5m'].splice(90,1);
const minuteEnd=Math.floor(now/60000)*60000;
fiveGap.history.bars_by_tf['1m']=Array.from({length:1000},(_,i)=>{
 const price=2000+i;
 return {openTime:minuteEnd-(1000-i)*60000,open:price,close:price,high:price+1,low:price-1,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5',isOpen:false};
});
const recovered5=ctx.dmiContext(fiveGap,now).frames['5m'];
assert.equal(recovered5.available,true);
assert.equal(recovered5.derivedFrom,'1m');
assert.equal(ctx.dmiContext(bundle,now+7200000).available,false);
const unlike=JSON.parse(JSON.stringify(bundle));
unlike.history.bars_by_tf['1h'].at(-8).source='XAUS · datierte XAU/USD-Historie';
const unlikeState=ctx.dmiContext(unlike,now);
assert.equal(unlikeState.frames['1h'].available,false,'mixed 1h sources must not be analysed as continuous');
assert.match(unlikeState.frames['1h'].reason,/Kerzenquelle/);
const unproven=JSON.parse(JSON.stringify(bundle));
delete unproven.history.bars_by_tf['5m'][95].source;
assert.equal(ctx.dmiContext(unproven,now).frames['5m'].available,false,'original source required');
const providerOpen=JSON.parse(JSON.stringify(bundle));
providerOpen.history.bars_by_tf['15m'][80].providerIsOpen=true;
assert.equal(ctx.dmiContext(providerOpen,now).frames['15m'].available,false,'provider-open bar must not act as closed');
const shortHistory=JSON.parse(JSON.stringify(bundle));
shortHistory.history.bars_by_tf['1h']=shortHistory.history.bars_by_tf['1h'].slice(-14);
const shortage=ctx.dmiContext(shortHistory,now);
assert.equal(shortage.frames['1h'].available,false);
assert.equal(shortage.frames['1h'].confirmedClosedBars,14);
assert.equal(shortage.frames['1h'].boundary,null);
assert.match(shortage.frames['1h'].reason,/14 zusammenhängende Original-Schlusskerzen/);

console.log('DMI tests passed: direction symmetry, ADX, flat/short history, closed bars, gaps, freshness, script syntax');

// Known weekday maintenance hour is accepted only for the observed hourly feeds.
const prior={openTime:Date.parse('2026-10-19T20:00:00Z'),source:'biquote · XAU/USD Broker/MT5'};
const after={...prior,openTime:Date.parse('2026-10-19T22:00:00Z')};
assert(ctx.dmiAdjacent(prior,after,3600000));
assert(!ctx.dmiAdjacent({...prior,source:'unknown'},{...after,source:'unknown'},3600000));
assert(!ctx.dmiAdjacent({...prior,openTime:prior.openTime-3600000},{...after,openTime:after.openTime-3600000},3600000));
assert(!ctx.dmiAdjacent(prior,after,300000));
assert(!ctx.dmiAdjacent(prior,{...after,openTime:after.openTime+3600000},3600000));
// New York winter time: pause moves to 22:00 UTC, not a fixed UTC hour.
assert(ctx.dmiAdjacent({...prior,openTime:Date.parse('2026-11-02T21:00:00Z')},{...after,openTime:Date.parse('2026-11-02T23:00:00Z')},3600000));
const sessionNow=Date.parse('2026-10-20T07:30:00Z');
const hourly=Array.from({length:80},(_,i)=>({...prior,openTime:Date.parse('2026-10-20T06:00:00Z')-(79-i)*3600000,open:2000+i,high:2002+i,low:1999+i,close:2001+i,instrument:'XAU/USD',isOpen:false})).filter(b=>new Date(b.openTime).getUTCHours()!==21);
const state=ctx.dmiContext({history:{bars_by_tf:{'1h':hourly}}},sessionNow);
assert(state.frames['1h'].available);assert(state.frames['1h'].sessionBreaks>0);
hourly.splice(hourly.length-5,1);
assert(!ctx.dmiContext({history:{bars_by_tf:{'1h':hourly}}},sessionNow).frames['1h'].available);

// Actual XAUS weekend boundary observed independently on 2026-10-26.
const friday={openTime:Date.parse('2026-10-23T20:00:00Z'),source:'XAUS · datierte XAU/USD-Historie'};
const sunday={...friday,openTime:Date.parse('2026-10-25T22:00:00Z')};
assert(ctx.dmiAdjacent(friday,sunday,3600000));
assert(!ctx.dmiAdjacent({...friday,source:'biquote · XAU/USD Broker/MT5'},{...sunday,source:'biquote · XAU/USD Broker/MT5'},3600000));
assert(!ctx.dmiAdjacent(friday,{...sunday,openTime:sunday.openTime+3600000},3600000));
assert(!ctx.dmiAdjacent({...friday,openTime:friday.openTime-3600000},sunday,3600000));
assert(!ctx.dmiAdjacent(friday,sunday,300000));
assert(ctx.dmiAdjacent({...friday,openTime:Date.parse('2026-10-30T20:00:00Z')},{...sunday,openTime:Date.parse('2026-11-01T23:00:00Z')},3600000));
const weekendRows=[...Array.from({length:17},(_,i)=>({...friday,openTime:friday.openTime-(16-i)*3600000})),...Array.from({length:20},(_,i)=>({...sunday,openTime:sunday.openTime+i*3600000}))].map((b,i)=>({...b,open:2000+i,high:2002+i,low:1999+i,close:2001+i,instrument:'XAU/USD',isOpen:false}));
assert(ctx.dmiContext({history:{bars_by_tf:{'1h':weekendRows}}},weekendRows.at(-1).openTime+3600000).frames['1h'].available);
weekendRows.splice(-3,1);
assert(!ctx.dmiContext({history:{bars_by_tf:{'1h':weekendRows}}},weekendRows.at(-1).openTime+3600000).frames['1h'].available);

 // Exact hourly shadow recovery from complete smaller candles, never mixed or partial.
const hourlyGap=JSON.parse(JSON.stringify(recentGap));
hourlyGap.history.bars_by_tf['30m']=rows(1800000);
const recoveredHour=ctx.dmiContext(hourlyGap,now).frames['1h'];
assert(recoveredHour.available);
assert.equal(recoveredHour.inputKind,'derived-complete-ohlc');
assert.equal(recoveredHour.derivedFrom,'30m');
assert.equal(recoveredHour.nativeConfirmedClosedBars,19);
assert.equal(recoveredHour.barAt,Math.floor(now/3600000)*3600000-3600000);
const aggregated=ctx.dmiExactHourly(rows(1800000),1800000,now);
const first=rows(1800000).filter(x=>x.openTime>=aggregated[0].openTime&&x.openTime<aggregated[0].openTime+3600000);
assert.equal(aggregated[0].open,first[0].open);
assert.equal(aggregated[0].close,first.at(-1).close);
assert.equal(aggregated[0].high,Math.max(...first.map(x=>x.high)));
assert.equal(aggregated[0].low,Math.min(...first.map(x=>x.low)));
for(const mutate of [
 a=>a.splice(-10,1), a=>a.push({...a.at(-10)}),
 a=>a[a.length-10].providerIsOpen=true,
 a=>a[a.length-10].estimated=true,
 a=>a[a.length-10].instrument='GC=F',
 a=>a[a.length-10].source='XAUS · datierte XAU/USD-Historie'
]){
 const partial=JSON.parse(JSON.stringify(hourlyGap));mutate(partial.history.bars_by_tf['30m']);
 assert.equal(ctx.dmiContext(partial,now).frames['1h'].available,false);
}
const archived=JSON.parse(JSON.stringify(recentGap));
archived.history.dmi_hourly_archive=rows(3600000);
const archiveFrozen=JSON.stringify(archived);
assert.equal(ctx.dmiContext(archived,now).frames['1h'].inputKind,'archive-original-series');
assert.equal(JSON.stringify(archived),archiveFrozen);
archived.history.dmi_hourly_archive=archived.history.dmi_hourly_archive.slice(0,-2);
assert.equal(ctx.dmiContext(archived,now).frames['1h'].available,false);
const alternative=JSON.parse(JSON.stringify(recentGap));
alternative.history.dmi_hourly_alternative=rows(3600000).map(x=>({...x,source:'XAUS · datierte XAU/USD-Historie'}));
assert.equal(ctx.dmiContext(alternative,now).frames['1h'].inputKind,'alternate-original-series');
assert.equal(ctx.dmiContext(alternative,now).frames['1h'].inputSource,'XAUS · datierte XAU/USD-Historie');
alternative.history.dmi_hourly_alternative=alternative.history.dmi_hourly_alternative.slice(0,-2);
assert.equal(ctx.dmiContext(alternative,now).frames['1h'].available,false);

 // Incomplete hours are only used in separate, explicitly modelled sensitivity.
const partialModelBundle=JSON.parse(JSON.stringify(recentGap));
const childStep=900000,end=Math.floor(now/childStep)*childStep;
const fullChildren=Array.from({length:160},(_,i)=>{
 const price=2000+i;return {openTime:end-(160-i)*childStep,open:price,close:price,high:price+1,low:price-1,instrument:'XAU/USD',source:'biquote · XAU/USD Broker/MT5',isOpen:false};
});
partialModelBundle.history.bars_by_tf['15m']=fullChildren.filter((_,i)=>i!==150);
const frozen=JSON.stringify(partialModelBundle);
const modelState=ctx.dmiContext(partialModelBundle,now),partial=modelState.partialHourModel;
assert.equal(modelState.frames['1h'].available,false);
assert.equal(modelState.available,false);
assert.equal(modelState.direction,'NEUTRAL');
assert.equal(partial.available,true);
assert.equal(partial.version,'dmi-partial-hour-shadow-v1');
assert.equal(partial.modelOnly,true);
assert.equal(partial.tradeApproved,false);
assert.equal(partial.estimatedHours,1);
assert.equal(partial.exactDerivedHours,30);
assert.equal(partial.missingChildSlots,1);
assert.equal(partial.lastOriginalChildAt,end-childStep);
assert.equal(partial.scenarios.length,3);
assert.equal(JSON.stringify(partialModelBundle),frozen);
for(const change of [
 a=>a.filter((_,i)=>i!==148), // no observed first child in partial hour
 a=>a.filter((_,i)=>i!==149), // insufficient coverage
 a=>a.filter((_,i)=>i<148||i>=151), // missing nearly whole hour
 a=>a.map((x,i)=>i===149?{...x,estimated:true}:x),
 a=>a.map((x,i)=>i===149?{...x,providerIsOpen:true}:x),
 a=>a.map((x,i)=>i===149?{...x,instrument:'GC=F'}:x),
 a=>a.map((x,i)=>i===149?{...x,source:'XAUS · datierte XAU/USD-Historie'}:x),
 a=>[...a,{...a[149]}],
 a=>a.slice(0,-4) // latest observed hour older; additionally check age below
]){
 const bad=change(partialModelBundle.history.bars_by_tf['15m']);
 const verdict=ctx.dmiPartialHourModel({'15m':bad},now+ (bad.length===155?3600000:0));
 assert.equal(verdict.available,false);
}
assert.equal(ctx.dmiPartialHourModel({'15m':fullChildren},now).available,false);
assert.equal(ctx.dmiPartialHourModel({'15m':partialModelBundle.history.bars_by_tf['15m']},now+7200000).available,false);
