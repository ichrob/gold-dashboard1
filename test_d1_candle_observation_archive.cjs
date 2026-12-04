const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { DatabaseSync } = require('node:sqlite');
const { gunzipSync, gzipSync } = require('node:zlib');
const worker = import('./ops/source-state/worker.mjs');
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const index = readFileSync('ops/source-state/candle-observation-archive-index.sql','utf8');
const start = Date.UTC(2026,0,1);
const frames = ['1m','5m','15m','30m','1h','4h'];
const prefix = 'gold-candle-history/v1/d1-observations/';

function fixture() {
  const db = new DatabaseSync(':memory:');
  db.exec('CREATE TABLE bob_candle_d1_revision_v1(source_key TEXT,open_time INTEGER,digest TEXT,payload TEXT,d1_first_seen_ms INTEGER, PRIMARY KEY(source_key,open_time,digest)) WITHOUT ROWID');
  db.exec(index);
  const objects = new Map();
  const puts = [];
  const plans = [];
  const bucket = {
    async get(key) {
      const bytes = objects.get(key);
      return bytes ? {size:bytes.length,etag:sha(bytes),body:new Response(bytes).body,
        json:async()=>JSON.parse(bytes.toString())} : null;
    },
    async head(key) {return objects.has(key) ? {size:objects.get(key).length} : null;},
    async put(key,data,{onlyIf}) {
      const prior = objects.get(key);
      if (prior && onlyIf.etagDoesNotMatch === '*' || onlyIf.etagMatches && (!prior || sha(prior)!==onlyIf.etagMatches))
        return null;
      puts.push(key);
      objects.set(key,Buffer.from(data));
      return {etag:sha(objects.get(key))};
    }
  };
  const env = {WRITE_TOKEN:'test',CANDLE_D1_R2_START_MS:String(start),CANDLE_ARCHIVE:bucket,
    DB:{withSession:()=>({prepare:sql=>({bind:(...args)=>({all:()=>{
      plans.push(db.prepare('EXPLAIN QUERY PLAN '+sql).all(...args).map(v=>v.detail).join(','));
      return {results:db.prepare(sql).all(...args)};
    }})})})}};
  function insert(source,frame,seen,price) {
    const key = source+'/'+frame, clock = start-86400000;
    const label = source==='biquote'?'biquote · XAU/USD Broker/MT5':'XAUS · datierte XAU/USD-Historie';
    const raw = JSON.stringify({openTime:clock,open:price,high:price,low:price,close:price,
      isOpen:false,providerIsOpen:false,instrument:'XAU/USD',source:label}).replace('"high":2,','"high":2.000,');
    const row = {source_key:key,open_time:clock,digest:sha(raw),payload:raw,d1_first_seen_ms:seen};
    db.prepare('INSERT INTO bob_candle_d1_revision_v1 VALUES(?,?,?,?,?)').run(...Object.values(row));
    return row;
  }
  return {db,env,bucket,objects,puts,plans,insert};
}

