import { WorkflowEntrypoint } from "cloudflare:workers";
const PROBE="bob-archive-workflow-pilot-v1";
export class BobArchiveWorkflow extends WorkflowEntrypoint {
 async run(event,step) {
  if(event.payload?.probe!==PROBE||Object.keys(event.payload).length!==1)
   return {status:"rejected",syntheticOnly:true};
  const receipt=await step.do("verify-fixed-synthetic-archive",{retries:{limit:0,delay:"1 second"},timeout:"20 seconds"},async()=>{
   const r=await this.env.BRIDGE.probeSyntheticArchive();
   return {verified:r?.verified===true&&r?.syntheticOnly===true&&r?.bytes===194};
  });
  if(!receipt.verified)return {status:"unverified",syntheticOnly:true};
  await step.sleep("release-compute-during-wait","2 seconds");
  return await step.do("finish-fixed-probe",{retries:{limit:0,delay:"1 second"},timeout:"10 seconds"},async()=>({
    status:"verified",syntheticOnly:true,probe:PROBE,archiveBytes:194
  }));
 }
}
export default {fetch(){return new Response("Not found",{status:404});}};
