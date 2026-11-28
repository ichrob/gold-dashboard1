// Draft only: do not expose until a dedicated secret, atomic one-shot
// admission ledger and Free-plan review are independently configured.
// Calls only the fixed synthetic read method; no upload or general proxy.
const PROBE="bob-r2-render-canary-v1";
const PATH="/v1/synthetic-probe";
const BODY='{"probe":"bob-r2-render-canary-v1"}';
const enc=new TextEncoder();
const hex=b=>Array.from(new Uint8Array(b),v=>v.toString(16).padStart(2,"0")).join("");
const fromHex=s=>Uint8Array.from(s.match(/../g),x=>parseInt(x,16));
const no=()=>new Response("Not found",{status:404,headers:{"Cache-Control":"no-store"}});
export default {
 async fetch(req,env){
  const url=new URL(req.url);
  if(req.method!=="POST"||url.pathname!==PATH||url.search||env.CANARY_ENABLED!=="true")return no();
  if(!/^[0-9a-f]{64}$/.test(env.CANARY_KEY_HEX||""))return no();
  if(req.headers.get("Content-Length")!==String(enc.encode(BODY).length))return no();
  const ts=req.headers.get("X-Bob-Timestamp")||"",nonce=req.headers.get("X-Bob-Nonce")||"",sig=req.headers.get("X-Bob-Signature")||"";
  if(!/^[0-9]{1,11}$/.test(ts)||!(/^[0-9a-f]{32}$/).test(nonce)||!(/^[0-9a-f]{64}$/).test(sig))return no();
  if(Math.abs(Math.floor(Date.now()/1000)-Number(ts))>30)return no();
  const bodyHash=hex(await crypto.subtle.digest("SHA-256",enc.encode(BODY)));
  const message=enc.encode("BOB-R2-CANARY-V1\nPOST\n"+PATH+"\n"+ts+"\n"+nonce+"\n"+bodyHash);
  const key=await crypto.subtle.importKey("raw",fromHex(env.CANARY_KEY_HEX),{name:"HMAC",hash:"SHA-256"},false,["verify"]);
  if(!await crypto.subtle.verify("HMAC",key,fromHex(sig),message))return no();
  if(!req.body)return no();
  const reader=req.body.getReader();
  const buffer=new Uint8Array(enc.encode(BODY).length);
  let used=0;
  try{
   while(true){
    const part=await reader.read();
    if(part.done)break;
    if(used+part.value.length>buffer.length){await reader.cancel();return no();}
    buffer.set(part.value,used);used+=part.value.length;
   }
  }finally{reader.releaseLock();}
  if(used!==buffer.length||new TextDecoder().decode(buffer)!==BODY)return no();
  // One global synthetic probe, never one admission per caller or nonce.
  // The table is provisioned separately, never automatically created here.
  // D1 uniqueness makes concurrent requests fail closed.
  try{
   const result=await env.ADMISSION.prepare("INSERT INTO bob_r2_canary_once_v1(probe, nonce, claimed_at) VALUES (?, ?, ?) ON CONFLICT(probe) DO NOTHING").bind(PROBE,nonce,Number(ts)).run();
   if(result.success!==true||result.meta?.changes!==1)return no();
   const receipt=await env.BRIDGE.probeSyntheticArchive();
   if(receipt?.verified!==true||receipt?.syntheticOnly!==true||receipt?.bytes!==194)return no();
   return Response.json({probe:PROBE,verified:true,syntheticOnly:true},{headers:{"Cache-Control":"no-store"}});
  }catch{return no();}
 }
};
