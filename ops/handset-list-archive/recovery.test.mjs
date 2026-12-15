import assert from 'node:assert/strict';
import {test} from 'node:test';
import {gzipSync} from 'node:zlib';
import {spawnSync} from 'node:child_process';
import recovery,{checkSourceJson} from './recovery.mjs';
import transport from './transport.mjs';

const enc=new TextEncoder(),b64=b=>Buffer.from(b).toString('base64'),
  b64u=b=>Buffer.from(b).toString('base64url'),sha=async b=>Buffer.from(await crypto.subtle.digest('SHA-256',b)).toString('hex');
const rsa={name:'RSASSA-PKCS1-v1_5',hash:'SHA-256'},oaep={name:'RSA-OAEP',hash:'SHA-256'};
const generate=(algo,uses)=>crypto.subtle.generateKey({...algo,modulusLength:2048,publicExponent:Uint8Array.of(1,0,1)},true,uses);
const [device,receipt,wrap]=await Promise.all([generate(rsa,['sign','verify']),generate(rsa,['sign','verify']),generate(oaep,['encrypt','decrypt'])]);
const der=async k=>crypto.subtle.exportKey('spki',k.publicKey),priv=async k=>b64(await crypto.subtle.exportKey('pkcs8',k.privateKey));
const [dd,rd,wd]=await Promise.all([der(device),der(receipt),der(wrap)]);
const [did,rid,wid]=await Promise.all([sha(dd),sha(rd),sha(wd)]);
const sign=async (key,v)=>b64u(await crypto.subtle.sign(rsa,key.privateKey,v));
const canonical=parts=>enc.encode(parts.join('\n'));
const batch='a'.repeat(32),version='provider-version-1';
let seq=0;
async function sealed(raw=enc.encode(JSON.stringify({batchId:batch,images:['iVBORw0KGgo='],meta:{x:1}})),options={}){
  const zipped=options.zip??gzipSync(raw),key=crypto.getRandomValues(new Uint8Array(32)),iv=crypto.getRandomValues(new Uint8Array(12));
  const wrapped=await crypto.subtle.encrypt(oaep,wrap.publicKey,key);
  const header=['bob-handset-list-archive-v1',batch,await sha(raw),raw.length,await sha(zipped),zipped.length,wid,b64u(iv),b64u(wrapped)];
  const cipher=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:canonical(header),tagLength:128},
    await crypto.subtle.importKey('raw',key,'AES-GCM',false,['encrypt']),zipped));
  const hash=await sha(cipher),m=canonical([...header,hash,cipher.length,did]),mh=await sha(m),sig=await sign(device,m);
  return {m,mh,sig,cipher,hash,zipped};
}
async function req(f,path,o={}){
  const stamp=String(o.stamp??Date.now()),nonce=o.nonce??(++seq).toString(16).padStart(32,'0'),v=o.version??(path==='/v1/archive'?null:version);
  const sig=await sign(o.signer??device,canonical(['bob-handset-list-transport-v1','POST',path,stamp,nonce,f.mh,v??'-']));
  const headers={'X-Bob-Manifest':b64u(f.m),'X-Bob-Manifest-Signature':f.sig,'X-Bob-Request-Time':stamp,
    'X-Bob-Request-Nonce':nonce,'X-Bob-Request-Signature':sig};
  if(v!==null)headers['X-Bob-Object-Version']=v;
  return new Request('https://example.invalid'+path,{method:'POST',headers,body:path==='/v1/archive'?f.cipher:undefined});
}
async function setup(f){
  const calls=[],ids=new Set(),objects=new Map();
  const e={HANDSET_ARCHIVE_ENABLED:'1',HANDSET_KEY_CUSTODY_VERIFIED:'1',HANDSET_R2_PRIVATE_STANDARD_VERIFIED:'1',
    HANDSET_D1_HEADROOM_UNTIL_MS:String(Date.now()+120000),HANDSET_R2_LOCK_UNTIL_MS:String(Date.now()+120000),HANDSET_DEVICE_PUBLIC_KEY:b64(dd),
    HANDSET_RECEIPT_PUBLIC_KEY:b64(rd),HANDSET_ENCRYPTION_KEY_ID:wid,
    BUDGET:{prepare(){return {bind(id,n,bytes,a,b){return{all:async()=>{
      calls.push(['reserve',id,bytes,a,b]);if(ids.has(id))return {success:false};ids.add(id);
      return {success:true,meta:{changes:2},results:[{reservation_id:id}]};}}}}}},
    ARCHIVE:{
      async put(key,body,opt){calls.push(['put',key]);const o={data:new Uint8Array(body),size:body.length,version,storageClass:'Standard',checksums:{sha256:opt.sha256},customMetadata:opt.customMetadata};objects.set(key,o);return o;},
      async get(key){calls.push(['get',key]);const o=objects.get(key);return o?{...o,body:new Response(o.data).body}:null;},
    }};
  const u=await transport.fetch(await req(f,'/v1/archive'),e);assert.equal(u.status,200);
  assert.equal((await u.json()).externalRestoreVerified,false);
  const r={HANDSET_RECOVERY_ENABLED:'1',HANDSET_RECOVERY_ESCROW_VERIFIED:'1',HANDSET_DEVICE_PUBLIC_KEY:b64(dd),
    HANDSET_ENCRYPTION_PUBLIC_KEY:b64(wd),HANDSET_RECEIPT_PUBLIC_KEY:b64(rd),
    HANDSET_RECOVERY_PRIVATE_KEY:await priv(wrap),HANDSET_RECEIPT_PRIVATE_KEY:await priv(receipt),
    HANDSET_ARCHIVE_TRANSPORT:{fetch:request=>transport.fetch(request,e)}};
  return {r,calls,objects};
}
test('fresh separate provider GET, decrypt exact bytes and sign matching receipt',async()=>{
  const f=await sealed(),s=await setup(f),request=await req(f,'/v1/restore-proof');
  const replay=request.clone(),res=await recovery.fetch(request,s.r);assert.equal(res.status,200);
  const body=await res.json();assert.equal(body.externalRestoreVerified,true);assert.equal(body.deletionPermitted,false);
  const p=body.receipt;
  assert.equal(p.manifestSha256,f.mh);assert.equal(p.objectKey,'bob-handset-list/v1/'+f.hash);assert.equal(p.objectVersion,version);
  assert.equal(p.receiptKeyId,rid);assert.equal(p.ciphertextSha256,f.hash);
  const fields=['version','manifestSha256','objectKey','objectVersion','sourceSha256','sourceBytes','gzipSha256','gzipBytes','ciphertextSha256','ciphertextBytes','encryptionKeyId','restoreAtMs','receiptKeyId'];
  assert.equal(await crypto.subtle.verify(rsa,receipt.publicKey,Buffer.from(body.signature,'base64url'),canonical(fields.map(k=>p[k]))),true);
  assert.equal(s.calls.filter(x=>x[0]==='get').length,1);
  assert.equal((await recovery.fetch(replay,s.r)).status,503);
  assert.equal(s.calls.filter(x=>x[0]==='get').length,1);
});
test('locked escrow, unauthorized request and wrong private key cannot read archive',async()=>{
  const f=await sealed(),s=await setup(f);s.r.HANDSET_RECOVERY_ESCROW_VERIFIED='0';
  assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof'),s.r)).status,503);
  s.r.HANDSET_RECOVERY_ESCROW_VERIFIED='1';
  assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof',{signer:receipt}),s.r)).status,403);
  s.r.HANDSET_RECEIPT_PRIVATE_KEY=await priv(device);
  assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof'),s.r)).status,503);
  assert.equal(s.calls.filter(x=>x[0]==='get').length,0);
});
test('wrong object version and damaged ciphertext never issue restore receipt',async()=>{
  const f=await sealed(),s=await setup(f);
  assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof',{version:'wrong'}),s.r)).status,503);
  const o=s.objects.get('bob-handset-list/v1/'+f.hash);o.data[0]^=1;
  assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof'),s.r)).status,503);
});
test('authenticated gzip with wrong identity, duplicate fields or broken CRC is not restorable',async()=>{
  const raw=enc.encode(JSON.stringify({batchId:batch}));
  const bad=gzipSync(raw);bad[bad.length-8]^=1;
  const variants=[await sealed(enc.encode('{"batchId":"'+batch+'","batchId":"'+batch+'"}')),
    await sealed(enc.encode('{"batchId":"'+batch+'","meta":{"x":1,"x":2}}')),
    await sealed(enc.encode('{"batchId":"'+'b'.repeat(32)+'"}')),await sealed(raw,{zip:bad})];
  for(const f of variants){const s=await setup(f);assert.equal((await recovery.fetch(await req(f,'/v1/restore-proof'),s.r)).status,503);}
});
test('strict scanner rejects malformed/duplicate JSON, handles escaped keys and nested JSON',()=>{
  const valid='{"batch\\u0049d":"'+batch+'","images":["large\\nvalue"],"nested":{"a":[null,1.2e+5,false,{}]}}';
  checkSourceJson(enc.encode(valid),batch);
  for(const bad of ['{"batchId":"'+batch+'","batch\\u0049d":"'+batch+'"}','{"batchId":"'+batch+'","x":01}','{"batchId":"'+batch+'"} false','{"batchId":"'+batch+'","x":"\\q"}'])
    assert.throws(()=>checkSourceJson(enc.encode(bad),batch));
});

