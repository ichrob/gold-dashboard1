import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {readFile,mkdtemp,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createClient} from '@libsql/client';
import {importSlice} from './native-import.mjs';
import {session} from './staging.mjs';
import worker from '../worker.mjs';

test('native closed slice preserves six tables, immutable clocks, dependency coverage and atomic retries', async t=>{
  const dir = await mkdtemp(join(tmpdir(),'bob-journal-'));
  const client = createClient({url:'file:'+join(dir,'target.db')});
  t.after(async()=>{client.close();await rm(dir,{recursive:true,force:true});});
  for (const schema of ['operations-schema','ledger-schema'])
    await client.executeMultiple((await readFile(new URL('../'+schema+'.sql',import.meta.url),'utf8')).replaceAll('bob_','bob_next_'));
  await client.executeMultiple(await readFile(new URL('./native-journal-staging.sql',import.meta.url),'utf8'));
  assert.equal((await client.execute('SELECT count(*) n FROM bob_next_operations_archive_cursor_v1')).rows[0].n,0);
  const received = Date.now()/1000;
  const event = id=>JSON.stringify({id,at:17.2,stage:'health',payload:{evidenceVersion:2,goodCodes:['job']}});
  const flags = '[["job",1,0]]';
  const source = {
    bob_operations_v1:['a','b'].map(id=>[id,'health',17.2,received,event(id)]),
    bob_operation_codes_v1:[['job',17.2,'a',1,0]],
    bob_health_flags_v2:[['job',flags,1,0]],
    bob_health_samples_v2:[[flags,17.2,'b']],
    bob_repairs_v1:[['rep','detected','job',19.7,21.2]],
    bob_status_views_v1:[['health','default',23.1,'{"ok":true}']]
  };
  function packet(value) {
    const bytes=Buffer.from(JSON.stringify(value));
    return [bytes,createHash('sha256').update(bytes).digest('hex')];
  }
  assert.deepEqual(await importSlice(client,...packet(source)),{inserted:7});
  assert.deepEqual(await importSlice(client,...packet(source)),{inserted:0});
  assert.deepEqual(Array.from((await client.execute('SELECT observed,received,event FROM bob_next_operations_v1 WHERE id=\'a\'')).rows[0]),
    [17.2,received,event('a')]);
  const body = JSON.stringify({op:'report',repairs:[{code:'job',after:0}]});
  const request = new Request('https://example.invalid/v1/operations',{method:'POST',body,
    headers:{Authorization:'Bearer t','Content-Length':String(Buffer.byteLength(body))}});
  const response = await worker.fetch(request,{WRITE_TOKEN:'t',DB:{withSession:()=>session(client,true)}},{});
  const report = await response.json();
  assert.deepEqual(report.events.map(e=>e.id),['b','a']);
  assert.deepEqual(report.totals,[{good:2,bad:0,first:17.2,last:17.2}]);
  const [original,digest] = packet(source);
  await assert.rejects(importSlice(client,Buffer.concat([original,Buffer.from(' ')]),digest),/digest mismatch/);
  for (const [missing,error] of [['bob_health_flags_v2',/Missing dictionary/],
    ['bob_operation_codes_v1',/Missing or altered/],['bob_operations_v1',/Orphan/]]) {
    await assert.rejects(importSlice(client,...packet({...source,[missing]:[]})),error);
  }
  const conflict = structuredClone(source);
  conflict.bob_repairs_v1.unshift(['new','detected','job',30,31]);
  conflict.bob_status_views_v1[0][3]='{"ok":false}';
  await assert.rejects(importSlice(client,...packet(conflict)),/Target conflict/);
  assert.equal((await client.execute('SELECT count(*) n FROM bob_next_repairs_v1')).rows[0].n,1);
  await client.execute("INSERT INTO bob_next_operation_codes_v1 VALUES ('extra',17.2,'b',1,0)");
  await assert.rejects(importSlice(client,...packet(source)),/Unexpected dependent/);
  await client.execute('ALTER TABLE bob_next_status_views_v1 RENAME COLUMN payload TO wrong_payload');
  await assert.rejects(importSlice(client,...packet(source)),/Unexpected staging schema/);
});
