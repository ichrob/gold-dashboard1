// Private, synthetic-only queue consumer for the R2 RPC acceptance test.
// Deploy with service binding BRIDGE to bob-private-archive-bridge and
// KV binding RECEIPTS to the dedicated receipt key namespace.
// No public route, schedule, production data, or automatic retries.
const ID="bob-r2-rpc-acceptance-20261128-v1";
export default {
 fetch(){return new Response("Not found",{status:404});},
 async queue(batch,env){
  if(batch.messages.length!==1){batch.ackAll();return;}
  const m=batch.messages[0];
  if(m.body?.probe!==ID||m.attempts!==1){m.ack();return;}
  let receipt={probe:ID,verified:false,syntheticOnly:true};
  try{
    const result=await env.BRIDGE.probeSyntheticArchive();
    receipt.verified=result?.verified===true&&result?.syntheticOnly===true&&result?.bytes===194;
    receipt.bytes=receipt.verified?194:0;
  }catch(e){receipt.error="rpc-unconfirmed";}
  await env.RECEIPTS.put(ID,JSON.stringify(receipt),{expirationTtl:86400});
  m.ack();
 }
};
