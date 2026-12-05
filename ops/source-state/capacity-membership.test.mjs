import assert from 'node:assert/strict';
import test from 'node:test';
import {DatabaseSync} from 'node:sqlite';
import worker from './worker.mjs';

test('capacity membership matches existing bounded list and does not mutate history', async t => {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  db.exec('CREATE TABLE bob_capacity_v1(slot INTEGER PRIMARY KEY, packed TEXT NOT NULL)');
  const insert=db.prepare('INSERT INTO bob_capacity_v1 VALUES (?,?)');
  let writes=0;
  const session={prepare:sql=>({
    all:()=>({results:db.prepare(sql).all()}),
    bind:(...args)=>({first:()=>db.prepare(sql).get(...args),run:()=>{writes++; throw Error('unexpected mutation');}})
  })};
  const env={DB:{withSession:()=>session},WRITE_TOKEN:'test',SCANNER_STATISTICS_TOKEN:'health'};
  async function call(data,token='test'){
    const body=JSON.stringify(data);
    return worker.fetch(new Request('https://test.invalid/v1/capacity',{
      method:'POST',headers:{Authorization:'Bearer '+token,'Content-Length':String(Buffer.byteLength(body))},body
    }),env,{});
  }
  for(const count of [0,1,12,335,336,337,700]){
    db.exec('DELETE FROM bob_capacity_v1');
    for(let i=1;i<=count;i++) insert.run(i*3600,'packed');
    const oldList=await (await call({op:'slots'})).json();
    for(const slot of [1800,3600,7200,Math.max(1,count-335)*3600,
      Math.max(1,count-336)*3600,Math.max(1,count-1)*3600,
      Math.max(1,count)*3600,(count+1)*3600,(count+1)*3600+1800]){
      const result=await call({op:'contains',slot});
      assert.equal(result.status,200);
      assert.equal(await result.json(),oldList.includes(slot));
    }
    assert.equal(db.prepare('SELECT count(*) AS n FROM bob_capacity_v1').get().n,count);
  }
  for(const slot of [null,-1800,0,1801,'3600',1.5,Number.MAX_SAFE_INTEGER+1]){
    assert.equal((await call({op:'contains',slot})).status,400);
  }
  assert.equal((await call({op:'contains',slot:3600},'health')).status,403);
  assert.equal(writes,0);
});
