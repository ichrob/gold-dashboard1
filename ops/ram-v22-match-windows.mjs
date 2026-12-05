// Offline candidate selection for ram_experiment.py --matched-evidence.
// Windows must be independently verified, including job absence and log completeness.
// No API, SQL, timers, or intervention; output JSON is compatible with V21 evaluator.
import {readFileSync} from 'node:fs';
function matchWindows(p){
  const unknown = reason=>({status:"unknown",reason,pairs:[],causalProof:false});
  if(!p || typeof p.hypothesis!=="string" || !p.hypothesis.trim() || !["increase","decrease"].includes(p.direction) || !Array.isArray(p.windows) || p.windows.length>200) return unknown("invalid-input");
  const keys=["instance","revision","market_band","time_band","cpu_band","connection_band","concurrent_jobs","metric_definition"];
  const med=x=>{const s=[...x].sort((a,b)=>a-b);return (s[Math.floor((s.length-1)/2)]+s[Math.ceil((s.length-1)/2)])/2};
  const validText=s=>typeof s==="string" && s.trim() && !/^(unknown|unavailable)$/i.test(s.trim());
  const rejected=[];
  const windows=p.windows.flatMap((w,i)=>{
    if(!w || !keys.every(k=>validText(w[k])) || !validText(w.source) || w.coverageComplete!==true || !["observed","absent"].includes(w.eventStatus)) {rejected.push(i);return [];}
    const a=w.before,b=w.after;
    if(!Array.isArray(a)||!Array.isArray(b)||a.length!==b.length||a.length<3||a.length>60){rejected.push(i);return [];}
    const all=[...a,...b];
    if(!all.every((x,j)=>Array.isArray(x)&&x.length===3&&x.every(Number.isSafeInteger)&&x[0]>=0&&x[1]>=0&&x[2]>0&&x[2]===all[0][2]&&(!j||x[0]===all[j-1][0]+60))){rejected.push(i);return [];}
    const v=a.map(x=>100*x[1]/x[2]),n=Math.floor(v.length/3);
    return [{w,i,start:all[0][0],end:all.at(-1)[0],limit:all[0][2],pre:med(v),trend:med(v.slice(-n))-med(v.slice(0,n))}];
  });
  const occupied=[],pairs=[];
  const overlap=(a,b)=>a.start<=b.end&&b.start<=a.end;
  const unused=a=>!occupied.some(b=>overlap(a,b));
  const events=windows.filter(x=>x.w.eventStatus==="observed").sort((a,b)=>a.start-b.start||a.i-b.i);
  // A control needs uncontested absence on its own instance throughout the window.
  const controls = windows.filter(control => control.w.eventStatus === "absent"
    && !events.some(event => event.w.instance === control.w.instance && overlap(event, control)));
  for(const e of events){
    if(!unused(e))continue;
    const candidates=controls.filter(c=>unused(c) && !overlap(e,c) && c.limit===e.limit && c.w.before.length===e.w.before.length && keys.every(k=>c.w[k]===e.w[k]) && Math.abs(c.pre-e.pre)<=5 && Math.abs(c.trend-e.trend)<=3);
    candidates.sort((a,b)=>Math.abs(a.pre-e.pre)-Math.abs(b.pre-e.pre)||Math.abs(a.trend-e.trend)-Math.abs(b.trend-e.trend)||Math.abs(a.start-e.start)-Math.abs(b.start-e.start)||a.i-b.i);
    if(!candidates.length)continue;
    const c=candidates[0];occupied.push(e,c);
    const block=x=>Object.fromEntries([...keys,"source","before","after"].map(k=>[k,x.w[k]]));
    pairs.push({event:block(e),control:block(c),event_observed:true,control_event_absent:true});
  }
  return {hypothesis:p.hypothesis,direction:p.direction,status:pairs.length>=3?"candidate-pairs-ready":"insufficient-matched-windows",pairs,rejectedIndices:rejected,observedWindows:events.length,unmatchedObservedWindows:events.length-pairs.length,causalProof:false,automaticProductionChange:false};
}
function tests(){
 const base={instance:"db",revision:"r1",market_band:"active",time_band:"morning",cpu_band:"low",connection_band:"6",concurrent_jobs:"none-observed",metric_definition:"provider-total",source:"fixture",coverageComplete:true};
 const window=(t,status,pre=55)=>({...base,eventStatus:status,before:[0,1,2].map(i=>[t+60*i,pre,100]),after:[3,4,5].map(i=>[t+60*i,pre+10,100])});
 const input={hypothesis:"checkpoint-start",direction:"increase",windows:[window(0,"observed"),window(360,"absent"),window(720,"observed"),window(1080,"absent"),window(1440,"observed"),window(1800,"absent")]};
 const a=(x,m)=>{if(!x)throw Error(m)};
 a(matchWindows(input).pairs.length===3,"three disjoint");
 a(matchWindows({...input,windows:[window(0,"observed"),window(60,"absent")]}).pairs.length===0,"overlap");
 a(matchWindows({...input,windows:[window(0,"observed"),{...window(360,"absent"),revision:"r2"}]}).pairs.length===0,"revision");
 a(matchWindows({...input,windows:[window(0,"observed"),{...window(360,"absent"),coverageComplete:false}]}).pairs.length===0,"coverage");
 a(matchWindows({...input,windows:[window(0,"observed"),window(360,"absent",65)]}).pairs.length===0,"preload");
 a(matchWindows({...input,windows:[window(0,"observed"),window(360,"absent"),window(720,"observed")]}).pairs.length===1,"no reuse");
 a(matchWindows({...input,windows:[window(0,"observed"),{...window(360,"absent"),concurrent_jobs:"unknown"}]}).pairs.length===0,"unknown context");
 a(matchWindows(input).causalProof===false,"no causal proof");
 return "8 matched-window checks passed";
}
if(process.argv.includes('--self-test')) console.log(tests());
else {try{console.log(JSON.stringify(matchWindows(JSON.parse(readFileSync(0,'utf8'))),null,2));}catch{console.log(JSON.stringify({status:"unknown",reason:"invalid-json",pairs:[],causalProof:false}));process.exitCode=1;}}
