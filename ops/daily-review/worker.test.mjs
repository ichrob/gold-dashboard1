import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import worker, {upsert,sameDayUpdate,latestSyncRows} from './worker.mjs';

test('replay, correction, removal, late retry and last published report',async()=>{
    const db=new DatabaseSync(':memory:');
    db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
    const env={ACCESS:'test',DB:{withSession:()=>({prepare:sql=>({first:()=>db.prepare(sql).get(),bind:(...v)=>({
        run:()=>db.prepare(sql).run(...v),all:()=>({results:db.prepare(sql).all(...v)})})}),
        batch:async statements=>{db.exec('BEGIN');try{const result=statements.map(s=>s.run());db.exec('COMMIT');return result;}catch(err){db.exec('ROLLBACK');throw err;}}})}};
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


test('same-day update does not rewrite the day index and preserves revision fences',()=>{
    const db=new DatabaseSync(':memory:');
    try {
        db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
        const indexRoot=db.prepare("SELECT rootpage FROM sqlite_master WHERE name='bob_weekly_inputs_day_v1'").get().rootpage;
        const indexCursors=(sql)=> {
            const plan=db.prepare('EXPLAIN '+sql).all('[]');
            const cursors=plan.filter(op=>op.opcode==='OpenWrite'&&op.p2===indexRoot).map(op=>op.p1);
            return plan.filter(op=>['IdxInsert','IdxDelete','Delete','Insert'].includes(op.opcode)&&cursors.includes(op.p1));
        };
        assert.ok(indexCursors(upsert).length>0);
        assert.deepEqual(indexCursors(sameDayUpdate),[]);
        const a=['t',10,1,'2026-12-15',0,null,1,100,0,0];
        const newer=[...a];newer[2]=3;
        const stale=[...a];stale[2]=2;stale[9]=1;
        const first=db.prepare(upsert).run(JSON.stringify([a]));
        const update=db.prepare(sameDayUpdate).run(JSON.stringify([newer]));
        assert.equal(Number(first.changes),1);assert.equal(Number(update.changes),1);
        assert.equal(Number(db.prepare(upsert).run(JSON.stringify([newer,stale])).changes),0);
        assert.equal(db.prepare('SELECT rev FROM bob_weekly_inputs_v1').get().rev,3);
        assert.equal(db.prepare('SELECT sign FROM bob_weekly_inputs_v1').get().sign,0);
    }finally{db.close();}
});

test('atomic two-statement sync matches original for duplicates, stale revisions, day moves, tombstones, and random batches',()=>{
    const before=new DatabaseSync(':memory:'),after=new DatabaseSync(':memory:');
    const schema=readFileSync(new URL('./schema.sql',import.meta.url),'utf8');
    before.exec(schema);after.exec(schema);
    let seed=2314;
    const rnd=n=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return (seed>>>8)%n;};
    function check(rows) {
        before.prepare(upsert).run(JSON.stringify(rows));
        const batch=JSON.stringify(latestSyncRows(rows));
        after.exec('BEGIN');try{
            after.prepare(sameDayUpdate).run(batch);after.prepare(upsert).run(batch);after.exec('COMMIT');
        }catch(err){after.exec('ROLLBACK');throw err;}
        const state='SELECT * FROM bob_weekly_inputs_v1 ORDER BY kind,slot';
        assert.deepEqual(after.prepare(state).all(),before.prepare(state).all());
    }
    try {
        const row=(rev,day,sign)=>['t',1,rev,day,0,null,1,1,1,sign];
        check([row(1,'2026-12-15',1)]);
        check([row(2,'2026-12-15',0),row(3,'2026-12-16',-1),row(3,'2026-12-15',1)]);
        check([row(4,null,0),row(3,'2026-12-15',-1)]);
        check([row(5,null,0),row(4,'2026-12-16',1)]);
        check([row(6,'2026-12-15',1),row(7,null,0)]);
        for(let i=0;i<300;i++){
            const rows=Array.from({length:1+rnd(35)},()=>[
                rnd(2)?'o':'t',rnd(25),rnd(60),[null,'2026-12-15','2026-12-16'][rnd(3)],
                rnd(2),rnd(3)?rnd(1000):null,rnd(2),rnd(3)?rnd(1000):null,rnd(2),rnd(3)-1
            ]);
            check(rows);
        }
    }finally{before.close();after.close();}
});

test('sync rollback when the second statement fails, no false success ACK',async()=>{
    const db=new DatabaseSync(':memory:');
    try{
        db.exec(readFileSync(new URL('./schema.sql',import.meta.url),'utf8'));
        const a=['t',1,1,'2026-12-15',0,null,1,100,0,0];
        db.prepare(upsert).run(JSON.stringify([a]));
        const b=[...a];b[2]=2;
        let calls=0;
        const env={ACCESS:'test',DB:{withSession:()=>({
            prepare:sql=>({bind:(...args)=>({run:()=>{calls++;if(calls===2)throw Error('simulated SQL failure');return db.prepare(sql).run(...args);}})}),
            batch:async statements=>{db.exec('BEGIN');try{const result=statements.map(s=>s.run());db.exec('COMMIT');return result;}catch(err){db.exec('ROLLBACK');throw err;}}
        })}};
        await assert.rejects(worker.fetch(new Request('https://example.invalid/sync',{method:'POST',headers:{Authorization:'Bearer test'},body:JSON.stringify([b])}),env),/simulated SQL failure/);
        assert.equal(calls,2);
        assert.equal(db.prepare('SELECT rev FROM bob_weekly_inputs_v1').get().rev,1);
    }finally{db.close();}
});
