// Lossless staging views of the original D1 representation. Shared originals
// remain in their verified native table. No existing representation is mutated.
import {readFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
const digest=x=>createHash('sha256').update(x).digest('hex');
const check=(value,message)=>{if (!value) throw new Error(message);};
const schema=await readFile(new URL('./journal-source-projection.sql',import.meta.url),'utf8');
export async function ensureProjection(client) {
  await client.batch(schema.split(';').map(sql=>sql.trim()).filter(Boolean),'write');
}

async function transaction(client,fn) {
  const tx=await client.transaction('write');
  try {
    check((await tx.execute('PRAGMA foreign_keys')).rows[0].foreign_keys===1,'Foreign keys disabled');
    const result=await fn(tx);await tx.commit();return result;
  } catch(error) {if(!tx.closed)await tx.rollback();throw error;}
  finally {tx.close();}
}
const list=(sql,rows)=>rows.map(args=>({sql,args}));
async function requireRows(tx,checks) {
  if(!checks.length)return;
  const result=await tx.batch(checks);
  check(result.every(r=>r.rows.length===1),'Source or target field conflict');
}
async function insert(tx,statements) {
  if(!statements.length)return 0;
  return (await tx.batch(statements)).reduce((n,r)=>n+r.rowsAffected,0);
}
const clock=n=>n.toPrecision(17);
const memberTable='bob_next_d1_ordinals_v1';
function members(rows,receipt,table=memberTable,id='event_id') {
  const args=rows.map(([ordinal,key])=>[ordinal,key,receipt]);
  return {
    writes:list('INSERT INTO '+table+'(ordinal,'+id+',receipt) VALUES(?,?,?) ON CONFLICT DO NOTHING',args),
    reads:list('SELECT 1 FROM '+table+' WHERE ordinal=? AND '+id+'=? AND receipt=?',args)
  };
}

export async function historyPacket(client,window,packet) {
  const t=JSON.parse(packet.bytes);
  const ops=t.bob_operations_v1,code=t.bob_operation_codes_v1,flags=t.bob_health_flags_v2,samples=t.bob_health_samples_v2;
  const m=members(ops.map(([id])=>[window.ordinals.get(id),id]),window.sha256);
  const codeArgs=code.map(([c,at,id,g,b])=>[c,clock(at),id,g,b]);
  const sources=[
    ...list('SELECT 1 FROM bob_next_operations_v1 WHERE id=? AND stage=? AND observed IS CAST(? AS REAL) AND received IS CAST(? AS REAL) AND event=?',
      ops.map(([id,stage,at,received,event])=>[id,stage,clock(at),clock(received),event])),
    ...list('SELECT 1 FROM bob_next_health_samples_v2 WHERE flags=? AND observed IS CAST(? AS REAL) AND event_id=?',
      samples.map(([f,at,id])=>[f,clock(at),id])),
    ...list('SELECT 1 FROM bob_next_health_flags_v2 WHERE code=? AND flags=? AND good=? AND bad=?',flags)];
  return transaction(client,async tx=>{
    await requireRows(tx,sources);
    const changed=await insert(tx,[
      ...m.writes,
      ...list('INSERT INTO bob_next_d1_legacy_v1 VALUES(?,CAST(? AS REAL),?,?,?) ON CONFLICT DO NOTHING',codeArgs),
      ...list('INSERT INTO bob_next_d1_compact_members_v1 VALUES(?) ON CONFLICT DO NOTHING',samples.map(r=>[r[2]]))
    ]);
    await requireRows(tx,[...m.reads,
      ...list('SELECT 1 FROM bob_next_d1_legacy_v1 WHERE code=? AND observed IS CAST(? AS REAL) AND event_id=? AND good=? AND bad=?',codeArgs),
      ...list('SELECT 1 FROM bob_next_d1_compact_members_v1 WHERE event_id=?',samples.map(r=>[r[2]]))]);
    const ids=JSON.stringify(ops.map(r=>r[0]));
    for(const [table,count] of [['bob_next_d1_legacy_v1',code.length],['bob_next_d1_compact_members_v1',samples.length]]) {
      const result=await tx.execute({sql:'SELECT count(*) n FROM '+table+' WHERE event_id IN (SELECT value FROM json_each(?))',args:[ids]});
      check(result.rows[0].n===count,'Unexpected canonical evidence');
    }
    return changed;
  });
}

export async function dictionaryPacket(client,receipt,rows) {
  const args=rows.map(r=>[receipt,...r]);
  return transaction(client,async tx=>{
    const changed=await insert(tx,list('INSERT INTO bob_next_d1_dictionary_v1 VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING',args));
    await requireRows(tx,list('SELECT 1 FROM bob_next_d1_dictionary_v1 WHERE receipt=? AND code=? AND flags=? AND good=? AND bad=?',args));
    const n=(await tx.execute({sql:'SELECT count(*) n FROM bob_next_d1_dictionary_v1 WHERE receipt=?',args:[receipt]})).rows[0].n;
    check(n===rows.length,'Dictionary snapshot differs');return changed;
  });
}

export async function repairMembers(client,window,rows) {
  const m=members(rows.map(([id])=>[window.ordinals.get(id),id]),window.sha256,'bob_next_d1_repair_ordinals_v1','repair_id');
  return transaction(client,async tx=>{
    const n=await insert(tx,m.writes);await requireRows(tx,m.reads);return n;
  });
}

// Bind compact ordinal/ID witnesses to the pin, source range and packet hash
// already committed by the verified operations import. No event data is recopied.
export async function readMembershipReceipts(client,windows) {
  check(Array.isArray(windows)&&windows.length>0&&windows.length<=64,'Invalid membership bundle');
  const valid=[];
  for(const w of windows) {
    check(/^[a-f0-9]{64}$/.test(w.receipt)&&Array.isArray(w.pairs)&&w.pairs.length>0&&w.pairs.length<=452,'Invalid membership proof');
    const saved=(await client.execute({sql:'SELECT manifest,complete FROM bob_next_journal_slices_v1 WHERE digest=?',args:[w.receipt]})).rows[0];
    check(saved?.complete===1 && digest(saved.manifest)===w.receipt,'Unverified target receipt');
    const m=JSON.parse(saved.manifest);
    check(m.stream==='operations'&&m.last-m.first+1===w.pairs.length&&w.pairs.every((r,i)=>
      Array.isArray(r)&&r.length===2&&r[0]===m.first+i&&typeof r[1]==='string'),'Mismatched ordinal range');
    let offset=0;
    for(const packet of m.packets) {
      const block=w.pairs.slice(offset,offset+packet.ordinalCount);
      check(digest(JSON.stringify(block))===packet.ordinalIdSha256,'Ordinal/ID digest differs');
      offset+=packet.ordinalCount;
    }
    check(offset===w.pairs.length,'Incomplete membership proof');valid.push(w);
  }
  return valid;
}

export async function applyMemberships(client,windows) {
  const valid=await readMembershipReceipts(client,windows);
  await ensureProjection(client);
  const report=[];
  for(const w of valid) {
    const write=()=>transaction(client,async tx=>{
      const encoded=JSON.stringify(w.pairs);
      const inserted=await tx.execute({sql:`INSERT INTO bob_next_d1_ordinals_v1(ordinal,event_id,receipt)
        SELECT value->>0,value->>1,? FROM json_each(?) WHERE true ON CONFLICT DO NOTHING`,args:[w.receipt,encoded]});
      const compared=await tx.execute({sql:`SELECT count(*) n FROM json_each(?) p JOIN bob_next_d1_ordinals_v1 m
        ON m.ordinal=p.value->>0 AND m.event_id=p.value->>1 AND m.receipt=?`,args:[encoded,w.receipt]});
      check(compared.rows[0].n===w.pairs.length,'Membership conflict');return inserted.rowsAffected;
    });
    const inserted=await write();check(await write()===0,'Membership retry changed target');
    report.push({receipt:w.receipt,count:w.pairs.length,inserted,retryInserted:0});
  }
  return report;
}