test('bounded tail preserves raw D1 history for twelve series, timestamp ties and late old-clock corrections',async()=>{
  const {archiveD1ObservationPage,restoreD1ObservationPage,default:handler} = await worker;
  const f=fixture(), expected=[];
  f.insert('biquote','1m',null,1); // Original observation date is unknown.
  f.insert('biquote','1m',start-1,2);
  for(const source of ['xaus','biquote']) for(const frame of frames)
    expected.push(f.insert(source,frame,start,3));
  for(let price=4;price<=124;price++) expected.push(f.insert('biquote','1m',start,price));
  const later=f.insert('xaus','1h',start+1000,2);
  const one=await archiveD1ObservationPage(f.env,start+120000);
  const two=await archiveD1ObservationPage(f.env,start+120000);
  assert.equal(one.count,128); assert.equal(two.count,5);
  const writes=f.puts.length;
  assert.equal((await archiveD1ObservationPage(f.env,start+120000)).status,'caught-up');
  assert.equal(f.puts.length,writes);
  assert.ok(f.plans.every(p=>p.includes('SEARCH') && !p.includes('TEMP B-TREE')));
  const third=await archiveD1ObservationPage(f.env,start+121000);
  assert.equal(third.count,1);
  expected.push(later);
  const archiveOnly={WRITE_TOKEN:'test',CANDLE_ARCHIVE:f.bucket}; // Deliberately no D1.
  async function read(key,token='test') {return handler.fetch(new Request('https://worker.test/v1/candle-archive/d1-observations/'+key,
    {headers:{Authorization:'Bearer '+token}}),archiveOnly);}
  assert.equal((await read('head','wrong')).status,403);
  const head=await (await read('head')).json();
  assert.equal(head.tip,third.tip);
  const records=[];
  let id=head.tip, cursor=head.after;
  while(id) {
    const raw=await (await read(id)).text();
    assert.equal(sha(raw),id);
    const page=JSON.parse(raw);
    const last=page.rows.at(-1);
    assert.deepEqual([last.d1_first_seen_ms,last.source_key,last.open_time,last.digest],cursor);
    records.unshift(...page.rows); cursor=page.after; id=page.previous;
  }
  assert.deepEqual(cursor,[start,'',0,'']);
  assert.equal(records.length,134);
  assert.deepEqual(records.map(r=>[r.source_key,r.digest,r.payload,r.d1_first_seen_ms]).sort(),
    expected.map(r=>[r.source_key,r.digest,r.payload,r.d1_first_seen_ms]).sort());
  assert.ok(records.find(r=>r.digest===later.digest).payload.includes('"high":2.000'));
  f.objects.set(prefix+third.tip+'.json.gz',gzipSync('[]'));
  await assert.rejects(restoreD1ObservationPage(f.bucket,third.tip),/checksum/);
});

test('remote readback before ACK, restart recovery, CAS conflict, missing index and invalid SHA fail safely',async()=>{
  const {archiveD1ObservationPage} = await worker;
  const f=fixture(); f.insert('biquote','1m',start,2);
  const get=f.bucket.get;
  f.bucket.get=async key=>key.endsWith('.json.gz') ? null : get.call(f.bucket,key);
  await assert.rejects(archiveD1ObservationPage(f.env,start+120000),/Missing D1 observation readback/);
  assert.ok(!f.objects.has(prefix+'head.json'));
  f.bucket.get=get;
  const orphan = f.puts[0];
  const original = f.objects.get(orphan);
  f.objects.set(orphan,gzipSync(Buffer.concat([Buffer.from('\ufeff'),gunzipSync(original)])));
  await assert.rejects(archiveD1ObservationPage(f.env,start+120000),/checksum mismatch/);
  assert.ok(!f.objects.has(prefix+'head.json'));
  f.objects.set(orphan,original);
  const results=await Promise.all([archiveD1ObservationPage(f.env,start+120000),archiveD1ObservationPage(f.env,start+120000)]);
  assert.deepEqual(results.map(r=>r.status).sort(),['archived','concurrent-update']);
  assert.equal(f.puts.filter(k=>k.endsWith('.gz')).length,1);
  const head=f.objects.get(prefix+'head.json').toString();
  await assert.rejects(archiveD1ObservationPage({...f.env,CANDLE_D1_R2_START_MS:String(start+1)},start+121000),/origin changed/);
  f.db.exec('DROP INDEX bob_candle_d1_observation_archive_order');
  await assert.rejects(archiveD1ObservationPage(f.env,start+121000),/no such index/);
  f.db.exec(index);
  f.insert('xaus','1h',start+1,3);
  f.db.prepare('UPDATE bob_candle_d1_revision_v1 SET digest=? WHERE source_key=?').run('0'.repeat(64),'xaus/1h');
  await assert.rejects(archiveD1ObservationPage(f.env,start+121000),/identity mismatch/);
  assert.equal(f.objects.get(prefix+'head.json').toString(),head);
});

