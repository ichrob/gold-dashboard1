// Staged HTTPS ciphertext transport. No routes/bindings/deployment are created here.
// Defaults CLOSED. Recovery keys and plaintext never enter this writer.
import {reserveR2Budget} from '../r2-budget/reserve.mjs';

const VERSION='bob-handset-list-archive-v1';
const REQUEST='bob-handset-list-transport-v1';
const PREFIX='bob-handset-list/v1/';
const MAX_RAW=64*1024*1024, MAX_GZIP=16*1024*1024-16;
const MAX_CIPHER=MAX_GZIP+16, METADATA_RESERVE=8192;
const fields=['version','batchId','sourceSha256','sourceBytes','gzipSha256','gzipBytes',
  'encryptionKeyId','iv','wrappedKey','ciphertextSha256','ciphertextBytes','deviceKeyId'];
const hashRE=/^[0-9a-f]{64}$/, batchRE=/^[0-9a-f]{32}$/, versionRE=/^[A-Za-z0-9_-]{1,128}$/;
const enc=new TextEncoder();
const headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'};
function fail(status,code){return Response.json({status:code},{status,headers})}
function require(ok){if(!ok)throw Error('invalid-request')}
function hex(bytes){return Array.from(new Uint8Array(bytes),x=>x.toString(16).padStart(2,'0')).join('')}
async function digest(bytes){return hex(await crypto.subtle.digest('SHA-256',bytes))}
function binary(s,max) {
  require(typeof s==='string'&&s.length<=max*2&&/^[A-Za-z0-9_-]+$/.test(s));
  const b=Uint8Array.from(atob(s.replaceAll('-','+').replaceAll('_','/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0));
  require(b.length<=max&&btoa(String.fromCharCode(...b)).replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'')===s);
  return b;
}
function publicDer(s){
  require(typeof s==='string'&&s.length<=4096&&/^[A-Za-z0-9+/]+={0,2}$/.test(s));
  return Uint8Array.from(atob(s),c=>c.charCodeAt(0));
}
async function signingKey(s){
  const der=publicDer(s);
  const key=await crypto.subtle.importKey('spki',der,{name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'},false,['verify']);
  require(key.algorithm.modulusLength>=2048);
  return {key,id:await digest(der)};
}
function decimal(s,lo,hi){
  require(typeof s==='string'&&/^(0|[1-9][0-9]*)$/.test(s));
  const n=Number(s);require(Number.isSafeInteger(n)&&n>=lo&&n<=hi);return n;
}
export function parseManifest(raw){
  require(raw instanceof Uint8Array&&raw.length>0&&raw.length<=4096&&raw.every(x=>x===10||x>=32&&x<=126));
  const parts=new TextDecoder('utf-8',{fatal:true}).decode(raw).split('\n');
  require(parts.length===fields.length);
  const m=Object.fromEntries(fields.map((k,i)=>[k,parts[i]]));
  require(m.version===VERSION&&batchRE.test(m.batchId));
  for(const k of ['sourceSha256','gzipSha256','encryptionKeyId','ciphertextSha256','deviceKeyId'])
    require(hashRE.test(m[k]));
  m.sourceBytes=decimal(m.sourceBytes,1,MAX_RAW);
  m.gzipBytes=decimal(m.gzipBytes,1,MAX_GZIP);
  m.ciphertextBytes=decimal(m.ciphertextBytes,17,MAX_CIPHER);
  require(m.ciphertextBytes===m.gzipBytes+16&&binary(m.iv,12).length===12&&binary(m.wrappedKey,1024).length>=256);
  return m;
}
async function authenticate(request,env,path,now){
  const manifest=request.headers.get('X-Bob-Manifest'),signature=request.headers.get('X-Bob-Manifest-Signature');
  const raw=binary(manifest,4096),m=parseManifest(raw);
  const device=await signingKey(env.HANDSET_DEVICE_PUBLIC_KEY);
  const recovery=await signingKey(env.HANDSET_RECEIPT_PUBLIC_KEY);
  require(m.deviceKeyId===device.id&&m.encryptionKeyId===env.HANDSET_ENCRYPTION_KEY_ID&&
          device.id!==recovery.id&&device.id!==m.encryptionKeyId&&recovery.id!==m.encryptionKeyId);
  require(await crypto.subtle.verify('RSASSA-PKCS1-v1_5',device.key,binary(signature,1024),raw));
  const mh=await digest(raw);
  const timestamp=request.headers.get('X-Bob-Request-Time'),stamp=decimal(timestamp,1,10**14);
  require(Math.abs(now-stamp)<=60_000);
  const nonce=request.headers.get('X-Bob-Request-Nonce');require(typeof nonce==='string'&&batchRE.test(nonce));
  const objectVersion=request.headers.get('X-Bob-Object-Version');
  require(path==='/v1/recover' ? typeof objectVersion==='string'&&versionRE.test(objectVersion) : objectVersion===null);
  const canonical=[REQUEST,'POST',path,timestamp,nonce,mh,objectVersion||'-'].join('\n');
  const caller=path==='/v1/recover'?recovery:device;
  require(await crypto.subtle.verify('RSASSA-PKCS1-v1_5',caller.key,binary(request.headers.get('X-Bob-Request-Signature'),1024),enc.encode(canonical)));
  return {m,mh,nonce,objectVersion,manifest,signature,key:PREFIX+m.ciphertextSha256};
}
async function readExact(request,length){
  const declared=request.headers.get('Content-Length');
  if(declared!==null)require(decimal(declared,1,MAX_CIPHER)===length);
  require(request.body!==null);
  const reader=request.body.getReader();
  const out=new Uint8Array(length);let at=0,done=false;
  try {
    for(;;){
      const piece=await reader.read();
      if(piece.done){done=true;break}
      require(piece.value instanceof Uint8Array&&at+piece.value.length<=length);
      out.set(piece.value,at);at+=piece.value.length;
    }
    require(at===length);return out;
  } finally {if(!done)try{await reader.cancel()}catch{};reader.releaseLock()}
}
function validObject(o,m,mh,manifest,signature){
  return o&&o.storageClass==='Standard'&&typeof o.version==='string'&&versionRE.test(o.version)&&o.size===m.ciphertextBytes&&
      o.customMetadata?.manifestSha256===mh&&o.customMetadata?.ciphertextSha256===m.ciphertextSha256&&
      o.customMetadata?.manifest===manifest&&o.customMetadata?.manifestSignature===signature&&
      o.checksums?.sha256 instanceof ArrayBuffer&&hex(o.checksums.sha256)===m.ciphertextSha256;
}
// Independent recovery-key-authenticated catalog read. No live handset or
// manifest is required; the immutable object carries the original signed
// wrapping metadata. Only previously enrolled device keys are trusted.
async function catalogIdentity(request,env,now){
  const version=request.headers.get('X-Bob-Object-Version'),cipher=request.headers.get('X-Bob-Ciphertext-Sha256'),
    stamp=request.headers.get('X-Bob-Request-Time'),nonce=request.headers.get('X-Bob-Request-Nonce');
  require(typeof cipher==='string'&&hashRE.test(cipher)&&typeof nonce==='string'&&batchRE.test(nonce)&&
    (version===null||versionRE.test(version))&&Math.abs(now-decimal(stamp,1,10**14))<=60000);
  require(request.body===null||request.headers.get('Content-Length')==='0');
  const recovery=await signingKey(env.HANDSET_RECEIPT_PUBLIC_KEY),device=await signingKey(env.HANDSET_DEVICE_PUBLIC_KEY);
  require(recovery.id!==device.id&&recovery.id!==env.HANDSET_ENCRYPTION_KEY_ID&&device.id!==env.HANDSET_ENCRYPTION_KEY_ID);
  const msg=enc.encode([REQUEST,'POST','/v1/catalog',stamp,nonce,cipher,version||'-'].join('\n'));
  require(await crypto.subtle.verify('RSASSA-PKCS1-v1_5',recovery.key,binary(request.headers.get('X-Bob-Request-Signature'),1024),msg));
  return {version,cipher,nonce,key:PREFIX+cipher,device};
}
async function catalog(request,env){
  let a;
  try{a=await catalogIdentity(request,env,Date.now());}catch{return fail(403,'request-not-authorized')}
  if(!await reserveR2Budget(env.BUDGET,'handset-c-'+a.nonce,{bytes:0,classA:0,classB:1}))return fail(503,'budget-denied');
  try{
    const o=await env.ARCHIVE.head(a.key),md=o?.customMetadata;
    const raw=binary(md?.manifest,4096),m=parseManifest(raw),mh=await digest(raw);
    require(m.ciphertextSha256===a.cipher&&m.deviceKeyId===a.device.id&&
      m.encryptionKeyId===env.HANDSET_ENCRYPTION_KEY_ID&&(!a.version||o.version===a.version)&&
      validObject(o,m,mh,md.manifest,md.manifestSignature));
    require(await crypto.subtle.verify('RSASSA-PKCS1-v1_5',a.device.key,binary(md.manifestSignature,1024),raw));
    return Response.json({manifest:md.manifest,manifestSignature:md.manifestSignature,
      manifestSha256:mh,objectKey:a.key,objectVersion:o.version,externalRestoreVerified:false,deletionPermitted:false},{headers});
  }catch{return fail(409,'catalog-unconfirmed')}
}
function uploadReceipt(a,version){
  return Response.json({manifestSha256:a.mh,objectKey:a.key,objectVersion:version,
     externalRestoreVerified:false,deletionPermitted:false},{headers});
}
export default {
  async fetch(request,env){
    const path=new URL(request.url).pathname;
    if(request.method!=='POST'||!['/v1/archive','/v1/status','/v1/recover','/v1/catalog'].includes(path)||new URL(request.url).search)
      return fail(404,'not-found');
    // These are protected operator gates, not request inputs. Do not enable
    // until private Standard R2, separate key custody and independent coverage
    // have been verified; D1 independently rejects any uncovered/stale budget.
    const d1Until=Number(env.HANDSET_D1_HEADROOM_UNTIL_MS),lockUntil=Number(env.HANDSET_R2_LOCK_UNTIL_MS);
    const now=Date.now();
    if(!Number.isSafeInteger(d1Until)||d1Until<now||d1Until-now>300_000||
       !Number.isSafeInteger(lockUntil)||lockUntil<now||lockUntil-now>300_000||
       env.HANDSET_ARCHIVE_ENABLED!=='1'||env.HANDSET_KEY_CUSTODY_VERIFIED!=='1'||
       env.HANDSET_R2_PRIVATE_STANDARD_VERIFIED!=='1'||!env.ARCHIVE||!env.BUDGET)
      return fail(503,'archive-locked');
    if(path==='/v1/catalog')return catalog(request,env);
    let a,body;
    try {
      a=await authenticate(request,env,path,Date.now());
      if(path==='/v1/archive'){
        body=await readExact(request,a.m.ciphertextBytes);
        require(await digest(body)===a.m.ciphertextSha256);
      }else require(request.body===null||request.headers.get('Content-Length')==='0');
    } catch {return fail(403,'request-not-authorized')}
    // A manifest can be written once only; lost/ambiguous write responses
    // must be reconciled through a separately signed, separately reserved HEAD.
    const id=path==='/v1/archive'?'handset-w-'+a.mh:
             (path==='/v1/status'?'handset-s-':'handset-r-')+a.nonce;
    const budget=path==='/v1/archive'?{bytes:a.m.ciphertextBytes+METADATA_RESERVE,classA:1,classB:0}:
                                      {bytes:0,classA:0,classB:1};
    if(!await reserveR2Budget(env.BUDGET,id,budget))return fail(503,'budget-denied');
    try {
      if(path==='/v1/archive'){
        // R2 conditional create, no overwrite or delete route. The provider
        // validates the ciphertext digest. Never treat a conflict as success.
        const stored=await env.ARCHIVE.put(a.key,body,{onlyIf:{etagDoesNotMatch:'*'},
          sha256:Uint8Array.from(a.m.ciphertextSha256.match(/../g),s=>parseInt(s,16)).buffer,storageClass:'Standard',customMetadata:{manifestSha256:a.mh,ciphertextSha256:a.m.ciphertextSha256,manifest:a.manifest,manifestSignature:a.signature}});
        if(!validObject(stored,a.m,a.mh,a.manifest,a.signature))return fail(409,'write-unconfirmed-reconcile');
        return uploadReceipt(a,stored.version);
      }
      if(path==='/v1/status'){
        const stored=await env.ARCHIVE.head(a.key);
        if(!validObject(stored,a.m,a.mh,a.manifest,a.signature))return fail(404,'archive-version-unconfirmed');
        return uploadReceipt(a,stored.version);
      }
      // Separate recovery caller and reservation. Never return a different
      // version or a decrypted byte; independent recovery checks entire
      // ciphertext and original gzip/JSON during actual restore.
      const stored=await env.ARCHIVE.get(a.key);
      if(!validObject(stored,a.m,a.mh,a.manifest,a.signature)||stored.version!==a.objectVersion||!stored.body)
        return fail(409,'archive-version-unconfirmed');
      return new Response(stored.body,{headers:{...headers,'Content-Type':'application/octet-stream',
        'Content-Length':String(a.m.ciphertextBytes),'X-Bob-Object-Version':stored.version,
        'X-Bob-Ciphertext-Sha256':a.m.ciphertextSha256}});
    } catch {return fail(503,'archive-operation-unconfirmed')}
  }
};
