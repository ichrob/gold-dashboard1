// Offline behavioral test of the deployed Workflow source with simulated bindings.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");

(async()=>{
 const file=path.join(__dirname,"cloudflare","research-workflow-pilot.js");
 const source=fs.readFileSync(file,"utf8");
 const original='import { WorkflowEntrypoint } from "cloudflare:workers";';
 assert.ok(source.includes(original));
 const instrumented=source.replace(original,"class WorkflowEntrypoint { constructor(ctx,env){this.env=env;} }");
 const {BobArchiveWorkflow,default:http}=await import("data:text/javascript;base64,"+Buffer.from(instrumented).toString("base64"));
 const id="bob-archive-workflow-pilot-v1";
 const valid={payload:{probe:id}};
 let rpc=0, events=[];
 const runner=receipt=>new BobArchiveWorkflow({}, {BRIDGE:{async probeSyntheticArchive(){rpc++;return receipt;}}});
 const step={
  async do(name,options,fn){assert.equal(options.retries.limit,0);events.push(name);return fn();},
  async sleep(name,duration){assert.equal(duration,"2 seconds");events.push(name);}
 };
 const good={verified:true,syntheticOnly:true,bytes:194};
 for(const event of [{payload:null},{payload:{probe:"wrong"}},{payload:{probe:id,extra:1}},{payload:"{"},{payload:"x".repeat(129)},{payload:JSON.stringify([id])},{payload:JSON.stringify({probe:id,extra:1})}]){
  assert.deepEqual(await runner(good).run(event,step),{status:"rejected",syntheticOnly:true});
 }
 assert.equal(rpc,0);assert.deepEqual(events,[]);
 for(const bad of [null,{...good,bytes:193},{...good,syntheticOnly:false},{...good,verified:false}]){
  rpc=0;events=[];
  assert.deepEqual(await runner(bad).run(valid,step),{status:"unverified",syntheticOnly:true});
  assert.equal(rpc,1);assert.deepEqual(events,["verify-fixed-synthetic-archive"]);
 }
 rpc=0;events=[];
 assert.deepEqual(await runner(good).run(valid,step),{status:"verified",syntheticOnly:true,probe:id,archiveBytes:194});
 assert.equal(rpc,1);
 assert.deepEqual(events,["verify-fixed-synthetic-archive","release-compute-during-wait","finish-fixed-probe"]);
 rpc=0;events=[];
 assert.deepEqual(await runner(good).run({payload:JSON.stringify({probe:id})},step),{status:"verified",syntheticOnly:true,probe:id,archiveBytes:194});
 assert.equal(rpc,1);
 assert.deepEqual(events,["verify-fixed-synthetic-archive","release-compute-during-wait","finish-fixed-probe"]);
 assert.equal(http.fetch().status,404);
 console.log("Private archive workflow offline behavior verified");
})().catch(e=>{console.error(e);process.exitCode=1;});
