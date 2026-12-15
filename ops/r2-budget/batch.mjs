// Staged bounded R2 adapter. A durable reservation covers ONE invocation,
// never a reusable global allowance. No new provider call when admission fails.
// The account coverage gate remains controlled by the central D1 ledger.
import {reserveR2Budget} from './reserve.mjs';

const MAX_BYTES=128*1024*1024;
const MAX_OPS=64;
const TTL=300_000;
const closed=()=>new Error('r2-budget-denied');
const valid=(n,max)=>Number.isSafeInteger(n)&&n>=0&&n<=max;
const sizeOf=value=>{
  if(typeof value==='string'){
    if(value.length>MAX_BYTES)throw closed();
    return new TextEncoder().encode(value).byteLength;
  }
  if(value instanceof ArrayBuffer||ArrayBuffer.isView(value))return value.byteLength;
  if(typeof Blob!=='undefined'&&value instanceof Blob)return value.size;
  // Unknown streams, multipart, or custom bodies must be bounded elsewhere.
  throw closed();
};

export async function openR2Batch(env, bindingName, id, maximum, now=Date.now()){
  const binding=env?.[bindingName],db=env?.R2_BUDGET;
  if(!binding||!db||env?.R2_BUDGET_BATCH_ENABLED!=='1'||
       env?.R2_PRIVATE_STANDARD_VERIFIED!=='1')throw closed();
  const expiry=Number(env.R2_D1_HEADROOM_UNTIL_MS);
  if(!Number.isSafeInteger(expiry)||expiry<now||expiry-now>TTL)
    throw closed();
  const {bytes,classA,classB}=maximum??{};
  if(!valid(bytes,MAX_BYTES)||!valid(classA,MAX_OPS)||!valid(classB,MAX_OPS)||
     classA+classB===0||(bytes>0&&classA===0))throw closed();
  if(!await reserveR2Budget(db,id,{bytes,classA,classB}))throw closed();
  // This reservation is deliberately burned if the response was ambiguous.
  // Never return unused capacity or transfer this object to another invocation.
  let remainingBytes=bytes,a=classA,b=classB,open=true;
  const consume=(ca,cb,n=0)=>{
    if(!open||Date.now()>expiry||remainingBytes<n||a<ca||b<cb)throw closed();
    remainingBytes-=n;a-=ca;b-=cb;
  };
  return Object.freeze({
    async put(key,value,opts={}){
      if(opts===null||typeof opts!=='object'||
         (opts.storageClass!==undefined&&opts.storageClass!=='Standard'))throw closed();
      const n=sizeOf(value);
      if(!valid(n,MAX_BYTES))throw closed();
      consume(1,0,n); // synchronously before the provider call, even if it fails
      return binding.put(key,value,{...opts,storageClass:'Standard'});
    },
    async get(key,opts){consume(0,1);return binding.get(key,opts);},
    async head(key){consume(0,1);return binding.head(key);},
    async list(opts){consume(1,0);return binding.list(opts);},
    close(){open=false;},
  });
}
