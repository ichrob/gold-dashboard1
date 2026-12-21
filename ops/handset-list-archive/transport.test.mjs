import assert from 'node:assert/strict';
import {test} from 'node:test';
import transport from './transport.mjs';

const enc=new TextEncoder();
const b64u=x=>Buffer.from(x).toString('base64url');
const hex=x=>Buffer.from(x).toString('hex');
const sha=async x=>hex(await crypto.subtle.digest('SHA-256',x));
const gen=()=>crypto.subtle.generateKey({name:'RSASSA-PKCS1-v1_5',modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:'SHA-256'},true,['sign','verify']);
const [device,restore,encryption]=await Promise.all([gen(),gen(),gen()]);
const der=async k=>await crypto.subtle.exportKey('spki',k.publicKey);
const [dd,rd,ed]=await Promise.all([der(device),der(restore),der(encryption)]);
const [did,eid]=await Promise.all([sha(dd),sha(ed)]);
const cipher=new Uint8Array(80).fill(61);
const digest=await sha(cipher);
const manifest=enc.encode(['bob-handset-list-archive-v1','a'.repeat(32),'b'.repeat(64),'123',
    'c'.repeat(64),'64',eid,b64u(new Uint8Array(12)),b64u(new Uint8Array(256)),digest,'80',did].join('\n'));
const mh=await sha(manifest);
const sign=async (key,x)=>b64u(await crypto.subtle.sign('RSASSA-PKCS1-v1_5',key.privateKey,x));
const manifestSig=await sign(device,manifest);
let nextNonce=0;
async function req(path,options={}){
  const stamp=String(options.stamp??Date.now()),nonce=options.nonce??(++nextNonce).toString(16).padStart(32,'0');
  const version=options.version??(path==='/v1/recover'?'version-123':null);
  const signature=await sign(options.signer??(path==='/v1/recover'?restore:device),
    enc.encode(['bob-handset-list-transport-v1','POST',path,stamp,nonce,mh,version||'-'].join('\n')));
  const headers={'X-Bob-Manifest':b64u(manifest),'X-Bob-Manifest-Signature':manifestSig,
    'X-Bob-Request-Time':stamp,'X-Bob-Request-Nonce':nonce,'X-Bob-Request-Signature':signature};
  if(version!==null)headers['X-Bob-Object-Version']=version;
  return new Request('https://example.invalid'+path,{method:'POST',headers,
    body:path==='/v1/archive'?(options.body??cipher):undefined});
}
function fixture(){
  const ids=new Set(), calls=[],objects=new Map();
  const env={HANDSET_ARCHIVE_ENABLED:'1',HANDSET_KEY_CUSTODY_VERIFIED:'1',HANDSET_R2_PRIVATE_STANDARD_VERIFIED:'1',
    HANDSET_D1_HEADROOM_UNTIL_MS:String(Date.now()+120_000),
    HANDSET_R2_LOCK_UNTIL_MS:String(Date.now()+120_000),
    HANDSET_DEVICE_PUBLIC_KEY:Buffer.from(dd).toString('base64'),
    HANDSET_RECEIPT_PUBLIC_KEY:Buffer.from(rd).toString('base64'),HANDSET_ENCRYPTION_KEY_ID:eid,
    BUDGET:{allowed:true,prepare(sql){
       assert.match(sql,/INSERT INTO bob_r2_budget_reservations_v1/);
       return {bind(id,now,bytes,a,b){return{all:async()=>{
         calls.push(['reserve',id,bytes,a,b]);if(!env.BUDGET.allowed||ids.has(id))return {success:false};
         ids.add(id);return {success:true,meta:{changes:2},results:[{reservation_id:id}]};
       }}}}
    }},
    ARCHIVE:{
      async put(key,body,opts){
        calls.push(['put',key]);assert.equal(opts.storageClass,'Standard');
        assert.equal(opts.onlyIf.etagDoesNotMatch,'*');
        assert.equal(hex(opts.sha256),await sha(body));
        if(objects.has(key))return null;
        const value={version:'version-123',size:body.length,storageClass:'Standard',
          checksums:{sha256:opts.sha256},customMetadata:opts.customMetadata,data:new Uint8Array(body)};
        objects.set(key,value);return value;
      },
      async head(key){calls.push(['head',key]);return objects.get(key)},
      async get(key){calls.push(['get',key]);const o=objects.get(key);return o?{...o,body:new Response(o.data).body}:null}
    }
  };
  return {env,calls,objects,ids};
}
const key='bob-handset-list/v1/'+digest;

