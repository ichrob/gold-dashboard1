// Independent KV archive replay. Archived events never acquire a D1 ordinal.
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import {importSlice} from './native-import.mjs';

const hash=raw=>createHash('sha256').update(raw).digest('hex');
const check=(ok,msg)=>{if(!ok)throw new Error(msg);};
const parse=raw=>JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
const contract={packs:75,events:212,only:140,existing:78,
  selection:'c136f20dc4b3efd5e38333a265c0eb5e43400502abe1ac27dfe7b406ae1f3229'};
const base64=s=>{
  check(typeof s==='string','Invalid source encoding');
  const bytes=Buffer.from(s,'base64');check(bytes.toString('base64')===s,'Invalid source encoding');return bytes;
};
export function verifyArchivePacks(envelope,expected=contract) {
  const selection=base64(envelope.selectionBase64);
  check(envelope.format==='bob-journal-kv-only-v1' && hash(selection)===expected.selection &&
    envelope.selectionSha256===expected.selection && Array.isArray(envelope.packs) &&
    envelope.packs.length===expected.packs,'Unexpected independent KV manifest');
  const events=[],packs=[],byId=new Map(),keys=new Set();let bytes=0;
  for(const p of envelope.packs) {
    check(!keys.has(p.keySha256)&&/^[0-9a-f]{64}$/.test(p.keySha256)&&Number.isSafeInteger(p.sourceBytes)&&
      p.sourceBytes>0&&p.sourceBytes<=1024*1024,'Invalid KV pack');
    keys.add(p.keySha256);bytes+=p.sourceBytes;check(bytes<=8*1024*1024,'KV expansion bound exceeded');
    const zipped=base64(p.gzipBase64);
    check(p.gzipBytes===zipped.length&&p.gzipSha256===hash(zipped),'Compressed KV bytes differ');
    const raw=gunzipSync(zipped,{maxOutputLength:p.sourceBytes});
    check(raw.length===p.sourceBytes&&hash(raw)===p.keySha256,'KV key does not match original bytes');
    const entries=parse(raw);
    check(Array.isArray(entries)&&entries.length>0&&entries.length<=128,'Invalid original pack size');
    for(const row of entries) {
      const event=JSON.parse(row.event);
      check(typeof row.event==='string'&&typeof row.id==='string'&&/^[a-f0-9]{32}$/.test(row.id)&&
        event.id===row.id&&typeof event.stage==='string'&&Number.isFinite(event.at)&&Number.isFinite(row.received)&&
        !byId.has(row.id),'KV original identity, clock or uniqueness mismatch');
      const item={id:row.id,stage:event.stage,at:event.at,received:row.received,event:row.event,key:p.keySha256};
      events.push(item);byId.set(row.id,item);
    }
    packs.push({key:p.keySha256,gzip:p.gzipSha256,bytes:p.gzipBytes,sourceBytes:p.sourceBytes,count:entries.length});
  }
  check(events.length===expected.events,'Unexpected archive ID count');
  const selected=parse(selection);check(Array.isArray(selected)&&selected.length===expected.only,'Unexpected archive-only selection');
  const only=new Set();
  for(const row of selected) {
    const e=byId.get(row.id);
    check(!only.has(row.id)&&e?.key===row.pack&&e.stage==='push-delivery'&&Object.is(e.received,row.received)&&
      e.event===row.event,'Archive-only identity or content differs from original pack');
    only.add(row.id);
  }
  return {events,packs,only,selection:expected.selection,expectedExisting:expected.existing};
}

const receipt='bob_next_kv_source_receipts_v1', packTable='bob_next_kv_packs_v1', members='bob_next_kv_events_v1';
const schema=[
  'CREATE TABLE IF NOT EXISTS '+receipt+' (source_sha TEXT PRIMARY KEY,source_version TEXT NOT NULL,source_bytes INTEGER NOT NULL,selection_sha TEXT NOT NULL,initial_existing INTEGER NOT NULL,inserted INTEGER NOT NULL)',
  'CREATE TABLE IF NOT EXISTS '+packTable+' (source_sha TEXT NOT NULL REFERENCES '+receipt+'(source_sha),pack_sha TEXT NOT NULL,gzip_sha TEXT NOT NULL,gzip_bytes INTEGER NOT NULL,source_bytes INTEGER NOT NULL,event_count INTEGER NOT NULL,PRIMARY KEY(source_sha,pack_sha))',
  'CREATE TABLE IF NOT EXISTS '+members+' (source_sha TEXT NOT NULL,pack_sha TEXT NOT NULL,event_id TEXT NOT NULL REFERENCES bob_next_operations_v1(id),archive_only INTEGER NOT NULL CHECK(archive_only IN(0,1)),PRIMARY KEY(source_sha,pack_sha,event_id),FOREIGN KEY(source_sha,pack_sha) REFERENCES '+packTable+'(source_sha,pack_sha))',
  'CREATE INDEX IF NOT EXISTS bob_next_kv_event_id ON '+members+'(event_id,archive_only)',
  'CREATE VIEW IF NOT EXISTS bob_kv_only_operations_v1 AS SELECT o.* FROM bob_next_operations_v1 o WHERE EXISTS(SELECT 1 FROM '+members+' m WHERE m.event_id=o.id AND m.archive_only=1)',
  'CREATE VIEW IF NOT EXISTS bob_all_operations_v1 AS SELECT * FROM bob_d1_operations_v1 UNION ALL SELECT a.* FROM bob_kv_only_operations_v1 a WHERE NOT EXISTS(SELECT 1 FROM bob_d1_operations_v1 d WHERE d.id=a.id)'];

