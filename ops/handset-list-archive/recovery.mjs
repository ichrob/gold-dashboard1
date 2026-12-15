// Separate locked recovery Worker. No R2 binding or deletion; it retrieves a
// fresh version via the independently reserved private transport service.
import {parseManifest} from './transport.mjs';
const enc=new TextEncoder(), dec=new TextDecoder('utf-8',{fatal:true});
const MAX_RAW=8*1024*1024, MAX_GZIP=4*1024*1024; // bounded free Worker memory
const REQUEST='bob-handset-list-transport-v1', PROOF='bob-handset-list-restore-v1';
const PREFIX='bob-handset-list/v1/';
const VERSION=/^[A-Za-z0-9_-]{1,128}$/, NONCE=/^[a-f0-9]{32}$/;
const secure={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'};
const check=ok=>{if(!ok)throw new Error('recovery-unconfirmed')};
const fail=(status,code)=>Response.json({status:code,externalRestoreVerified:false,deletionPermitted:false},{status,headers:secure});
const hex=buf=>Array.from(new Uint8Array(buf),x=>x.toString(16).padStart(2,'0')).join('');
const sha=async b=>hex(await crypto.subtle.digest('SHA-256',b));
function b64u(b){return btoa(String.fromCharCode(...new Uint8Array(b))).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'')}
function unb64u(s,max){check(typeof s==='string'&&s.length<=max*2&&/^[A-Za-z0-9_-]+$/.test(s));const b=Uint8Array.from(atob(s.replaceAll('-','+').replaceAll('_','/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0));check(b.length<=max&&b64u(b)===s);return b;}
function der(s,max=8192){check(typeof s==='string'&&s.length<=max*2&&/^[A-Za-z0-9+/]+={0,2}$/.test(s));const b=Uint8Array.from(atob(s),c=>c.charCodeAt(0));check(b.length<=max);return b;}
const signing={name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'}, wrapping={name:'RSA-OAEP',hash:'SHA-256'};
async function publicKey(s,algorithm,allow){const bytes=der(s,4096),key=await crypto.subtle.importKey('spki',bytes,algorithm,false,[allow]);check(key.algorithm.modulusLength>=2048);return {key,id:await sha(bytes)};}
async function privateKey(s,algorithm,allow){const bytes=der(s);try{const key=await crypto.subtle.importKey('pkcs8',bytes,algorithm,false,[allow]);check(key.algorithm.modulusLength>=2048);return key;}finally{bytes.fill(0);}}
const canon=(fields)=>enc.encode(fields.join('\n'));
const sign=async (key,text)=>b64u(await crypto.subtle.sign(signing,key,text));
async function readBound(body,length){
  check(body&&Number.isSafeInteger(length)&&length>0&&length<=MAX_RAW);
  const reader=body.getReader(),data=new Uint8Array(length);let at=0,done=false;
  try{
    for(;;){const result=await reader.read();if(result.done){done=true;break;}
      check(result.value instanceof Uint8Array&&at+result.value.length<=length);
      data.set(result.value,at);at+=result.value.length;}
    check(at===length);return data;
  }finally{if(!done)try{await reader.cancel()}catch{};reader.releaseLock();}
}
// Strict JSON grammar, duplicate keys at every nesting level. Large image
// string VALUES are only traversed, never individually copied or materialized.
export function checkSourceJson(raw,batch){
  const s=dec.decode(raw);let at=0,rootBatch=null,tokens=0;
  const ws=()=>{while(at<s.length&&' \t\r\n'.includes(s[at]))at++};
  const special=/["\\\u0000-\u001f]/g;
  const str=decode=>{check(s[at++]==='"');const begin=at-1;
    for(;;){
      special.lastIndex=at;const next=special.exec(s);check(next!==null);
      const c=next[0];at=next.index+1;
      if(c==='"'){if(!decode)return null;check(at-begin<=4096);return JSON.parse(s.slice(begin,at));}
      check(c==='\\');const v=s[at++];check(v!==undefined&&'"\\/bfnrtu'.includes(v));
      if(v==='u'){check(/^[0-9a-fA-F]{4}$/.test(s.slice(at,at+4)));at+=4;}
    }};
  const number=/-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?/y;
  function value(depth){
    check(depth<=64&&++tokens<=250000);ws();const c=s[at];
    if(c==='{'){at++;ws();const keys=new Set();if(s[at]==='}'){at++;return;}
      for(;;){ws();const k=str(true);check(keys.size<4096&&!keys.has(k));keys.add(k);ws();check(s[at++]===':');ws();
        if(depth===0&&k==='batchId'){rootBatch=str(true);}else value(depth+1);
        ws();const end=s[at++];if(end==='}')return;check(end===',');}
    }
    if(c==='['){at++;ws();if(s[at]===']'){at++;return;}
      for(;;){value(depth+1);ws();const end=s[at++];if(end===']')return;check(end===',');}}
    if(c==='"'){str(false);return;}
    for(const lit of ['true','false','null'])if(s.startsWith(lit,at)){at+=lit.length;return;}
    number.lastIndex=at;check(number.test(s));at=number.lastIndex;
  }
  ws();check(s[at]==='{');value(0);ws();check(at===s.length&&rootBatch===batch);
}
const headerFields=['version','batchId','sourceSha256','sourceBytes','gzipSha256','gzipBytes','encryptionKeyId','iv','wrappedKey'];
const receiptFields=['version','manifestSha256','objectKey','objectVersion','sourceSha256','sourceBytes','gzipSha256','gzipBytes','ciphertextSha256','ciphertextBytes','encryptionKeyId','restoreAtMs','receiptKeyId'];
async function requestIdentity(request,env){
  check(request.body===null||request.headers.get('Content-Length')==='0');
  const raw=unb64u(request.headers.get('X-Bob-Manifest'),4096),m=parseManifest(raw);
  check(m.sourceBytes<=MAX_RAW&&m.gzipBytes<=MAX_GZIP);
  const device=await publicKey(env.HANDSET_DEVICE_PUBLIC_KEY,signing,'verify');
  const recovery=await publicKey(env.HANDSET_ENCRYPTION_PUBLIC_KEY,wrapping,'encrypt');
  const receipt=await publicKey(env.HANDSET_RECEIPT_PUBLIC_KEY,signing,'verify');
  check(m.deviceKeyId===device.id&&m.encryptionKeyId===recovery.id&&
      device.id!==receipt.id&&device.id!==recovery.id&&recovery.id!==receipt.id);
  const ms=request.headers.get('X-Bob-Request-Time'),nonce=request.headers.get('X-Bob-Request-Nonce'),
    version=request.headers.get('X-Bob-Object-Version'),sig=request.headers.get('X-Bob-Manifest-Signature');
  check(typeof ms==='string'&&/^[1-9][0-9]{0,13}$/.test(ms)&&Math.abs(Date.now()-Number(ms))<=60000);
  check(typeof nonce==='string'&&NONCE.test(nonce)&&typeof version==='string'&&VERSION.test(version));
  check(await crypto.subtle.verify(signing,device.key,unb64u(sig,1024),raw));
  const mh=await sha(raw);
  check(await crypto.subtle.verify(signing,device.key,unb64u(request.headers.get('X-Bob-Request-Signature'),1024),
    canon([REQUEST,'POST','/v1/restore-proof',ms,nonce,mh,version])));
  return {raw,m,mh,nonce,version,sig,recovery,receipt};
}
async function restoreRemote(a,env){
  const {m,mh,version}=a;
  const decrypt=await privateKey(env.HANDSET_RECOVERY_PRIVATE_KEY,wrapping,'decrypt');
  const signer=await privateKey(env.HANDSET_RECEIPT_PRIVATE_KEY,signing,'sign');
  // Prove each private key matches its enrolled public key BEFORE any read.
  const challenge=crypto.getRandomValues(new Uint8Array(32));
  const sealed=await crypto.subtle.encrypt(wrapping,a.recovery.key,challenge);
  check(hex(await crypto.subtle.decrypt(wrapping,decrypt,sealed))===hex(challenge));
  check(await crypto.subtle.verify(signing,a.receipt.key,await crypto.subtle.sign(signing,signer,challenge),challenge));
  // Deterministic subrequest nonce prevents replay from consuming a second GET
  // in the transport's durable ledger. Fresh device request => fresh read.
  const nonce=(await sha(canon(['bob-restore-read-v1',a.nonce,mh,version]))).slice(0,32);
  const ms=String(Date.now()),path='/v1/recover';
  const headers={
    'X-Bob-Manifest':b64u(a.raw),'X-Bob-Manifest-Signature':a.sig,
    'X-Bob-Request-Time':ms,'X-Bob-Request-Nonce':nonce,'X-Bob-Object-Version':version,
    'X-Bob-Request-Signature':await sign(signer,canon([REQUEST,'POST',path,ms,nonce,mh,version])),
  };
  const res=await env.HANDSET_ARCHIVE_TRANSPORT.fetch(new Request('https://archive.internal'+path,
    {method:'POST',headers,redirect:'error'}));
  // No upload body is accepted, cached, or reused. Only a new authorized read.
  if(res.status!==200||res.redirected||res.headers.get('X-Bob-Object-Version')!==version||
      res.headers.get('X-Bob-Ciphertext-Sha256')!==m.ciphertextSha256||
      res.headers.get('Content-Type')!=='application/octet-stream'||
      res.headers.get('Content-Length')!==String(m.ciphertextBytes)){
    if(res.body)await res.body.cancel();throw Error('invalid-version-response');
  }
  const ciphertext=await readBound(res.body,m.ciphertextBytes);
  check(await sha(ciphertext)===m.ciphertextSha256);
  const material=new Uint8Array(await crypto.subtle.decrypt(wrapping,decrypt,unb64u(m.wrappedKey,1024)));
  let aes;
  try{check(material.length===32);aes=await crypto.subtle.importKey('raw',material,'AES-GCM',false,['decrypt']);}
  finally{material.fill(0);}
  let zipped,raw;
  try{
    zipped=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:unb64u(m.iv,12),
      additionalData:canon(headerFields.map(k=>m[k])),tagLength:128},aes,ciphertext));
    check(zipped.length===m.gzipBytes&&await sha(zipped)===m.gzipSha256);
    raw=await readBound(new Blob([zipped]).stream().pipeThrough(new DecompressionStream('gzip')),m.sourceBytes);
    check(await sha(raw)===m.sourceSha256);checkSourceJson(raw,m.batchId);
    const receipt={version:PROOF,manifestSha256:mh,objectKey:PREFIX+m.ciphertextSha256,objectVersion:version,
      sourceSha256:m.sourceSha256,sourceBytes:m.sourceBytes,gzipSha256:m.gzipSha256,gzipBytes:m.gzipBytes,
      ciphertextSha256:m.ciphertextSha256,ciphertextBytes:m.ciphertextBytes,encryptionKeyId:m.encryptionKeyId,
      restoreAtMs:Date.now(),receiptKeyId:a.receipt.id};
    return {receipt,signature:await sign(signer,canon(receiptFields.map(k=>receipt[k]))),
      externalRestoreVerified:true,deletionPermitted:false};
  }finally{if(raw)raw.fill(0);if(zipped)zipped.fill(0);}
}
export default {async fetch(request,env){
  const url=new URL(request.url);
  if(request.method!=='POST'||url.pathname!=='/v1/restore-proof'||url.search)return fail(404,'not-found');
  if(env.HANDSET_RECOVERY_ENABLED!=='1'||env.HANDSET_RECOVERY_ESCROW_VERIFIED!=='1'||
      !env.HANDSET_ARCHIVE_TRANSPORT||!env.HANDSET_RECOVERY_PRIVATE_KEY||!env.HANDSET_RECEIPT_PRIVATE_KEY)
    return fail(503,'recovery-locked');
  let a;
  try{a=await requestIdentity(request,env);}catch{return fail(403,'request-not-authorized');}
  try{return Response.json(await restoreRemote(a,env),{headers:secure});}
  catch{return fail(503,'recovery-unconfirmed');}
}};
