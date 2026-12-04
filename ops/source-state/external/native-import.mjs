// Offline preparation and bounded native libSQL imports of a closed journal slice.
// The expected digest must come from an independently retained source manifest.
import {createHash} from 'node:crypto';
import {createReadStream} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {isDeepStrictEqual} from 'node:util';
import {createClient} from '@libsql/client';

const maxSliceBytes = 4*1024*1024;
const specs = [
  ['bob_operations_v1', ['id','stage','observed','received','event'], ['id']],
  ['bob_operation_codes_v1', ['code','observed','event_id','good','bad'], ['code','observed','event_id']],
  ['bob_health_flags_v2', ['code','flags','good','bad'], ['code','flags']],
  ['bob_health_samples_v2', ['flags','observed','event_id'], ['flags','observed','event_id']],
  ['bob_repairs_v1', ['id','kind','code','at','received'], ['id']],
  ['bob_status_views_v1', ['name','key','at','payload'], ['name','key']]
];

function requireMatch(condition, message) {
  if (!condition) throw new Error(message);
}

export function validateTables(tables) {
  requireMatch(tables && isDeepStrictEqual(Object.keys(tables).sort(), specs.map(s=>s[0]).sort()),
    'Expected all six journal tables');
  let count = 0;
  for (const [name,columns,keys] of specs) {
    const rows = tables[name];
    requireMatch(Array.isArray(rows), 'Invalid row list in '+name);
    count += rows.length;
    requireMatch(count <= 256, 'Split the source into smaller dependency-complete slices');
    const seen = new Set();
    for (const row of rows) {
      requireMatch(Array.isArray(row) && row.length === columns.length, 'Invalid row width in '+name);
      for (const [i,column] of columns.entries()) {
        const value = row[i];
        const valid = ['observed','received','at'].includes(column) ? Number.isFinite(value) :
          ['good','bad'].includes(column) ? value === 0 || value === 1 : typeof value === 'string';
        requireMatch(valid, 'Invalid '+name+'.'+column);
      }
      const key = JSON.stringify(keys.map(k=>row[columns.indexOf(k)]));
      requireMatch(!seen.has(key), 'Duplicate source key in '+name);
      seen.add(key);
    }
  }
  const originals = new Map(tables.bob_operations_v1.map(([id,stage,at,,raw])=>{
    const e = JSON.parse(raw);
    requireMatch(e.id === id && e.stage === stage && e.at === at, 'Event identity mismatch');
    return [id,e];
  }));
  const evidence = new Map();
  function attach(id,at,entries) {
    const e = originals.get(id);
    requireMatch(e?.stage === 'health' && e.at === at, 'Orphan or mismatched evidence');
    const found = evidence.get(id) ?? new Map();
    for (const [code,good,bad] of entries) {
      requireMatch(!found.has(code), 'Duplicate evidence representation');
      found.set(code,[good,bad]);
    }
    evidence.set(id,found);
  }
  for (const [code,at,id,good,bad] of tables.bob_operation_codes_v1)
    attach(id,at,[[code,good,bad]]);
  const dictionary = new Map();
  for (const [code,flags,good,bad] of tables.bob_health_flags_v2) {
    const group = dictionary.get(flags) ?? new Map();
    group.set(code,[good,bad]);
    dictionary.set(flags,group);
  }
  for (const [flags,group] of dictionary) {
    const entries = JSON.parse(flags);
    requireMatch(Array.isArray(entries) && entries.length === group.size &&
      new Set(entries.map(e=>e[0])).size === group.size &&
      entries.every(([c,g,b])=>isDeepStrictEqual(group.get(c),[g,b])), 'Incomplete flags dictionary');
  }
  for (const [flags,at,id] of tables.bob_health_samples_v2) {
    requireMatch(dictionary.has(flags) && !evidence.has(id),'Missing dictionary or mixed evidence');
    attach(id,at,JSON.parse(flags));
  }
  for (const [id,e] of originals) {
    if (e.stage !== 'health') continue;
    const expected = new Map();
    for (const code of e.payload.goodCodes ?? [])
      if (typeof code === 'string') expected.set(code,[Number(e.payload.evidenceVersion===2),0]);
    for (const code of e.payload.badCodes ?? [])
      if (typeof code === 'string') expected.set(code,[expected.get(code)?.[0]??0,1]);
    requireMatch(isDeepStrictEqual(expected,evidence.get(id)??new Map()), 'Missing or altered health evidence');
  }
}