function originalCheck(table,rows,mode) {
  // JSON carries the original strings and round-trip decimal clocks. Only
  // aggregate comparisons leave SQLite, including the expected absent keys.
  const encoded=JSON.stringify(rows.map(e=>[e.id,e.stage,e.at.toPrecision(17),e.received.toPrecision(17),e.event,e.only?1:0]));
  const exact="o.stage IS (p.value->>1) AND o.observed IS CAST(p.value->>2 AS REAL) AND "+
    "o.received IS CAST(p.value->>3 AS REAL) AND o.event IS (p.value->>4)";
  const mismatch=mode==='d1'?"CASE WHEN (p.value->>5)=1 THEN o.id IS NOT NULL ELSE o.id IS NULL OR NOT ("+exact+") END":
    "o.id IS NOT NULL AND NOT ("+exact+")";
  return {sql:"SELECT count(o.id) found,sum(CASE WHEN "+mismatch+" THEN 1 ELSE 0 END) mismatch "+
    "FROM json_each(?) p LEFT JOIN "+table+" o ON o.id=p.value->>0",args:[encoded]};
}
export async function acceptArchive(client,archive,source) {
  check(/^[a-f0-9]{64}$/.test(source.sha)&&/^[A-Za-z0-9_-]{1,256}$/.test(source.version)&&source.version!=='null'&&
    Number.isSafeInteger(source.bytes)&&source.bytes>0&&source.bytes<=8*1024*1024,'Invalid pinned archive source');
  const selected=archive.events.filter(e=>archive.only.has(e.id));
  const tables={bob_operations_v1:selected.map(e=>[e.id,e.stage,e.at,e.received,e.event]),
    bob_operation_codes_v1:[],bob_health_flags_v2:[],bob_health_samples_v2:[],bob_repairs_v1:[],bob_status_views_v1:[]};
  const bytes=Buffer.from(JSON.stringify(tables)),sha=hash(bytes);
  await client.batch(schema,'write');
  let existing;
  const hooks={
    async beforeInsert(tx) {
      const [prior,d1,native]=await tx.batch([
        {sql:'SELECT * FROM '+receipt+' WHERE source_sha=?',args:[source.sha]},
        originalCheck('bob_d1_operations_v1',archive.events.map(e=>({...e,only:archive.only.has(e.id)})),'d1'),
        originalCheck('bob_next_operations_v1',selected,'native')]);
      const record=prior.rows[0];
      if(record) check(record.source_version===source.version && record.source_bytes===source.bytes &&
        record.selection_sha===archive.selection && record.initial_existing===archive.expectedExisting &&
        record.inserted===selected.length-archive.expectedExisting,'Prior KV receipt conflict');
      check(d1.rows[0].found===archive.events.length-selected.length&&d1.rows[0].mismatch===0,'KV vs D1 classification or original mismatch');
      check(native.rows[0].mismatch===0,'KV vs native original conflict');
      existing=native.rows[0].found;
      check(existing===(record?selected.length:archive.expectedExisting),'Unexpected pre-import KV membership');
    },
    async afterReadback(tx,inserted) {
      check(inserted===selected.length-existing,'KV insert count mismatch');
      const packs=JSON.stringify(archive.packs.map(p=>[p.key,p.gzip,p.bytes,p.sourceBytes,p.count]));
      const events=JSON.stringify(archive.events.map(e=>[e.key,e.id,archive.only.has(e.id)?1:0]));
      const result=await tx.batch([
        {sql:'INSERT INTO '+receipt+' VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING',
         args:[source.sha,source.version,source.bytes,archive.selection,archive.expectedExisting,selected.length-archive.expectedExisting]},
        {sql:'INSERT INTO '+packTable+' SELECT ?,value->>0,value->>1,value->>2,value->>3,value->>4 FROM json_each(?) WHERE true ON CONFLICT DO NOTHING',args:[source.sha,packs]},
        {sql:'INSERT INTO '+members+' SELECT ?,value->>0,value->>1,value->>2 FROM json_each(?) WHERE true ON CONFLICT DO NOTHING',args:[source.sha,events]},
        {sql:'SELECT count(*) n FROM json_each(?) p JOIN '+packTable+' t ON t.source_sha=? AND t.pack_sha=p.value->>0 AND t.gzip_sha=p.value->>1 AND t.gzip_bytes=p.value->>2 AND t.source_bytes=p.value->>3 AND t.event_count=p.value->>4',args:[packs,source.sha]},
        {sql:'SELECT count(*) n FROM json_each(?) p JOIN '+members+' t ON t.source_sha=? AND t.pack_sha=p.value->>0 AND t.event_id=p.value->>1 AND t.archive_only=p.value->>2',args:[events,source.sha]},
        {sql:'SELECT count(*) n FROM '+packTable+' WHERE source_sha=?',args:[source.sha]},
        {sql:'SELECT count(*) n FROM '+members+' WHERE source_sha=?',args:[source.sha]}]);
      const actual=result.slice(3).map(r=>r.rows[0].n);
      const expected=[archive.packs.length,archive.events.length,archive.packs.length,archive.events.length];
      check(actual.every((n,i)=>n===expected[i]),'KV provenance readback mismatch');
    }
  };
  const first=await importSlice(client,bytes,sha,hooks);
  const repeat=await importSlice(client,bytes,sha,hooks);
  check(repeat.inserted===0,'Non-idempotent KV retry');
  return {source,selectionSha256:archive.selection,packageSha256:sha,packs:archive.packs.length,
    unique:archive.events.length,archiveOnly:selected.length,overlap:archive.events.length-selected.length,
    inserted:first.inserted,retryInserted:repeat.inserted};
}
