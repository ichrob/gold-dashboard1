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

test('V2 corrections bind to the base, preserve original clocks and reject conflicting identities', async () => {
  const {gzipSync}=await import('node:zlib');
  const hash=value=>createHash('sha256').update(value).digest('hex');
  const key='biquote/1m', clock=60000, objects=new Map();
  const root='gold-candle-history/v1/';
  function saveManifest(value) {
    const raw=JSON.stringify(value), id=hash(raw);
    objects.set(root+'snapshots/'+id+'.json',{text:async()=>raw});
    return id;
  }
  function page(row) {
    const raw=JSON.stringify([row]), bytes=gzipSync(raw), id=hash(bytes), path=root+id+'.json.gz';
    objects.set(path,{size:bytes.length,get body(){return new Response(bytes).body;}});
    const cursor=[key,clock,row.fingerprint];
    return {key:path,compressedSha256:id,compressedBytes:bytes.length,uncompressedBytes:raw.length,
      sourceReceipt:{first:cursor,last:cursor,sha256:hash(raw)}};
  }
  const row={source_key:key,open_time:clock,recorded_at:'1970-01-01T00:03:00.000001Z',
    fingerprint:'a'.repeat(64),payload:{close:1}};
  const correction={...row,fingerprint:'b'.repeat(64),recorded_at:'1970-01-01T00:03:00.000002Z',payload:{close:2}};
  const base=saveManifest({version:1,key,pages:[page(row)]});
  const delta=(entry,parent=base)=>saveManifest({version:2,key,pages:[page(entry)],
    delta:{base:parent,startOpenTime:clock,endOpenTimeExclusive:clock+60000}});
  async function read(ids,cutoff=correction.recorded_at,catalog=[]) {
    const url=new URL('https://worker.test/v1/candle-history/biquote/1m');
    for(const [k,v] of Object.entries({manifest:base,openTime:clock,asOf:cutoff}))url.searchParams.set(k,v);
    for(const id of ids)url.searchParams.append('delta',id);
    return worker.fetch(new Request(url,{headers:{Authorization:'Bearer test'}}),
      {WRITE_TOKEN:'test',CANDLE_HISTORY_DELTAS:JSON.stringify(catalog),CANDLE_ARCHIVE:{get:path=>objects.get(path)}});
  }
  const id=delta(correction), ids=[id,id,delta(row)];
  const catalog=[{base,id,start:clock,end:clock+60000}];
  assert.deepEqual((await (await read([],correction.recorded_at,catalog)).json()).revisions,[row,correction]);
  assert.equal((await read([],correction.recorded_at,[{...catalog[0],end:clock+120000}])).status,503);
  assert.deepEqual((await (await read(ids)).json()).revisions,[row,correction]);
  assert.deepEqual((await (await read(ids,row.recorded_at)).json()).revisions,[row]);
  assert.equal((await read([delta(row,'0'.repeat(64))])).status,400);
  assert.equal((await read(['0'.repeat(64)])).status,404);
  assert.equal((await read([delta({...row,payload:{close:3}})])).status,503);
});

test('history pages keep archive and native original observation clocks across the cursor', async () => {
  const {gzipSync}=await import('node:zlib');
  const {DatabaseSync}=await import('node:sqlite');
  const hash=data=>createHash('sha256').update(data).digest('hex');
  const key='biquote/1m', minute=60000;
  const first=2*minute, later=3*minute;
  const at='1970-01-01T02:11:00.000001Z', cutoff=Date.parse(at);
  const rows=[first,later,later,later].map((open_time,i)=>({
    source_key:key,open_time,recorded_at:i<3?at:'1970-01-01T02:11:00.000002Z',
    fingerprint:String(i).repeat(64),payload:{close:i+1}}));
  const objects=new Map();
  function page(part) {
    const data=JSON.stringify(part), gzip=gzipSync(data), digest=hash(gzip);
    const path='gold-candle-history/v1/'+digest+'.json.gz';
    objects.set(path,gzip);
    const cursor=r=>[key,r.open_time,r.fingerprint];
    return {key:path,compressedSha256:digest,compressedBytes:gzip.length,uncompressedBytes:data.length,
      sourceReceipt:{first:cursor(part[0]),last:cursor(part.at(-1)),sha256:hash(data)}};
  }
  const manifest=JSON.stringify({version:1,key,pages:[page(rows.slice(0,2)),page(rows.slice(2))]});
  const bucket={async get(path) {
    if(path.endsWith('/'+hash(manifest)+'.json')) return {text:async()=>manifest};
    const gzip=objects.get(path);
    return gzip?{body:new Response(gzip).body,size:gzip.length}:null;
  }};
  const db=new DatabaseSync(':memory:');
  try {
    db.exec('CREATE TABLE bob_candle_d1_revision_v1(source_key,open_time,digest,payload,d1_first_seen_ms,PRIMARY KEY(source_key,open_time,digest)) WITHOUT ROWID');
    const insert=db.prepare('INSERT INTO bob_candle_d1_revision_v1 VALUES(?,?,?,?,?)');
    insert.run(key,first,'a','{"close":1}',cutoff);
    insert.run(key,later,'b','{"close":2}',cutoff-1);
    insert.run(key,later,'c','{"close":3}',cutoff);
    insert.run(key,later,'d','{"close":4}',cutoff+1);
    insert.run(key,later,'e','{"close":5}',null);
    insert.run('xaus/1m',later,'f','{"close":6}',cutoff);
    const env={WRITE_TOKEN:'test',CANDLE_ARCHIVE:bucket,DB:{withSession:()=>({
      prepare:sql=>({bind:(...args)=>({all:()=>({results:db.prepare(sql).all(...args)})})})
    })}};
    const url='https://worker.test/v1/candle-history/biquote/1m/page?manifest='+hash(manifest)+'&asOf='+at;
    const fetchPage=(suffix='',token='test')=>worker.fetch(new Request(url+suffix,{headers:{Authorization:'Bearer '+token}}),env);
    assert.equal((await fetchPage('','wrong')).status,403);
    assert.equal((await fetchPage('&beforeOpenTime=123')).status,400);
    const newer=await (await fetchPage()).json();
    assert.equal(newer.firstOpenTime,later);
    assert.equal(newer.lastOpenTime,130*minute);
    assert.deepEqual(newer.archiveRevisions,rows.slice(1,3));
    assert.deepEqual(newer.d1Revisions.map(r=>[r.digest,r.d1_first_seen_ms]),[['b',cutoff-1],['c',cutoff]]);
    const older=await (await fetchPage('&beforeOpenTime='+newer.nextBeforeOpenTime)).json();
    assert.equal(older.nextBeforeOpenTime,null);
    assert.deepEqual(older.archiveRevisions,[rows[0]]);
    assert.deepEqual(older.d1Revisions.map(r=>r.digest),['a']);
  } finally { db.close(); }
});

