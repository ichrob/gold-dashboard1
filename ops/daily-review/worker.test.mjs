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

for (const flag of [undefined, 'false', '1', 'true']) {
    test(`publish retention flag=${flag}`,async()=>{
        const db=new DatabaseSync(':memory:');
        try {
            db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
            const at=Date.parse('2026-12-01T10:00:00Z');
            const cutoff=at-14*86400000;
            const insert=db.prepare('INSERT INTO bob_weekly_inputs_v1(kind,slot,rev) VALUES(?,?,?)');
            insert.run('o',cutoff-1,1);
            insert.run('t',cutoff,1);
            insert.run('o',cutoff+1,1);
            let deletes=0;
            const env={ACCESS:'test',WEEKLY_RETENTION_ENABLED:flag,DB:{withSession:()=>({prepare:sql=>{
                if (/^DELETE\b/.test(sql)) deletes++;
                return {first:()=>db.prepare(sql).get(),bind:(...v)=>({run:()=>db.prepare(sql).run(...v)})};
            }})}};
            const payload={at,rows:[{day:'2026-12-01',observed:1}]};
            const res=await worker.fetch(new Request('https://example.invalid/publish',{method:'POST',headers:{Authorization:'Bearer test'},body:JSON.stringify(payload)}),env);
            assert.equal(res.status,200);assert.deepEqual(await res.json(),{ok:true});
            const latest=await worker.fetch(new Request('https://example.invalid/latest',{headers:{Authorization:'Bearer test'}}),env);
            assert.deepEqual(await latest.json(),payload);
            assert.equal(deletes,flag==='true'?1:0);
            assert.equal(db.prepare('SELECT count(*) n FROM bob_weekly_inputs_v1').get().n,flag==='true'?2:3);
            assert.equal(db.prepare('SELECT count(*) n FROM bob_weekly_inputs_v1 WHERE slot>=?').get(cutoff).n,2);
        } finally {db.close();}
    });
}


test('publish skips byte-identical retries but preserves same-time corrections',async()=>{
    const db=new DatabaseSync(':memory:');
    try {
        db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
        const changes=[];
        const env={ACCESS:'test',DB:{withSession:()=>({prepare:sql=>({
            first:()=>db.prepare(sql).get(),
            bind:(...args)=>({run:()=>{
                const result=db.prepare(sql).run(...args);
                if(sql.startsWith('INSERT INTO bob_weekly_result_v1')) changes.push(Number(result.changes));
                return result;
            }})
        })})}};
        const at=Date.parse('2026-12-01T10:00:00Z');
        const original={at,rows:[{day:'2026-12-01',observed:1}]};
        const correction={at,rows:[{day:'2026-12-01',observed:2}]};
        const stale={at:at-1,rows:[{day:'2026-12-01',observed:3}]};
        const later={...correction,at:at+1};
        const input=[original,original,correction,correction,stale,later];
        const expected=[original,original,correction,correction,correction,later];
        for(let i=0;i<input.length;i++){
            const res=await worker.fetch(new Request('https://example.invalid/publish',{
                method:'POST',headers:{Authorization:'Bearer test'},body:JSON.stringify(input[i])
            }),env);
            assert.equal(res.status,200);assert.deepEqual(await res.json(),{ok:true});
            const latest=await worker.fetch(new Request('https://example.invalid/latest',{
                headers:{Authorization:'Bearer test'}
            }),env);
            assert.deepEqual(await latest.json(),expected[i]);
            const stored=db.prepare('SELECT at,payload FROM bob_weekly_result_v1 WHERE id=1').get();
            assert.equal(stored.at,expected[i].at);
            assert.equal(stored.payload,JSON.stringify(expected[i]));
        }
        assert.deepEqual(changes,[1,0,1,0,0,1]);
    } finally {db.close();}
});