const clocks = new Set(['observed','received','at']);
const parameter = col => clocks.has(col) ? 'CAST(? AS REAL)' : '?';
const bindValue = (col, value) => clocks.has(col) ? value.toPrecision(17) : value;
const readExpression = col => clocks.has(col) ?
  "CASE WHEN typeof("+col+")='real' THEN printf('%!.26g',"+col+") END" : col;

function matchesReadback(col, actual, expected) {
  return clocks.has(col) ?
    typeof actual === 'string' && actual.trim() !== '' && Object.is(Number(actual),expected) :
    isDeepStrictEqual(actual,expected);
}

export async function importSlice(client, bytes, expectedSha256, {beforeInsert,afterReadback}={}) {
  requireMatch(bytes.byteLength <= maxSliceBytes && /^[a-f0-9]{64}$/.test(expectedSha256) &&
    createHash('sha256').update(bytes).digest('hex') === expectedSha256, 'Source manifest digest mismatch');
  const tables = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  validateTables(tables);
  const tx = await client.transaction('write');
  let inserted = 0;
  try {
    const targets = specs.map(([name])=>name.replace('bob_', 'bob_next_'));
    const schemaQueries = ['PRAGMA foreign_keys', ...targets.map(target=>'PRAGMA table_info('+target+')'),
      'PRAGMA foreign_key_list(bob_next_operation_codes_v1)', 'PRAGMA foreign_key_list(bob_next_health_samples_v2)'];
    const meta = await tx.batch(schemaQueries);
    const schema = new Map(schemaQueries.map((sql,i)=>[sql,meta[i]]));
    const fkSetting = schema.get('PRAGMA foreign_keys');
    requireMatch(fkSetting.rows[0]?.foreign_keys===1, 'Target foreign keys are disabled');
    // The live status-v2 path shares this database. Import only into the
    // isolated native tables; never fall back to an older canonical table.
    for (const [name,cols,keys] of specs) {
      const target = name.replace('bob_', 'bob_next_');
      const {rows} = schema.get('PRAGMA table_info('+target+')');
      const actualKeys = rows.filter(r=>r.pk).sort((a,b)=>a.pk-b.pk).map(r=>r.name);
      requireMatch(isDeepStrictEqual(rows.map(r=>r.name),cols) && isDeepStrictEqual(actualKeys,keys),
        'Unexpected staging schema in '+target);
      for (const col of rows) {
        const expected = ['observed','received','at'].includes(col.name) ? 'REAL' :
          ['good','bad'].includes(col.name) ? 'INTEGER' : 'TEXT';
        requireMatch(col.type.toUpperCase()===expected && (col.notnull===1 || col.pk>0),
          'Unexpected column contract in '+target);
      }
      if (cols.includes('event_id')) {
        const fk = schema.get('PRAGMA foreign_key_list('+target+')');
        requireMatch(fk.rows.some(r=>r.from==='event_id' && r.table==='bob_next_operations_v1' &&
          r.to==='id' && r.on_delete==='CASCADE'),'Unexpected evidence reference in '+target);
      }
    }
    // One network batch for inserts and one for keyed readbacks. A write
    // transaction can otherwise expire before a modest slice reaches Turso.
    if (beforeInsert) await beforeInsert(tx);
    const inserts = [], readbacks = [], originals = [];
    for (const [name,cols,keys] of specs) {
      const target = name.replace('bob_', 'bob_next_');
      const lookup = ' FROM '+target+' WHERE '+keys.map(k=>k+'='+parameter(k)).join(' AND ');
      const insert = 'INSERT INTO '+target+'('+cols.join(',')+') SELECT '+cols.map(parameter).join(',')+
        ' WHERE NOT EXISTS (SELECT 1'+lookup+')';
      for (const row of tables[name]) {
        const key = keys.map(k=>row[cols.indexOf(k)]);
        const args = keys.map((k,i)=>bindValue(k,key[i]));
        inserts.push({sql:insert,args:[...cols.map((c,i)=>bindValue(c,row[i])),...args]});
        readbacks.push({sql:'SELECT '+cols.map(readExpression).join(',')+lookup,args});
        originals.push({name,cols,keys,row,key});
      }
    }
    if (inserts.length) {
      const changed = await tx.batch(inserts);
      inserted = changed.reduce((total,result)=>total+result.rowsAffected,0);
      const restored = await tx.batch(readbacks);
      for (const [index,{name,cols,keys,row,key}] of originals.entries()) {
        const rows = restored[index].rows;
        const fields = rows.length===1 ? cols.filter((col,i)=>!matchesReadback(col,rows[0][i],row[i])) : ['row'];
        if (fields.length) {
          const target=name.replace('bob_', 'bob_next_');
          const comparisons=cols.map(col=>col+' IS '+parameter(col)).join(',');
          const sql='SELECT '+comparisons+' FROM '+target+' WHERE '+
            keys.map(col=>col+'='+parameter(col)).join(' AND ');
          const compared=await tx.execute({sql,args:[...cols.map((c,i)=>bindValue(c,row[i])),
            ...keys.map((c,i)=>bindValue(c,key[i]))]});
          const sqlFields=compared.rows.length===1 ? cols.filter((col,i)=>compared.rows[0][i]!==1) : ['row'];
          const keyDigest=createHash('sha256').update(JSON.stringify(key)).digest('hex');
          throw new Error('Target conflict in '+name+' key-sha256='+keyDigest+' fields='+fields.join(',')+' sqlite-fields='+(sqlFields.join(',')||'none'));
        }
      }
    }
    // An extra legacy/compact row on a pre-existing original also alters reports.
    for (const [name, column, referenced] of [
      ['bob_operation_codes_v1','event_id',tables.bob_operations_v1.map(r=>r[0])],
      ['bob_health_samples_v2','event_id',tables.bob_operations_v1.map(r=>r[0])],
      ['bob_health_flags_v2','flags',[...new Set(tables.bob_health_flags_v2.map(r=>r[1]))]]
    ]) {
      if (!referenced.length) continue;
      const target = name.replace('bob_', 'bob_next_');
      const {rows} = await tx.execute({sql:'SELECT count(*) n FROM '+target+' WHERE '+column+
        ' IN (SELECT value FROM json_each(?))',args:[JSON.stringify(referenced)]});
      requireMatch(rows[0].n === tables[name].length, 'Unexpected dependent rows in '+name);
    }
    if (afterReadback) await afterReadback(tx,inserted);
    await tx.commit();
    return {inserted};
  } catch (error) {
    if (!tx.closed) await tx.rollback();
    throw error;
  } finally { tx.close(); }
}

async function readSlice(path) {
  const chunks = [];
  let size = 0;
  for await (const chunk of createReadStream(path)) {
    size += chunk.length;
    requireMatch(size <= maxSliceBytes, 'Source slice too large');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks,size);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [, , path, digest] = process.argv;
  const url = process.env.TURSO_DATABASE_URL;
  requireMatch(url && new URL(url).protocol==='libsql:' && process.env.TURSO_AUTH_TOKEN,
    'Authenticated Turso target required');
  const bytes = await readSlice(path);
  const client = createClient({url,authToken:process.env.TURSO_AUTH_TOKEN});
  try { console.log(await importSlice(client,bytes,digest)); }
  finally { client.close(); }
}
