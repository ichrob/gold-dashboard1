// Offline V22 attribution. No network, DB connection, polling or production action.
// Input: source, definition, samples=[high,low,rebound]; bytes, epoch-second timestamps.
// coTimed=true is an attestation by the data collector, not inferred here.
// episodeEvidence is a collector attestation: id, source, instance, epoch, start,
// end, maxGapSeconds and coverageComplete. The CLI cannot authenticate its source.
// Usage: node ops/ram-v22-attribution.mjs --self-test OR JSON on stdin.
import {readFileSync} from 'node:fs';
function attribute(payload) {
  const unknown = reason => ({status:"unknown",reason,causalProof:false,productionChanges:false});
  const valid = n => Number.isSafeInteger(n) && n >= 0;
  if (!payload || !["render-provider","isolated-cgroup"].includes(payload.source) || payload.definition !== "cgroup-v2-memory.current") return unknown("physical-metric-unverified");
  const s = payload.samples;
  if (!Array.isArray(s) || s.length !== 3) return unknown("need-high-low-rebound");
  const keys = ["usage","limit","anon","file","shmem","kernel","timestamp"];
  for (const x of s) {
    if (!x || !keys.every(k=>valid(x[k])) || x.limit===0 || x.shmem>x.file || typeof x.instance!=="string" || !x.instance.trim() || typeof x.epoch!=="string" || !x.epoch.trim() || /^(unknown|unavailable)$/i.test(x.instance.trim()) || /^(unknown|unavailable)$/i.test(x.epoch.trim()) || x.coTimed!==true) return unknown("incomplete-or-invalid-components");
  }
  if (!s.every(x=>x.instance===s[0].instance && x.epoch===s[0].epoch && x.limit===s[0].limit)) return unknown("instance-epoch-or-limit-changed");
  if (!(s[0].timestamp<s[1].timestamp && s[1].timestamp<s[2].timestamp && s[0].usage>s[1].usage && s[2].usage>s[1].usage)) return unknown("not-a-drop-rebound");
  const components = x => ({fileCache:x.file-x.shmem,shmem:x.shmem,anon:x.anon,kernel:x.kernel});
  const parts=s.map(components), sum=x=>Object.values(x).reduce((a,b)=>a+b,0);
  if (s.some((x,i)=>Math.abs(x.usage-sum(parts[i]))>Math.max(1048576,x.usage*.1))) return unknown("snapshot-accounting-gap");
  const compare = (i,j) => {
    const total=s[j].usage-s[i].usage;
    const delta=Object.fromEntries(Object.keys(parts[i]).map(k=>[k,parts[j][k]-parts[i][k]]));
    const residual=total-sum(delta);
    const aligned=Object.entries(delta).filter(([,v])=>v/total>=.7);
    const opposing=Object.values(delta).filter(v=>v/total<0).reduce((a,b)=>a+Math.abs(b),0);
    const winner=Math.abs(residual)<=Math.abs(total)*.2 && opposing<=Math.abs(total)*.2 && aligned.length===1 ? aligned[0][0]:null;
    return {totalBytes:total,deltaBytes:delta,residualBytes:residual,dominantCoMovement:winner};
  };
  const drop=compare(0,1),rebound=compare(1,2);
  const snapshots=s.map((x,i)=>({timestamp:x.timestamp,usageBytes:x.usage,
    limitBytes:x.limit,usagePct:100*x.usage/x.limit,componentsBytes:parts[i],
    residualBytes:x.usage-sum(parts[i]),
    shareOfUsagePct:Object.fromEntries(Object.entries(parts[i]).map(([k,v])=>[k,x.usage?100*v/x.usage:null]))}));
  const gapsSeconds = [s[1].timestamp - s[0].timestamp, s[2].timestamp - s[1].timestamp];
  const evidence = payload.episodeEvidence;
  const known = value => typeof value === "string" && value.trim().length > 0
    && !/^(unknown|unavailable)$/i.test(value.trim());
  const covered = evidence?.coverageComplete === true && known(evidence.id)
    && evidence.source === payload.source && evidence.instance === s[0].instance
    && evidence.epoch === s[0].epoch && valid(evidence.start) && valid(evidence.end)
    && evidence.start <= s[0].timestamp && evidence.end >= s[2].timestamp
    && valid(evidence.maxGapSeconds) && evidence.maxGapSeconds > 0
    && gapsSeconds.every(gap => gap <= evidence.maxGapSeconds);
  if (!covered) return {...unknown("episode-coverage-unverified"), status:"event-unverified",
    snapshots, gapsSeconds};
  const winner=drop.dominantCoMovement && drop.dominantCoMovement===rebound.dominantCoMovement ? drop.dominantCoMovement:null;
  return {status:winner?"component-co-movement":"mixed-or-inconclusive",component:winner,gapsSeconds,episodeEvidenceId:evidence.id,baseline:snapshots[0],low:snapshots[1],reboundSnapshot:snapshots[2],drop,rebound,source:payload.source,instance:s[0].instance,epoch:s[0].epoch,causalProof:false,productionChanges:false,notes:["File cache excludes shmem; no overlapping counters added.","Anonymous memory is not proof of PostgreSQL private memory.","No inference about reclaimability or workload causality."]};
}
function selftest(){
  const M=1048576, snap=(t,a,f,sh,k)=>({timestamp:t,anon:a*M,file:f*M,shmem:sh*M,kernel:k*M,usage:(a+f+k)*M,limit:256*M,instance:"db",epoch:"boot1",coTimed:true});
  const p={episodeEvidence:{id:"fixture",coverageComplete:true,source:"isolated-cgroup",instance:"db",epoch:"boot1",start:1,end:3,maxGapSeconds:1},source:"isolated-cgroup",definition:"cgroup-v2-memory.current",samples:[snap(1,90,100,20,10),snap(2,90,40,20,10),snap(3,90,100,20,10)]};
  const assert=(ok,msg)=>{if(!ok)throw Error(msg)};
  assert(attribute(p).component==="fileCache","file");
  assert(attribute({...p,samples:[snap(1,150,40,20,10),snap(2,90,40,20,10),snap(3,150,40,20,10)]}).component==="anon","anon");
  assert(attribute({...p,samples:[snap(1,90,100,80,10),snap(2,90,40,20,10),snap(3,90,100,80,10)]}).component==="shmem","shmem");
  assert(attribute({...p,definition:"provider-total-unspecified"}).status==="unknown","total only");
  assert(attribute({...p,samples:[p.samples[0],{...p.samples[1],epoch:"boot2"},p.samples[2]]}).status==="unknown","epoch");
  assert(attribute({...p,samples:[p.samples[0],{...p.samples[1],coTimed:false},p.samples[2]]}).status==="unknown","alignment");
  assert(attribute({...p,samples:[snap(1,120,70,20,10),snap(2,90,40,20,10),snap(3,120,70,20,10)]}).status==="mixed-or-inconclusive","mixed");
  assert(attribute({...p,samples:[p.samples[0],{...p.samples[1],usage:50*M},p.samples[2]]}).status==="unknown","accounting");
  assert(attribute({...p,samples:[p.samples[0],{...p.samples[1],shmem:100*M},p.samples[2]]}).status==="unknown","shmem overlap");
  assert(attribute(p).causalProof===false && attribute(p).productionChanges===false,"no causal claim");
  assert(attribute(p).baseline.componentsBytes.fileCache===80*M,"baseline cache");
  assert(attribute(p).baseline.residualBytes===0 && attribute(p).low.usageBytes===140*M,"accounting totals");
  assert(attribute(p).baseline.shareOfUsagePct.fileCache===40,"baseline share");
  return "13 synthetic checks passed";
}
if (process.argv.includes('--self-test')) console.log(selftest());
else { try { console.log(JSON.stringify(attribute(JSON.parse(readFileSync(0,'utf8'))),null,2)); } catch { console.log(JSON.stringify({status:'unknown',reason:'invalid-input',causalProof:false,productionChanges:false})); process.exitCode=1; } }