test('UTF-8 byte limit splits the largest complete prefix and resumes the remaining timestamp ties',async()=>{
  const {archiveD1ObservationPage,restoreD1ObservationPage} = await worker;
  const f = fixture();
  // candleWindow checks the parsed canonical fields and raw.length <= 1800
  // UTF-16 code units. Duplicated JSON members can contain multibyte text.
  const large = '金'.repeat(1550);
  const replace = f.db.prepare('UPDATE bob_candle_d1_revision_v1 SET payload=?,digest=? WHERE source_key=? AND digest=?');
  const expected = new Set();
  for (let i=1;i<=128;i++) {
    const row=f.insert('xaus','1m',start,i);
    const raw='{"source":"'+large+'",'+row.payload.slice(1);
    assert.ok(raw.length<=1800);
    expected.add(sha(raw));
    replace.run(raw,sha(raw),row.source_key,row.digest);
  }
  const one=await archiveD1ObservationPage(f.env,start+120000);
  const two=await archiveD1ObservationPage(f.env,start+120000);
  assert.ok(one.count>0 && one.count<128);
  assert.equal(one.count+two.count,128);
  assert.equal(f.plans.length,2);
  const first=await restoreD1ObservationPage(f.bucket,one.tip);
  const next=await restoreD1ObservationPage(f.bucket,two.tip);
  assert.equal(next.previous,one.tip);
  assert.ok(Buffer.byteLength(JSON.stringify(first))<=524288);
  assert.ok(Buffer.byteLength(JSON.stringify({...first,rows:[...first.rows,next.rows[0]]}))>524288);
  assert.deepEqual(new Set([...first.rows,...next.rows].map(r=>r.digest)),expected);
  assert.equal((await archiveD1ObservationPage(f.env,start+120000)).status,'caught-up');
  assert.equal(f.puts.filter(k=>k.endsWith('.gz')).length,2);
});

test('existing scheduled tick reports verified archive, caught-up and failed runs',async t=>{
  const {default:handler} = await worker;
  const f = fixture();
  f.insert('biquote','1m',start,2);
  f.env.CANDLE_EXTERNAL_FRAMES = '1';
  f.env.CANDLE_D1_R2_TAIL = '1';
  const log = t.mock.method(console,'log',()=>{});
  const error = t.mock.method(console,'error',()=>{});
  // On this local Saturday the synthetic event reaches the archive branch,
  // while the acquisition branch exits before any provider request.
  const scheduledTime = Date.UTC(2026,0,3,12);
  async function run(time) {
    const pending = [];
    await handler.scheduled({cron:'* * * * 1-5',scheduledTime:time},f.env,
      {waitUntil:promise=>pending.push(promise)});
    return Promise.allSettled(pending);
  }
  assert.ok((await run(scheduledTime)).every(job=>job.status==='fulfilled'));
  const [marker,archived] = log.mock.calls[0].arguments;
  assert.equal(marker,'BOB_D1_R2_ARCHIVE');
  assert.deepEqual(archived,{scheduledTime,status:'archived',tip:JSON.parse(f.objects.get(prefix+'head.json')).tip,
    count:1,cursorSeenMs:start});
  await run(scheduledTime+60000);
  assert.equal(log.mock.calls.length,1);
  await run(scheduledTime+600000);
  assert.deepEqual(log.mock.calls[1].arguments[1],{scheduledTime:scheduledTime+600000,status:'caught-up',
    through:scheduledTime+480000,tip:archived.tip,cursorSeenMs:start});
  assert.equal(f.puts.length,2);
  f.db.exec('DROP INDEX bob_candle_d1_observation_archive_order');
  assert.equal((await run(scheduledTime+1200000)).at(-1).status,'rejected');
  assert.deepEqual(error.mock.calls[0].arguments,
    ['BOB_D1_R2_ARCHIVE',{scheduledTime:scheduledTime+1200000,status:'error'}]);
});