test('all twelve history routes honor their source, frame, original revision and page cursor', async () => {
  const {gzipSync}=await import('node:zlib');
  const hash=data=>createHash('sha256').update(data).digest('hex');
  const root='gold-candle-history/v1/';
  const clocks={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  for (const source of ['biquote','xaus']) for (const [frame,minutes] of Object.entries(clocks)) {
    const key=source+'/'+frame, step=minutes*60000, clock=2*step;
    const cutoff=new Date(130*step+1000).toISOString().replace(/\.\d{3}Z$/,'.000001Z');
    const rows=[{source_key:key,open_time:clock,recorded_at:new Date(3*step).toISOString().replace('.000Z','.000001Z'),
      fingerprint:'a'.repeat(64),payload:{close:1}}];
    const data=JSON.stringify(rows).replace('"close":1}', '"close":1.0}');
    const gzip=gzipSync(data), digest=hash(gzip);
    const cursor=[key,clock,rows[0].fingerprint];
    const page={key:root+digest+'.json.gz',compressedSha256:digest,
      compressedBytes:gzip.length,uncompressedBytes:data.length,
      sourceReceipt:{first:cursor,last:cursor,sha256:hash(data)}};
    const manifest=JSON.stringify({version:1,key,pages:[page]}), id=hash(manifest);
    let queries=0;
    const env={WRITE_TOKEN:'test',CANDLE_ARCHIVE:{get(path) {
      if(path===root+'snapshots/'+id+'.json')return {text:async()=>manifest};
      if(path===page.key)return {body:new Response(gzip).body,size:gzip.length};
      return null;
    }}, DB:{withSession:()=>({prepare:sql=>({bind:(actual,first,last)=>({all:()=>{
      queries++;
      assert.equal(actual,key);
      assert.equal(first%step,0);assert.equal(last%step,0);
      assert.ok(last-first<=127*step);
      assert.match(sql,/LIMIT 513/);
      return {results:[]};
    }})})})}};
    const base='https://worker.test/v1/candle-history/';
    const get=(route,params,token='test')=>worker.fetch(new Request(base+route+'?'+new URLSearchParams(params),
      {headers:{Authorization:'Bearer '+token}}),env);
    const params={manifest:id,asOf:cutoff,openTime:String(clock)};
    assert.equal((await get(key,params,'wrong')).status,403);
    const exact=await get(key,params);
    assert.equal(exact.status,200,key);
    const exactBody=await exact.text();
    assert.match(exactBody,/"close":1\.0\}/);
    assert.deepEqual(JSON.parse(exactBody).revisions,rows);
    assert.equal((await get(key,{...params,openTime:String(clock+1)})).status,400);
    const other=(source==='xaus'?'biquote':'xaus')+'/'+frame;
    assert.equal((await get(other,params)).status,400);
    assert.equal((await get(key,{...params,openTime:String(130*step)})).status,400);
    const newer=await get(key+'/page',{manifest:id,asOf:cutoff});
    assert.equal(newer.status,200);
    const raw=await newer.text();
    assert.match(raw,/"close":1\.0\}/);
    const result=JSON.parse(raw);
    assert.equal(result.key,key);
    assert.equal(result.firstOpenTime,2*step);
    assert.equal(result.lastOpenTime,129*step);
    assert.equal(result.nextBeforeOpenTime,2*step);
    assert.deepEqual(result.archiveRevisions,rows);
    const older=await (await get(key+'/page',{manifest:id,asOf:cutoff,beforeOpenTime:String(result.nextBeforeOpenTime)})).json();
    assert.equal(older.firstOpenTime,step);
    assert.equal(older.lastOpenTime,step);
    assert.equal(older.nextBeforeOpenTime,null);
    assert.deepEqual(older.archiveRevisions,[]);
    assert.equal(queries,2);
    const limited={manifest:id,asOf:cutoff,firstOpenTime:String(129*step)};
    const single=await (await get(key+'/page',limited)).json();
    assert.equal(single.firstOpenTime,single.lastOpenTime);
    assert.deepEqual(single.archiveRevisions,[]);
    for (const invalid of [step,129*step+1,130*step])
      assert.equal((await get(key+'/page',{...limited,firstOpenTime:String(invalid)})).status,400);
    assert.equal(queries,3);
    env.NATIVE_HISTORY_READ_TOKEN='handset-read';
    const mobile=await get(key+'/page',limited,'handset-read');
    assert.equal(mobile.status,key==='biquote/1m'?200:403);
    assert.equal((await get(key,params,'handset-read')).status,403);
  }
});
