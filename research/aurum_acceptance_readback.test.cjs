const assert=require('node:assert/strict');
const vm=require('node:vm');
const {createHash}=require('node:crypto');
const {gzipSync}=require('node:zlib');
const src=require('node:fs').readFileSync(require('node:path').join(__dirname,'aurum_acceptance_readback.mjs'),'utf8').trim().replace(/^export default /,'').replace(/;$/,'');
const p={p:.8,median:4,lo:-3,hi:9}, proof="a".repeat(64), actualProof="b".repeat(64);
const freeze=Date.parse("2026-12-14T17:00:00Z"), start=freeze+60000, issuedAt=start-10000;
const c={minutes:5,n:1,missing:0,brier:.04,mae:2,flat:6,covered:1};
const cohort=[1,5,15,30,60,120,300].map(m=>m===5?c:{minutes:m,n:0,missing:0,brier:0,mae:0,flat:0,covered:0});
const safe={action:"WAIT",realOrders:false,productionEligible:false,pending:[],settlements:[]};
const forecast={start,day:20801,issuedAt,proof,paths:[{minutes:5,benchmark:p}]};
function fixture(change){const a={...safe,prior:null,forecast,cohort};const b={...safe,forecast:null,cohort,settlements:[{...forecast,paths:[{minutes:5,benchmark:p,counted:true,result:{proof:actualProof,y:6,brier50:.25,maeFlat:6,benchmark:{p:.8,brier:.04,mae:2,covered:true}}}]}]},arr=[a,b];change?.(arr);let map={},rows=[],prior=null;for(const [i,x] of arr.entries()){x.prior=prior;const raw=gzipSync(JSON.stringify(x)),id=createHash("sha256").update(raw).digest("hex"),key="research/aurum-observed-pilot-1/"+(999999999-i)+"-"+id+".json.gz";map[key]=new Uint8Array(raw);rows.unshift({key,size:raw.length,last_modified:new Date(i===0?issuedAt+1000:start+360000).toISOString()});prior=id;}const cloudflare={request:async o=>{if(o.path==="/graphql")return {data:{viewer:{accounts:[{ops:[{sum:{requests:100}}],storage:[{dimensions:{bucketName:"bob-private-archive"},max:{payloadSize:100,metadataSize:100}}]}]}}};if(o.query)return {result:rows};return map[o.path.split("/objects/")[1]]}};return new Function("cloudflare","accountId","return ("+src+")()")(cloudflare,"test");}
(async()=>{const r=await fixture();assert.equal(r.uniqueScored,1);assert.equal(r.totals.find(x=>x.minutes===5).reconciled,true);const s=r.frozenShadow.results.find(x=>x.minutes===5);assert.equal(s.n,1);assert.ok(Math.abs(s.shadowBrier-.1225)<1e-8);assert.equal(s.shadowMaeBps,4);assert.equal(r.frozenShadow.days[0].settled,true);assert.equal(s.minDayCountReached,false);
await assert.rejects(fixture(arr=>{arr[1].settlements[0].paths[0].result.benchmark.mae=99}),/score mismatch/);
await assert.rejects(fixture(arr=>{arr[1].productionEligible=true}),/unsafe checkpoint/);
const before=await fixture(arr=>{arr[0].forecast.issuedAt=freeze-1;arr[1].settlements[0].issuedAt=freeze-1;});assert.equal(before.frozenShadow.results.find(x=>x.minutes===5).n,0);console.log("4/4 tests passed (recomputed scores, frozen shadow, corrupted score, unsafe checkpoint and pre-freeze exclusion)");})().catch(e=>{console.error(e);process.exit(1)});