test('locked environment and stale D1 admission cannot touch R2 or D1',async()=>{
  const f=fixture();f.env.HANDSET_ARCHIVE_ENABLED='0';
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,503);
  f.env.HANDSET_ARCHIVE_ENABLED='1';f.env.HANDSET_D1_HEADROOM_UNTIL_MS=String(Date.now()-1);
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,503);
  f.env.HANDSET_D1_HEADROOM_UNTIL_MS=String(Date.now()+120_000);
  f.env.HANDSET_R2_LOCK_UNTIL_MS=String(Date.now()-1);
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,503);
  assert.deepEqual(f.calls,[]);
});
test('bad device, stale replay timestamp or modified ciphertext denied before reservation',async()=>{
  const f=fixture();for(const o of [{signer:restore},{stamp:Date.now()-61_000},{body:new Uint8Array(80)}]){
    assert.equal((await transport.fetch(await req('/v1/archive',o),f.env)).status,403);
  }
  assert.deepEqual(f.calls,[]);
});
test('live admission denial is before R2 put',async()=>{
  const f=fixture();f.env.BUDGET.allowed=false;
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,503);
  assert.deepEqual(f.calls,[['reserve','handset-w-'+mh,80+8192,1,0]]);
});
test('immutable write receipt, distinct status/recovery reads, no deletion permission',async()=>{
  const f=fixture();
  const first=await transport.fetch(await req('/v1/archive'),f.env);
  assert.equal(first.status,200);assert.deepEqual(await first.json(),{
    manifestSha256:mh,objectKey:key,objectVersion:'version-123',externalRestoreVerified:false,deletionPermitted:false});
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,503);
  const s=await transport.fetch(await req('/v1/status'),f.env);assert.equal(s.status,200);
  assert.equal((await s.json()).objectVersion,'version-123');
  const rr=await transport.fetch(await req('/v1/recover'),f.env);assert.equal(rr.status,200);
  assert.equal(rr.headers.get('X-Bob-Object-Version'),'version-123');assert.deepEqual(new Uint8Array(await rr.arrayBuffer()),cipher);
  assert.equal(f.calls.filter(x=>x[0]==='put').length,1);
  assert.equal(f.calls.filter(x=>x[0]==='head').length,1);
  assert.equal(f.calls.filter(x=>x[0]==='get').length,1);
});
test('device cannot use recovery endpoint and changed version is not returned',async()=>{
  const f=fixture();
  await transport.fetch(await req('/v1/archive'),f.env);
  assert.equal((await transport.fetch(await req('/v1/recover',{signer:device}),f.env)).status,403);
  assert.equal((await transport.fetch(await req('/v1/recover',{version:'wrong-version'}),f.env)).status,409);
  const o=f.objects.get(key);o.version='replaced-version';
  assert.equal((await transport.fetch(await req('/v1/recover'),f.env)).status,409);
});
test('provider checksum or storage class mismatch cannot yield receipt',async()=>{
  const f=fixture();await transport.fetch(await req('/v1/archive'),f.env);
  const o=f.objects.get(key);o.checksums.sha256=new Uint8Array(32).buffer;
  assert.equal((await transport.fetch(await req('/v1/status'),f.env)).status,404);
  o.checksums.sha256=await crypto.subtle.digest('SHA-256',cipher);o.storageClass='InfrequentAccess';
  assert.equal((await transport.fetch(await req('/v1/recover'),f.env)).status,409);
});
test('status nonce replay cannot spend second read and there is no delete route',async()=>{
  const f=fixture();await transport.fetch(await req('/v1/archive'),f.env);
  const o={nonce:'f'.repeat(32)};
  assert.equal((await transport.fetch(await req('/v1/status',o),f.env)).status,200);
  assert.equal((await transport.fetch(await req('/v1/status',o),f.env)).status,503);
  assert.equal(f.calls.filter(x=>x[0]==='head').length,1);
  assert.equal((await transport.fetch(new Request('https://example.invalid/v1/archive',{method:'DELETE'}),f.env)).status,404);
});

