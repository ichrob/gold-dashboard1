import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {createClient} from '@libsql/client';
import {sourceQuery,prepareWindow,applyWindow} from './journal-continuation.mjs';

const root='c7df9479d74515ece22627afff50414238fde88d15922002fd475ba763e0bf25';
const hash=s=>createHash('sha256').update(s).digest('hex');
const operation=n=>({t:0,n,a:'e'+n,b:'transport',c:'1.25',d:'2.25',
  e:JSON.stringify({id:'e'+n,stage:'transport',at:1.25})});
const status=(at,payload)=>({t:5,n:null,a:'same',b:'key',c:String(at),d:payload,e:null});
async function window(stream,first,last,previous,rows,alter={}) {
  const raw=Buffer.from(JSON.stringify(rows));
  return prepareWindow({stream,first,last,previous,sqlSha256:hash(await sourceQuery(stream,first,last)),
    sourceVersion:'v-12',sourceSha256:hash(raw),sourceBytes:raw.length,...alter},raw);
}

test('bounded native chains preserve ordinals, receipts, repairs and immutable status snapshots',async t=>{
  const dir=await mkdtemp(join(tmpdir(),'journal-follow-'));
  const db=createClient({url:'file:'+join(dir,'test.db')});
  t.after(async()=>{db.close();await rm(dir,{recursive:true,force:true});});
  for(const file of ['operations','ledger','status']) {
    const schema=await readFile(new URL('../'+file+'-schema.sql',import.meta.url),'utf8');
    await db.executeMultiple(schema);
    await db.executeMultiple(schema.replaceAll('bob_','bob_next_'));
  }
  await db.executeMultiple("INSERT INTO bob_operations_v1(rowid,id,stage,observed,received,event) VALUES(7152,'e7152','transport',1.25,2.25,'{\"id\":\"e7152\",\"stage\":\"transport\",\"at\":1.25}'); INSERT INTO bob_repairs_v1 VALUES ('r','repair','code',1.25,2.25); INSERT INTO bob_status_views_v1 VALUES('same','key',1.25,'original');");
  for(const [stream,first] of [['operations',7152],['repairs',1],['status',1]]) {
    const sql=await sourceQuery(stream,first,first);
    const rows=JSON.parse((await db.execute(sql)).rows[0].journal_source_json);
    assert.equal(rows.length,1);
    const w=await window(stream,first,first,root,rows);
    const firstPass=await applyWindow(db,w);
    assert.equal(firstPass[0].inserted,1);assert.equal(firstPass[0].retryInserted,0);
    assert.equal((await applyWindow(db,w))[0].inserted,0);
    const saved=(await db.execute({sql:'select manifest,verification,complete from bob_next_journal_slices_v1 where digest=?',args:[w.sha256]})).rows[0];
    assert.equal(saved.complete,1);
    assert.equal(JSON.parse(saved.verification)[0].inserted,1);
    assert.equal(JSON.parse(saved.manifest).sourceVersion,'v-12');
    if(stream==='operations') {
      assert.equal(w.manifest.packets[0].ordinalIdSha256,hash(JSON.stringify([[7152,'e7152']])));
      for(const [next,previous] of [[7154,w.sha256],[7153,root],[7152,w.sha256]]) {
        const bad=await window(stream,next,next,previous,[operation(next)]);
        await assert.rejects(applyWindow(db,bad),/predecessor/);
      }
      await assert.rejects(window(stream,7152,7153,root,[operation(7152)]),/ordinals/);
      await assert.rejects(window(stream,7152,7152,root,[operation(7152),status(1,'x')]),/Mixed/);
      await assert.rejects(window(stream,7152,7152,root,[operation(7152)],{sourceBytes:0}),/receipt/);
      const next=await window(stream,7153,7153,w.sha256,[operation(7153)]);
      assert.equal((await applyWindow(db,next))[0].inserted,1);
    } else if(stream==='status') {
      const newer=await window(stream,2,2,w.sha256,[status(2,'updated')]);
      await applyWindow(db,newer);
      const versions=(await db.execute('SELECT payload FROM bob_next_journal_status_snapshots_v1 ORDER BY at')).rows;
      assert.deepEqual(versions.map(r=>r.payload),['original','updated']);
      assert.equal((await db.execute('SELECT count(*) n FROM bob_next_status_views_v1')).rows[0].n,0);
    } else {
      const conflict=await window(stream,2,2,w.sha256,[{...rows[0],n:2,c:'changed'}]);
      await assert.rejects(applyWindow(db,conflict),/Target conflict/);
      const after=await window(stream,3,3,conflict.sha256,[{...rows[0],n:3,a:'r3'}]);
      await assert.rejects(applyWindow(db,after),/predecessor/);
    }
  }
});
