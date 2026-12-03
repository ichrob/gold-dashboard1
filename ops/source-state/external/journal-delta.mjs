// One immutable operations interval. Standalone tables use the interval's last
// receipt time as an upper bound. No all-journal parity is inferred.
import {createHash} from 'node:crypto';
import {pathToFileURL} from 'node:url';
import {readFile} from 'node:fs/promises';
import {createClient} from '@libsql/client';
import {importSlice, validateTables} from './native-import.mjs';

const first = 6700, last = 7151;
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const names = ['bob_operations_v1','bob_operation_codes_v1','bob_health_flags_v2',
  'bob_health_samples_v2','bob_repairs_v1','bob_status_views_v1'];
const blank = () => Object.fromEntries(names.map(name => [name, []]));
const [ops,codes,flags,samples,repairs,status] = names;
const limit = 256;
const account = '66083f31bf7104b0a09cd6b96e4846fa';
const database = 'd9c090b0-2aef-49e7-bbcc-047645a8338f';
const target = 'libsql://bob-operations-staging-ichrob.aws-eu-central-1.turso.io';

// Emit original text verbatim. 26 significant digits preserve binary64
// clocks even when a D1 JSON serializer uses a shorter decimal format.
export const sourceSql = await readFile(new URL('./journal-delta.sql',import.meta.url),'utf8');

export function prepare(rows, lo=first, hi=last) {
  const tables=blank(), dependents=new Map(), dictionaries=new Map();
  let expected=lo;
  for (const {t,n,a,b,c,d,e} of rows) {
    const clock = value => {
      if (typeof value !== 'string' || !value.trim() || !Number.isFinite(Number(value)))
        throw new Error('Malformed source clock');
      return Number(value);
    };
    if (t===0) {
      if (n!==expected++ || dependents.has(a)) throw new Error('Incomplete source interval');
      tables[ops].push([a,b,clock(c),clock(d),e]);
      dependents.set(a,[]);
    } else if (t===1 || t===3) {
      const name=names[t], row=t===1?[a,clock(b),c,d,e]:[a,clock(b),c];
      if (!dependents.has(c)) throw new Error('Unknown source dependency');
      tables[name].push(row);
      dependents.get(c).push([name,row]);
    } else if (t===2) {
      const row=[a,b,c,d];
      tables[flags].push(row);
      if (!dictionaries.has(b)) dictionaries.set(b,[]);
      dictionaries.get(b).push(row);
    } else if (t===4) tables[repairs].push([a,b,c,clock(d),clock(e)]);
    else if (t===5) tables[status].push([a,b,clock(c),d]);
    else throw new Error('Unknown source table');
  }
  if (expected!==hi+1 || tables[repairs].length>256 || tables[status].length>256)
    throw new Error('Incomplete or oversized source interval');
  for (const key of dictionaries.keys()) {
    if (!tables[samples].some(row=>row[0]===key)) throw new Error('Unreferenced source dictionary');
  }
  const packages=[];
  let part=blank(), used=new Set(), size=0;
  function flush() {
    if (!size) return;
    validateTables(part);
    const bytes=Buffer.from(JSON.stringify(part));
    if (bytes.length>4*1024*1024) throw new Error('Source package too large');
    packages.push({bytes,sha256:digest(bytes)});
    part=blank(); used=new Set(); size=0;
  }
  for (const row of tables[ops]) {
    const deps=dependents.get(row[0]);
    const patterns=[...new Set(deps.filter(([name])=>name===samples).map(([,r])=>r[0]))];
    function needed() {
      return patterns.filter(p=>!used.has(p)).flatMap(p=>dictionaries.get(p)??[]);
    }
    if (size+1+deps.length+needed().length>limit) flush();
    const additions=needed();
    part[flags].push(...additions);
    size+=1+deps.length+additions.length;
    for (const p of patterns) used.add(p);
    part[ops].push(row);
    for (const [name,dependent] of deps) part[name].push(dependent);
  }
  for (const name of [repairs,status]) for (const row of tables[name]) {
    if (size===limit) flush();
    part[name].push(row); size++;
  }
  flush();
  const receipt={version:1,account,database,first:lo,last:hi,sqlSha256:digest(sourceSql),
    counts:Object.fromEntries(names.map(name=>[name,tables[name].length])),
    packages:packages.map(p=>p.sha256)};
  return {receipt,packages,sha256:digest(JSON.stringify(receipt))};
}

