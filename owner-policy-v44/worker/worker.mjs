// V44 isolated policy administration, Workers Free + SQLite Durable Object.
// No network access from this worker, no R2, no orders, no authentication bypass.
const DEFAULT={limit:100,window:120,retention:10,role:"review"};
const OPTIONS={limit:[25,50,100,250,500,1000],window:[60,120,300],retention:[5,10,20],role:["read","review"]};
const FIXED={realOrders:"not-authorized-by-policy",authentication:"required",privacyBaseConsent:"unchanged",brokerAndGitHubPermissions:"unchanged"};
const DOMAIN=new TextEncoder().encode("BOB-OWNER-POLICY-V44\0");
const ZERO="0".repeat(64), MAX=16384, AUDIENCE="bob-owner-v44-policy";
const fail=()=>{throw new Error("request rejected")};
const require=(ok)=>{if(!ok)fail()};
const keys=(x,ks)=>x!==null&&typeof x==="object"&&!Array.isArray(x)&&Object.keys(x).sort().join("|")===[...ks].sort().join("|");
const canon=x=>x&&typeof x==="object"?(Array.isArray(x)?"["+x.map(canon).join(",")+"]":"{"+Object.keys(x).sort().map(k=>JSON.stringify(k)+":"+canon(x[k])).join(",")+"}"):JSON.stringify(x);
const eq=(a,b)=>canon(a)===canon(b);
const hex=b=>Array.from(b,x=>x.toString(16).padStart(2,"0")).join("");
const digest=async x=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(canon(x)))));
const rnd=()=>hex(crypto.getRandomValues(new Uint8Array(16)));
function b64(s){require(typeof s==="string"&&s.length>0&&s.length%4===0&&/^[A-Za-z0-9+/]+={0,2}$/.test(s));return Uint8Array.from(atob(s),c=>c.charCodeAt(0))}
function derToRaw(der){
  require(der.length>=8&&der.length<=72&&der[0]===0x30&&der[1]===der.length-2);
  let p=2;const out=new Uint8Array(64);
  for(let i=0;i<2;i++){
    require(der[p++]===2);let n=der[p++];require(n>=1&&n<=33&&p+n<=der.length);
    let a=der.slice(p,p+n);p+=n;
    require((a[0]&128)===0&&!(n>1&&a[0]===0&&(a[1]&128)===0));
    if(a[0]===0&&a.length>1)a=a.slice(1);
    require(a.length<=32);out.set(a,i*32+32-a.length);
  }
  require(p===der.length);return out;
}
// Strict JSON lexical parse: reject duplicate keys and excessive nesting.
function strictJSON(text) {
  let p=0;const ws=()=>{while(/\s/.test(text[p]||"")&&p<text.length)p++};
  function value(depth){
    require(depth<=16);ws();const ch=text[p];
    if(ch==="{"||ch==="["){
      let obj=ch==="{"?Object.create(null):[];p++;ws();const end=ch==="{"?"}":"]";
      if(text[p]===end){p++;return obj}
      while(true){ws();if(ch==="{"){const k=string();require(!Object.hasOwn(obj,k));ws();require(text[p++]===":");obj[k]=value(depth+1)}else obj.push(value(depth+1));
        ws();if(text[p]===end){p++;return obj}require(text[p++]===",")}
    }
    if(ch==='"')return string();
    const m=/^(true|false|null|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?)/.exec(text.slice(p));
    require(m);p+=m[0].length;const v=JSON.parse(m[0]);require(typeof v!=="number"||Number.isFinite(v));return v;
  }
  function string(){require(text[p]==='"');let start=p++;while(p<text.length){let ch=text[p++];if(ch==="\\"){p++;continue}if(ch==='"')return JSON.parse(text.slice(start,p))}fail()}
  let out=value(0);ws();require(p===text.length);return out;
}
function checked(p){require(keys(p,Object.keys(OPTIONS)));for(const k of Object.keys(OPTIONS))require(OPTIONS[k].includes(p[k]));return {...p}}
export function permitsSimulation(p,amount,mode){return mode==="simulation"&&Number.isSafeInteger(amount)&&amount>0&&amount<=checked(p).limit}
export function permitsMetadata(p){return checked(p).role==="review"}
export function checks(p){
  p=checked(p);const r={simulation_at_limit:permitsSimulation(p,p.limit,"simulation"),simulation_over_limit_denied:!permitsSimulation(p,p.limit+1,"simulation"),negative_denied:!permitsSimulation(p,-1,"simulation"),bool_denied:!permitsSimulation(p,true,"simulation"),live_order_denied:!permitsSimulation(p,1,"live"),broker_order_denied:!permitsSimulation(p,1,"broker"),bounded_approval:OPTIONS.window.includes(p.window),bounded_metadata_view:OPTIONS.retention.includes(p.retention),metadata_access:permitsMetadata(p)===(p.role==="review"),fixed_protections:true};
  require(Object.values(r).every(Boolean));return r;
}
async function auth(envelope,jwk,now,consumer=false){
  require(keys(envelope,["payload","signature"]));let raw=b64(envelope.payload),sig=b64(envelope.signature);
  require(raw.length<=8192);
  const pub=typeof jwk==="string"?strictJSON(jwk):jwk;
  require(pub.kty==="EC"&&pub.crv==="P-256"&&typeof pub.x==="string"&&typeof pub.y==="string"&&!Object.hasOwn(pub,"d"));
  const key=await crypto.subtle.importKey("jwk",pub,{name:"ECDSA",namedCurve:"P-256"},false,["verify"]);
  const bytes=new Uint8Array(DOMAIN.length+raw.length);bytes.set(DOMAIN);bytes.set(raw,DOMAIN.length);
  require(await crypto.subtle.verify({name:"ECDSA",hash:"SHA-256"},key,derToRaw(sig),bytes));
  const r=strictJSON(new TextDecoder("utf-8",{fatal:true}).decode(raw));
  require(keys(r,["audience","timestamp","nonce","action","body"])&&r.audience===(consumer?"bob-v44-policy-consumer":AUDIENCE)&&Number.isSafeInteger(r.timestamp)&&Math.abs(now-r.timestamp)<=60&&typeof r.nonce==="string"&&/^[0-9a-f]{32}$/.test(r.nonce)&&(consumer?["evaluate-simulation","metadata-policy"]:["read","journal","preview","restore-preview","apply"]).includes(r.action)&&r.body&&typeof r.body==="object"&&!Array.isArray(r.body));return r;
}
const initial=()=>({revision:0,policy:{...DEFAULT},previous:null,head:ZERO,journal:[],nonces:{},drafts:{}});
async function verify(s){
  let prior=ZERO,active=DEFAULT,rev=0,previous=null;
  for(const row of s.journal){const e=row.event;rev++;require(e.revision===rev&&row.previousHash===prior&&eq(e.before,active)&&row.hash===await digest({previous:prior,event:e}));previous=active;active=checked(e.after);prior=row.hash}
  require(s.revision===rev&&s.head===prior&&eq(s.policy,active)&&eq(s.previous,previous));
}
const state=s=>({revision:s.revision,policy:s.policy,previous:s.previous,head:s.head,fixed:FIXED,scope:"policy-administration-only"});
// Single SQLite DO, transactional state; cap history/nonce/draft sizes to stay within free storage and CPU.
// The full retained journal is verified before every operation; when full, fail closed, no truncation.
export async function processRequest(storage,request,jwk,now=Math.floor(Date.now()/1000),consumer=false){
  let r=await auth(request,jwk,now,consumer);
  return storage.transaction(async tx=>{
    const s=await tx.get("policy")||initial();await verify(s);
    for(const [n,expiry] of Object.entries(s.nonces))if(expiry<now)delete s.nonces[n];
    for(const [id,d] of Object.entries(s.drafts))if(d.expires<=now)delete s.drafts[id];
    const nonce=(consumer?"bob:":"owner:")+r.nonce;require(!Object.hasOwn(s.nonces,nonce)&&Object.keys(s.nonces).length<256);s.nonces[nonce]=now+121;
    const b=r.body;let out;
    if(consumer){
      if(r.action==="evaluate-simulation"){require(keys(b,["amount","mode"])&&Number.isSafeInteger(b.amount)&&typeof b.mode==="string");out={revision:s.revision,allowed:permitsSimulation(s.policy,b.amount,b.mode),scope:"virtual-only"}}
      else {require(keys(b,[]));out={revision:s.revision,allowed:permitsMetadata(s.policy),retention:s.policy.retention,scope:"metadata-only"}}
    }else if(r.action==="read"){require(keys(b,[]));out={...state(s),options:OPTIONS}}
    else if(r.action==="journal"){require(keys(b,[])&&permitsMetadata(s.policy));out={revision:s.revision,head:s.head,entries:s.journal.slice(-s.policy.retention).reverse()}}
    else if(r.action==="preview"||r.action==="restore-preview"){
      const restore=r.action==="restore-preview";
      require(keys(b,restore?["expectedRevision"]:["expectedRevision","policy"])&&b.expectedRevision===s.revision);
      const target=restore?s.previous:checked(b.policy);require(target&&!eq(target,s.policy)&&Object.keys(s.drafts).length<8&&s.revision<100);
      const d={id:rnd(),revision:s.revision,before:s.policy,after:target,mode:restore?"restore":"change",expires:now+s.policy.window,tests:checks(target),fixed:FIXED};
      s.drafts[d.id]=d;out={draft:d,digest:await digest(d)};
    }else{
      require(keys(b,["draftId","digest"])&&typeof b.draftId==="string"&&/^[a-f0-9]{32}$/.test(b.draftId)&&typeof b.digest==="string"&&/^[a-f0-9]{64}$/.test(b.digest));
      const d=s.drafts[b.draftId];require(d&&d.expires>now&&b.digest===await digest(d)&&d.revision===s.revision&&eq(d.before,s.policy)&&eq(d.tests,checks(d.after))&&eq(d.fixed,FIXED)&&s.revision<100&&(d.mode!=="restore"||eq(d.after,s.previous)));
      const e={revision:s.revision+1,time:now,mode:d.mode,before:s.policy,after:d.after,draftDigest:b.digest};
      const hash=await digest({previous:s.head,event:e});
      s.journal.push({event:e,previousHash:s.head,hash});s.previous=s.policy;s.policy=checked(d.after);s.revision=e.revision;s.head=hash;s.drafts={};await verify(s);out={...state(s),tests:d.tests};
    }
    require(new TextEncoder().encode(canon(s)).length<=100000);await tx.put("policy",s);return out;
  });
}
const response=(status,data)=>new Response(JSON.stringify(data),{status,headers:{"content-type":"application/json","cache-control":"no-store","x-content-type-options":"nosniff"}});
async function boundedBody(req){
  const type=req.headers.get("content-type")?.split(";")[0];require(type==="application/json");
  const len=req.headers.get("content-length");if(len!==null)require(/^\d+$/.test(len)&&Number(len)<=MAX);
  const reader=req.body?.getReader();require(reader);const chunks=[];let size=0;
  try{while(true){const r=await reader.read();if(r.done)break;size+=r.value.length;require(size<=MAX);chunks.push(r.value)}}finally{await reader.cancel().catch(()=>{})}
  let raw=new Uint8Array(size),p=0;for(const c of chunks){raw.set(c,p);p+=c.length}
  return strictJSON(new TextDecoder("utf-8",{fatal:true}).decode(raw));
}
export class PolicyStore {
  constructor(ctx,env){this.ctx=ctx;this.env=env}
  async fetch(req){
    const consumer=new URL(req.url).pathname==="/v44/bob";const jwk=consumer?this.env.BOB_PUBLIC_JWK:this.env.OWNER_PUBLIC_JWK;
    if(!jwk||!this.env.OWNER_PUBLIC_JWK)return response(503,{ok:false,error:"trusted enrollment required"});
    try{const env=await boundedBody(req);const result=await processRequest(this.ctx.storage,env,jwk,Math.floor(Date.now()/1000),consumer);return response(200,{ok:true,result})}catch{return response(403,{ok:false,error:"request rejected"})}
  }
}
export default {async fetch(req,env){
  const url=new URL(req.url);
  if(url.protocol!=="https:"||url.search)return response(404,{ok:false});
  if(url.pathname==="/health"&&req.method==="GET")return response(200,{ok:true,version:"44",scope:"isolated-policy-administration",enrollment:env.OWNER_PUBLIC_JWK?"configured":"required",bobEnrollment:env.BOB_PUBLIC_JWK?"configured":"required",render:false,orders:false});
  if(!["/v44/policy","/v44/bob"].includes(url.pathname)||req.method!=="POST")return response(404,{ok:false});
  const consumer=url.pathname==="/v44/bob";const jwk=consumer?env.BOB_PUBLIC_JWK:env.OWNER_PUBLIC_JWK;
  if(!jwk||!env.OWNER_PUBLIC_JWK)return response(503,{ok:false,error:"trusted enrollment required"});
  if(!env.POLICY_STORE)return response(503,{ok:false,error:"storage not configured"});
  try {
    const envelope=await boundedBody(req);await auth(envelope,jwk,Math.floor(Date.now()/1000),consumer);
    return env.POLICY_STORE.get(env.POLICY_STORE.idFromName("owner-policy-v44")).fetch(new Request(req.url,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(envelope)}));
  } catch {return response(403,{ok:false,error:"request rejected"})}
}};
