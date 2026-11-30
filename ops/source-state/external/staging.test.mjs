import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createClient} from '@libsql/client';
import {session} from './staging.mjs';
import worker from '../worker.mjs';

test('libSQL preserves immutable health evidence, status freshness and atomic writes', async () => {
  const client = createClient({url:'file::memory:'});
  try {
    for (const schema of ['operations-schema','ledger-schema','status-schema'])
      await client.executeMultiple(await readFile(new URL('../'+schema+'.sql',import.meta.url),'utf8'));
    const db = session(client);
    const env = {DB:{withSession:()=>db},WRITE_TOKEN:'test'};
    async function call(path, data) {
      const body = JSON.stringify(data);
      const response = await worker.fetch(new Request('https://example.invalid/v1/'+path, {
        method:'POST', body, headers:{Authorization:'Bearer test','Content-Length':String(Buffer.byteLength(body))}
      }), env, {});
      assert.equal(response.status, 200);
      return response.json();
    }
    const at = Date.now()/1000;
    const event = {id:'1'.repeat(32), traceId:'2'.repeat(32), stage:'health', at,
      payload:{evidenceVersion:2,goodCodes:['job'],badCodes:[]}};
    await call('operations',{op:'put',event});
    await call('operations',{op:'put',event:{...event,payload:{badCodes:['job']}}});
    const report = await call('operations',{op:'report',repairs:[{code:'job',after:at-1}]});
    assert.equal(report.events.length,1);
    assert.deepEqual(report.totals,[{good:1,bad:0,first:at,last:at}]);
    const row = {name:'storage-health',key:'default',at,report:{status:'ok'}};
    await call('status-views',{op:'save',...row});
    const read = await call('status-views',{op:'read',views:[{...row,since:at-1}]});
    assert.deepEqual(read['storage-health'].report,row.report);
    await assert.rejects(db.batch([db.prepare('DELETE FROM bob_status_views_v1'),
      db.prepare('INSERT INTO no_such_table VALUES(1)')]));
    assert.equal((await db.prepare('SELECT count(*) n FROM bob_status_views_v1').first()).n,1);
  } finally {
    client.close();
  }
});
