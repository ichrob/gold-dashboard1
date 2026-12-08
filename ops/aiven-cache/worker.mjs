import { connect } from 'cloudflare:sockets';
import { WorkerEntrypoint, WorkflowEntrypoint } from 'cloudflare:workers';
import { Buffer } from 'node:buffer';
import RedisParser from 'redis-parser';

const hostname='bob-valkey-cache-robsimon-eb22.d.aivencloud.com';
const namespace='bob:research-summary:v1:';
const maxBytes=16384;
const ttlSeconds=60;
const encoder=new TextEncoder();

function encode(args) {
  return encoder.encode('*'+args.length+'\r\n'+args.map(arg=>'$'+encoder.encode(arg).length+'\r\n'+arg+'\r\n').join(''));
}

async function commands(args) {
  const socket=connect({hostname,port:12524},{secureTransport:'on'});
  let timer;
  try {
    const work=async()=>{
      await socket.opened;
      const reader=socket.readable.getReader();
      const writer=socket.writable.getWriter();
      const replies=[];
      const parser=new RedisParser({
        returnReply:value=>replies.push(value),
        returnError:error=>replies.push({code:String(error.message).split(' ')[0]}),
        returnFatalError:()=>{throw new Error('Invalid server reply');}
      });
      for(const command of args) {
        await writer.write(encode(command));
        let size=0;
        while(replies.length===0) {
          const {value,done}=await reader.read();
          if(done || (size+=value.byteLength)>maxBytes+512) throw new Error('Incomplete or oversized reply');
          parser.execute(Buffer.from(value));
        }
        const reply=replies.shift();
        if(command[0]==='AUTH' && reply!=='OK') throw new Error('Cache authentication failed');
        command.result=reply;
      }
      return args.map(x=>x.result);
    };
    return await Promise.race([work(),new Promise((_,reject)=>{timer=setTimeout(()=>reject(new Error('Cache timeout')),4500);})]);
  } finally {
    clearTimeout(timer);
    socket.close().catch(()=>{});
  }
}

function validSummary(value) {
  return value && typeof value==='object' && Object.keys(value).sort().join(',')==='complete,incomplete,total'
    && Object.values(value).every(x=>Number.isSafeInteger(x)&&x>=0)
    && value.total===value.complete+value.incomplete;
}
async function cacheKey(digest,version) {
  if(!/^[0-9a-f]{64}$/.test(digest)||!/^[a-zA-Z0-9_.-]{1,64}$/.test(version))throw new Error('Invalid revision');
  const hash=await crypto.subtle.digest('SHA-256',encoder.encode(digest+':'+version));
  return namespace+Buffer.from(hash).toString('hex');
}
function authorized(env,items) {
  if(!env.VALKEY_PASSWORD)throw new Error('Cache secret missing');
  return commands([['AUTH','bob_research_cache',env.VALKEY_PASSWORD],...items]);
}
async function get(env,key) {
  const [,raw]=await authorized(env,[['GETRANGE',key,'0',String(maxBytes)]]);
  if(typeof raw!=='string'||!raw||encoder.encode(raw).length>maxBytes)return null;
  const parsed=JSON.parse(raw);
  return parsed.key===key&&validSummary(parsed.summary)?parsed.summary:null;
}
async function put(env,key,summary) {
  if(!validSummary(summary))return false;
  const [,reply]=await authorized(env,[['SET',key,JSON.stringify({key,summary}),'EX',String(ttlSeconds)]]);
  return reply==='OK';
}
export class ResearchSummaryCache extends WorkerEntrypoint {
  async lookup(digest,version) {
    try{return await get(this.env,await cacheKey(digest,version));}catch{return null;}
  }
  async store(digest,version,summary) {
    try{return await put(this.env,await cacheKey(digest,version),summary);}catch{return false;}
  }
}
export class CacheVerification extends WorkflowEntrypoint {
  async run(event,step) {
    return step.do('Verify fixed Aiven cache destination',{retries:{limit:0,delay:'1 second'},timeout:'30 seconds'},async()=>{
      const [answer]=await commands([['PING']]);
      if(answer?.code!=='NOAUTH')throw new Error('Expected authenticated cache over TLS');
      if(!this.env.VALKEY_PASSWORD)return {tlsVerified:true,authenticationRequired:true,credentialBound:false};
      const key=await cacheKey(Buffer.from(crypto.getRandomValues(new Uint8Array(32))).toString('hex'),'synthetic-canary-v1');
      const sample={total:3,complete:2,incomplete:1};
      if(!await put(this.env,key,sample))throw new Error('Cache write failed');
      const actual=await get(this.env,key);
      if(!actual||actual.total!==3||actual.complete!==2)throw new Error('Cache readback failed');
      const [,ttl,denied]=await authorized(this.env,[['TTL',key],['TTL','bob:acl-test:outside-namespace']]);
      if(!(Number.isInteger(ttl)&&ttl>0&&ttl<=ttlSeconds&&denied?.code==='NOPERM'))throw new Error('Cache scope or expiry unverified');
      return {tlsVerified:true,readback:true,ttlSeconds:ttl,outsideNamespaceDenied:true};
    });
  }
}
export default {fetch(){return new Response(null,{status:404});}};
