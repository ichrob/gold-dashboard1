import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import worker from './worker.mjs';

test('replay, correction, removal, late retry and last published report',async()=>{
    const db=new DatabaseSync(':memory:');
    db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
    const env={ACCESS:'test',DB:{withSession:()=>({prepare:sql=>({first:()=>db.prepare(sql).get(),bind:(...v)=>({
        run:()=>db.prepare(sql).run(...v),all:()=>({results:db.prepare(sql).all(...v)})})})})}};
    const request=async(path,data)=> (await worker.fetch(new Request('https://example.invalid'+path,{
        headers:{Authorization:'Bearer test'},method:data?'POST':'GET',body:data?JSON.stringify(data):undefined}),env)).json();
    const open=Date.parse('2026-11-27T07:00:00Z'),day='2026-11-27',at=open+90000;
    const window={at,days:[{day,open,close:open+14*3600000}],firstSlot:open};
    const row=['o',open,1,day,1,open-100,0,null,0,0];
    const later=['o',open+30000,2,day,1,open,0,null,0,0];
    const trial=['t',open,3,day,0,null,1,open-4000000,0,0];
    await request('/sync',[row,later,trial]);await request('/sync',[row,later]);
    let r=await request('/calculate',window);
    assert.equal(r.rows[0].valid,2);assert.equal(r.rows[0].observed,2);
    assert.equal(r.rows[0].coveragePct,66.67);assert.equal(r.rows[0].missingOutcomes,1);
    await request('/publish',r);
    const deleted=['o',open+30000,5,null,0,null,0,null,0,0];
    await request('/sync',[[...row.slice(0,2),4,day,0,null,0,null,0,0],deleted]);
    await request('/sync',[later,row]);
    assert.deepEqual(await request('/latest'),r);
    r=await request('/calculate',window);
    assert.equal(r.rows[0].observed,1);assert.equal(r.rows[0].valid,0);
    assert.equal(r.rows[0].lastValidSourceAt,null);assert.equal(r.rows[0].lastSlot,open);
    db.close();
});