test('receipt is independently accepted by the existing Python verifier',async()=>{
  const f=await sealed(),s=await setup(f),res=await recovery.fetch(await req(f,'/v1/restore-proof'),s.r);
  assert.equal(res.status,200);const result=await res.json();
  const input=JSON.stringify({manifest:Buffer.from(f.m).toString('utf8'),manifestSignature:f.sig,
    devicePublic:b64(dd),receiptPublic:b64(rd),localGzip:b64(f.zipped),...result});
  const py=`
import json, sys, base64
from cryptography.hazmat.primitives.serialization import load_der_public_key
import handset_list_archive_proof as proof
x=json.load(sys.stdin)
m=dict(zip(proof.MANIFEST_FIELDS,x['manifest'].split('\n')))
for k in ('sourceBytes','gzipBytes','ciphertextBytes'): m[k]=int(m[k])
proof.verify_device_manifest(m,x['manifestSignature'],load_der_public_key(base64.b64decode(x['devicePublic'])),m['encryptionKeyId'])
r=proof.verify_receipt(m,x['receipt'],x['signature'],receipt_public=load_der_public_key(base64.b64decode(x['receiptPublic'])),expected_version=x['receipt']['objectVersion'],local_gzip=base64.b64decode(x['localGzip']),now_ms=x['receipt']['restoreAtMs'])
assert r==dict(externalRestoreVerified=True,exactLocalCopyVerified=True,deletionPermitted=False)
`.replace("split('\n')","split('\\n')");
  const p=spawnSync('python',['-c',py],{input,encoding:'utf8',timeout:10000});
  assert.equal(p.status,0,p.stderr);
});
