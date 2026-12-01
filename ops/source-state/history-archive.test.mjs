import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import worker from './worker.mjs';

test('private archive accepts only authenticated immutable content and verifies its hash', async () => {
  const objects = new Map();
  const env = {WRITE_TOKEN:'test', CANDLE_ARCHIVE:{
    put(key, data, options) {
      assert.deepEqual(options.onlyIf,{etagDoesNotMatch:'*'});
      if (!objects.has(key)) objects.set(key,data);
    },
    get(key) {return objects.has(key) ? {body:objects.get(key)} : null;}
  }};
  const bytes = new TextEncoder().encode('example');
  const hex = createHash('sha256').update(bytes).digest('hex');
  const url = 'https://worker.test/v1/candle-archive/pages/'+hex;
  async function call(method, body, token='test') {
    const headers = {Authorization:'Bearer '+token};
    if (body) headers['Content-Length']=String(body.length);
    return worker.fetch(new Request(url,{method,headers,body}),env);
  }
  assert.equal((await call('PUT',bytes,'other')).status,403);
  assert.equal((await call('GET')).status,404);
  assert.equal((await call('PUT',new Uint8Array([1]))).status,400);
  for(let n=0;n<2;n++) assert.equal((await call('PUT',bytes)).status,204);
  assert.equal(objects.size,1);
  assert.equal(await (await call('GET')).text(),'example');
  assert.equal((await call('DELETE')).status,405);
});

test('minute research reads observations at their original microsecond cutoff', async () => {
  const {gzipSync}=await import('node:zlib');
  const hash=data=>createHash('sha256').update(data).digest('hex');
  const clock=60000,key='biquote/1m';
  const rows=['1970-01-01T00:03:00.000001Z','1970-01-01T00:03:00.000002Z'].map((recorded_at,i)=>
    ({source_key:key,open_time:clock,recorded_at,payload:{close:i+1},fingerprint:String(i).repeat(64)}));
  const data=JSON.stringify(rows), gzip=gzipSync(data), digest=hash(gzip);
  const page={key:'gold-candle-history/v1/'+digest+'.json.gz',compressedSha256:digest,
    compressedBytes:gzip.length,uncompressedBytes:data.length,sourceReceipt:{
      first:[key,clock,rows[0].fingerprint],last:[key,clock,rows[1].fingerprint],sha256:hash(data)}};
  const manifest=JSON.stringify({version:1,key,pages:[page]});
  const bucket={async get(k) {
    if(k.endsWith('/'+hash(manifest)+'.json'))return {text:async()=>manifest};
    if(k===page.key)return {body:new Response(gzip).body,size:gzip.length};
    return null;
  }};
  const env={WRITE_TOKEN:'test',CANDLE_ARCHIVE:bucket};
  for(const [asOf,count,status] of [['1970-01-01T00:03:00.000000Z',0,'absent'],
    [rows[0].recorded_at,1,'unique'],[rows[1].recorded_at,2,'ambiguous']]) {
    const url='https://worker.test/v1/candle-history/biquote/1m?manifest='+hash(manifest)+'&openTime='+clock+'&asOf='+asOf;
    const result=await worker.fetch(new Request(url,{headers:{Authorization:'Bearer test'}}),env);
    const record=await result.json();
    assert.equal(record.status,status);
    assert.deepEqual(record.revisions,rows.slice(0,count));
  }
});