// This is the single original reported in the failed first-window import.
export async function inspectTransport(client, source) {
  const original=source.find(r=>r.t===0 && r.n===6703);
  if (!original) throw new Error('Missing diagnostic source row');
  const {a:id,b:stage,c:observedText,d:receivedText,e:event}=original;
  const observed=Number(observedText), received=Number(receivedText);
  const result=await client.execute({sql:`
    WITH input(id,stage,observed,received,event,source_o,source_r) AS (VALUES(?,?,?,?,?,?,?))
    SELECT id,stage,event,observed,received,
           printf('%!.26g',observed),printf('%!.26g',received),
           observed IS CAST(source_o AS REAL),received IS CAST(source_r AS REAL),
           printf('%!.26g',CAST(source_o AS REAL)),printf('%!.26g',CAST(source_r AS REAL)),
           (SELECT count(*) FROM bob_next_operations_v1 target WHERE target.id=input.id)
    FROM input`, args:[id,stage,observed,received,event,observedText,receivedText]});
  const [echoId,echoStage,echoEvent,echoObserved,echoReceived,boundO,boundR,matchO,matchR,textO,textR,count]=Array.from(result.rows[0]);
  const summary={ordinal:6703,existing:Number(count),textEcho:[echoId===id,echoStage===stage,echoEvent===event],
    realEcho:[Object.is(echoObserved,observed),Object.is(echoReceived,received)],
    numericBindEqualsSource:[matchO===1,matchR===1],
    sqliteNumericBind:[boundO,boundR],sqliteSourceCast:[textO,textR]};
  if (count===1) {
    const existing=await client.execute({sql:`SELECT id IS ?,stage IS ?,observed IS CAST(? AS REAL),
      received IS CAST(? AS REAL),event IS ? FROM bob_next_operations_v1 WHERE id=?`,
      args:[id,stage,observedText,receivedText,event,id]});
    summary.existingFieldsMatch=Array.from(existing.rows[0],n=>n===1);
  }
  return summary;
}

async function main() {
  const {JOURNAL_MODE:mode,SOURCE_DIGEST:anchor,TURSO_AUTH_TOKEN:authToken,SOURCE_FILE:path}=process.env;
  if (!['journal-source','journal-import'].includes(mode) || !/^[0-9a-f]{64}$/.test(anchor)
      || (mode==='journal-import' && !authToken)) throw new Error('Invalid configuration');
  const raw=await readFile(path);
  if (raw.length>8*1024*1024 || digest(raw)!==anchor) throw new Error('Source differs from independent receipt');
  const rows=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
  const {receipt,packages,sha256}=prepare(rows);
  console.log(JSON.stringify({sourceSha256:anchor,sourceBytes:raw.length,receipt,sha256}));
  if (mode==='journal-source') return;
  const client=createClient({url:target,authToken});
  try {
    const diagnostic=await inspectTransport(client,rows);
    console.log(JSON.stringify({transport:diagnostic}));
    if (!diagnostic.textEcho.every(Boolean) || diagnostic.existingFieldsMatch?.includes(false))
      throw new Error('Source and target diagnostic mismatch');
    for (const [i,{bytes,sha256:hash}] of packages.entries()) {
      let phase='import';
      try {
        const result=await importSlice(client,bytes,hash);
        phase='retry';
        const repeat=await importSlice(client,bytes,hash);
        if (repeat.inserted!==0) throw new Error('Nonidentical retry');
        console.log(JSON.stringify({package:i+1,sha256:hash,inserted:result.inserted,retryInserted:0}));
      } catch (error) {
        // Only locally defined validation errors may appear in the public receipt.
        const msg=String(error.message);
        const safeConflict=/^Target conflict in bob_[a-z0-9_]+ key-sha256=[0-9a-f]{64} fields=[a-z_,]+ sqlite-fields=[a-z_,]+$/.test(msg);
        const safeCount=/^Unexpected dependent rows in bob_[a-z0-9_]+$/.test(msg);
        const reason=safeConflict||safeCount?msg:'validation or provider failure';
        console.error(JSON.stringify({package:i+1,sha256:hash,phase,reason}));
        throw new Error('Native package verification failed');
      }
    }
  } finally {client.close();}
}
if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  main().catch(error=>{
    const msg=String(error.message);
    console.error(/^D1 HTTP [0-9]{3}$|^Source differs from independent receipt$/.test(msg)?msg:'Journal delta failed');
    process.exitCode=1;
  });
}