async function catalogRequest(o={}){
  const stamp=String(o.stamp??Date.now()),nonce=o.nonce??(++nextNonce).toString(16).padStart(32,'0'),
    version=o.version??null,cipher=o.digest??digest;
  const signature=await sign(o.signer??restore,enc.encode(['bob-handset-list-transport-v1','POST','/v1/catalog',stamp,nonce,cipher,version||'-'].join('\n')));
  const headers={'X-Bob-Request-Time':stamp,'X-Bob-Request-Nonce':nonce,'X-Bob-Ciphertext-Sha256':cipher,'X-Bob-Request-Signature':signature};
  if(version!==null)headers['X-Bob-Object-Version']=version;
  return new Request('https://example.invalid/v1/catalog',{method:'POST',headers});
}
test('self-contained immutable archive can recover manifest and wrapped key without a handset',async()=>{
  const f=fixture();const a=await transport.fetch(await req('/v1/archive'),f.env);assert.equal(a.status,200);
  assert.equal(f.objects.get(key).customMetadata.manifest,b64u(manifest));
  assert.equal(f.objects.get(key).customMetadata.manifestSignature,manifestSig);
  const request=await catalogRequest({nonce:'e'.repeat(32)}),replay=request.clone();
  const c=await transport.fetch(request,f.env);assert.equal(c.status,200);
  const r=await c.json();assert.deepEqual(r,{manifest:b64u(manifest),manifestSignature:manifestSig,manifestSha256:mh,
    objectKey:key,objectVersion:'version-123',externalRestoreVerified:false,deletionPermitted:false});
  assert.equal((await transport.fetch(replay,f.env)).status,503);
  assert.equal(f.calls.filter(x=>x[0]==='head').length,1);
  assert.equal((await transport.fetch(await req('/v1/recover'),f.env)).status,200);
  assert.equal(f.calls.filter(x=>x[0]==='put').length,1);
});
test('catalog requires distinct recovery authorization, exact version, and authentic retained metadata',async()=>{
  const f=fixture();await transport.fetch(await req('/v1/archive'),f.env);
  assert.equal((await transport.fetch(await catalogRequest({signer:device}),f.env)).status,403);
  assert.equal(f.calls.filter(x=>x[0]==='head').length,0);
  assert.equal((await transport.fetch(await catalogRequest({version:'not-the-version'}),f.env)).status,409);
  const o=f.objects.get(key);o.customMetadata.manifestSignature=b64u(new Uint8Array(256));
  assert.equal((await transport.fetch(await catalogRequest(),f.env)).status,409);
  assert.equal((await transport.fetch(await req('/v1/status'),f.env)).status,404);
  assert.equal((await transport.fetch(await req('/v1/recover'),f.env)).status,409);
});
test('missing recovery manifest never yields a write acknowledgement or status',async()=>{
  const f=fixture(),put=f.env.ARCHIVE.put;
  f.env.ARCHIVE.put=async(...args)=>{const o=await put(...args);delete o.customMetadata.manifest;return o;};
  assert.equal((await transport.fetch(await req('/v1/archive'),f.env)).status,409);
  assert.equal((await transport.fetch(await req('/v1/status'),f.env)).status,404);
  assert.equal((await transport.fetch(await catalogRequest(),f.env)).status,409);
});
