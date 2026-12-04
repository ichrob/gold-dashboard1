import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createClient} from '@libsql/client';
import {sourceSql,prepare,inspectTransport} from './journal-delta.mjs';
import {importSlice} from './native-import.mjs';

test('one closed six-table interval round-trips the exact payload, dates and references',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'bob-journal-delta-'));
  const db=createClient({url:'file:'+join(dir,'closed.db')});
  t.after(async()=>{db.close();await rm(dir,{recursive:true,force:true});});
  for (const file of ['operations','ledger','status']) {
    const sql=await readFile(new URL('../'+file+'-schema.sql',import.meta.url),'utf8');
    await db.executeMultiple(sql);
    await db.executeMultiple(sql.replaceAll('bob_','bob_next_'));
  }
  const pattern=JSON.stringify([['q',1,0]]);
  await db.execute({sql:'INSERT INTO bob_health_flags_v2 VALUES (?,?,1,0)',args:['q',pattern]});
  const statements=[];
  for (let n=6700;n<=7151;n++) {
    const at=1700000000.1234567+n;
    const id='id-'+n;
    const event=JSON.stringify({id,stage:'health',at,payload:{goodCodes:['q'],evidenceVersion:2}});
    statements.push({sql:'INSERT INTO bob_operations_v1(rowid,id,stage,observed,received,event) VALUES (?,?,?,?,?,?)',args:[n,id,'health',at,at,event]});
    if (n%2===0) statements.push({sql:'INSERT INTO bob_health_samples_v2 VALUES (?,?,?)',args:[pattern,at,id]});
    else statements.push({sql:'INSERT INTO bob_operation_codes_v1 VALUES (?,?,?,1,0)',args:['q',at,id]});
  }
  await db.batch(statements);
  await db.executeMultiple("INSERT INTO bob_repairs_v1 VALUES ('a','k','c',1,1),('future','k','c',2,2000000000); INSERT INTO bob_status_views_v1 VALUES ('n','k',1,'{}'),('z','k',2000000000,'{}');");
  const result=await db.execute(sourceSql);
  const rows=JSON.parse(result.rows[0].journal_source_json);
  const transport=await inspectTransport(db,rows);
  assert.equal(transport.existing,0);
  assert.deepEqual(transport.numericBindEqualsSource,[true,true]);
  assert.deepEqual(transport.textEcho,[true,true,true]);
  const all=prepare(rows);
  assert.equal(all.receipt.counts.bob_operations_v1,452);
  assert.equal(all.receipt.counts.bob_repairs_v1,1);
  assert.equal(all.receipt.counts.bob_status_views_v1,1);
  assert.equal(all.sha256,prepare(rows).sha256);
  assert.throws(()=>prepare(rows.slice(1)),/Incomplete source interval/);
  assert.ok(all.packages.length>1);
  let inserted=0;
  for (const {bytes,sha256} of all.packages) {
    inserted+=(await importSlice(db,bytes,sha256)).inserted;
    assert.equal((await importSlice(db,bytes,sha256)).inserted,0);
  }
  assert.equal(inserted,907);
  assert.deepEqual((await inspectTransport(db,rows)).existingFieldsMatch,[true,true,true,true,true]);
  await db.execute("UPDATE bob_next_operations_v1 SET received=0 WHERE id='id-6700'");
  await assert.rejects(importSlice(db,all.packages[0].bytes,all.packages[0].sha256),/fields=received sqlite-fields=received/);
  await db.execute({sql:'INSERT INTO bob_health_flags_v2 VALUES (?,?,0,0)',args:['extra',pattern]});
  const changed=JSON.parse((await db.execute(sourceSql)).rows[0].journal_source_json);
  assert.throws(()=>prepare(changed),/Incomplete flags dictionary/);
});
