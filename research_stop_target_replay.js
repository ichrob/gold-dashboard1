'use strict';
// Offline research only. No network, storage, broker interface or live rule promotion.
// Frozen hypotheses: 12 closed structure bars, 14 true ranges, 1.5 ATR floor, 2R target.
function pairedStopReplay({entry,history,observations,control,horizonMinutes}){
 const minute=60000,maxGap=90000;
 const num=x=>typeof x==='number'&&Number.isFinite(x);
 const pos=x=>num(x)&&x>0;
 const clock=x=>Number.isSafeInteger(x)&&x>0;
 const original=x=>x?.instrument==='XAU/USD'&&x.estimated===false&&typeof x.source==='string'&&x.source.length>0;
 const fail=reason=>({available:false,reason,mode:'offline-spot-proxy',realOrders:false});
 if(!original(entry)||!pos(entry.price)||!clock(entry.at)||!['LONG','SHORT'].includes(entry.direction)||!Number.isInteger(horizonMinutes)||horizonMinutes<10||horizonMinutes>300||!Array.isArray(history)||!Array.isArray(observations))return fail('invalid-entry-or-horizon');
 const sign=entry.direction==='LONG'?1:-1;
 const geometry=(stop,target)=>pos(stop)&&pos(target)&&sign*(entry.price-stop)>0&&sign*(target-entry.price)>0;
 if(!geometry(control?.stop,control?.target))return fail('invalid-control-plan');
 // Only bars closed by the entry clock can contribute; need 80 contiguous minutes.
 const end=Math.floor(entry.at/minute)*minute,start=end-80*minute;
 const rows=history.filter(b=>clock(b?.openTime)&&b.openTime>=start&&b.openTime<end).sort((a,b)=>a.openTime-b.openTime);
 if(rows.length!==80||!rows.every((b,i)=>original(b)&&b.source===rows[0].source&&b.isOpen===false&&b.providerIsOpen!==true&&b.openTime===start+i*minute&&['open','high','low','close'].every(k=>pos(b[k]))&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)))return fail('missing-or-invalid-original-bars');
 const plans={control:{stop:control.stop,target:control.target}};
 for(const frame of [1,5]){
  const width=frame*minute,buckets=new Map();
  for(const b of rows){const key=Math.floor(b.openTime/width)*width;if(!buckets.has(key))buckets.set(key,[]);buckets.get(key).push(b);}
  const bars=[...buckets].filter(([k,g])=>k+width<=entry.at&&g.length===frame&&g[0].openTime===k).map(([,g])=>({high:Math.max(...g.map(b=>b.high)),low:Math.min(...g.map(b=>b.low)),close:g.at(-1).close}));
  const recent=bars.slice(-15);
  if(recent.length!==15)return fail('insufficient-closed-frame-bars');
  const ranges=recent.slice(1).map((b,i)=>Math.max(b.high-b.low,Math.abs(b.high-recent[i].close),Math.abs(b.low-recent[i].close)));
  const atr=ranges.reduce((s,x)=>s+x,0)/14;
  if(!pos(atr))return fail('invalid-atr');
  const structure=recent.slice(-12),buffer=.2*atr;
  const level=sign===1?Math.min(...structure.map(b=>b.low))-buffer:Math.max(...structure.map(b=>b.high))+buffer;
  const atrStop=entry.price-sign*1.5*atr;
  const stop=sign===1?Math.min(level,atrStop):Math.max(level,atrStop);
  const target=entry.price+sign*2*Math.abs(entry.price-stop);
  if(!geometry(stop,target))return fail('invalid-hypothesis-plan');
  plans['structure'+frame+'m']={stop,target,atr};
 }
 const arms=Object.fromEntries(Object.entries(plans).map(([name,p])=>[name,{...p,initialRisk:Math.abs(entry.price-p.stop),status:'open',mfe:0,mae:0}]));
 const deadline=entry.at+horizonMinutes*minute;
 let previous=entry.at,reason='missing-horizon-observation';
 for(const q of observations){
  if(Object.values(arms).every(a=>a.status==='closed'))break;
  if(!original(q)||q.source!==entry.source||!clock(q.at)||!pos(q.price)||q.at<=previous||q.at-previous>maxGap){reason='invalid-or-gapped-observation';break;}
  if(q.at>deadline+maxGap){reason='missing-horizon-observation';break;}
  previous=q.at;
  const move=sign*(q.price-entry.price);
  for(const a of Object.values(arms)){
   if(a.status!=='open')continue;
   a.mfe=Math.max(a.mfe,move);a.mae=Math.max(a.mae,-move);
   const exit=q.at>=deadline?'horizon':sign*(q.price-a.stop)<=0?'stop':sign*(q.price-a.target)>=0?'target':null;
   if(exit)Object.assign(a,{status:'closed',exitReason:exit,exitAt:q.at,exitObservedSpot:q.price,grossSpotMove:move,giveback:a.mfe-move,durationMinutes:(q.at-entry.at)/minute});
  }
 }
 for(const a of Object.values(arms))if(a.status==='open')Object.assign(a,{status:'inconclusive',reason});
 return {available:true,mode:'offline-spot-proxy',realOrders:false,pairedComplete:Object.values(arms).every(a=>a.status==='closed'),entryAt:entry.at,entrySpot:entry.price,direction:entry.direction,horizonMinutes,unit:'USD/oz',productNetResult:null,arms};
}
module.exports={pairedStopReplay};
