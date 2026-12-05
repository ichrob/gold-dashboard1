import assert from 'node:assert/strict';
import test from 'node:test';
import {DatabaseSync} from 'node:sqlite';
import {saveCandleMemo} from './worker.mjs';

test('exact candle memo replay is a no-op without changing revision or repair semantics', async t => {
  const old=new DatabaseSync(':memory:'), current=new DatabaseSync(':memory:');
  t.after(()=>{old.close();current.close()});
  for(const db of [old,current]) db.exec('CREATE TABLE bob_candle_window_memo_v1(source_key TEXT PRIMARY KEY,revision INTEGER NOT NULL,payload TEXT NOT NULL)');
  const legacy=old.prepare(`INSERT INTO bob_candle_window_memo_v1(source_key,revision,payload)
    VALUES(?,?,?) ON CONFLICT(source_key) DO UPDATE SET revision=excluded.revision,payload=excluded.payload
    WHERE excluded.revision>=bob_candle_window_memo_v1.revision`);
  const api={prepare:sql=>({bind:(...args)=>({run:()=>current.prepare(sql).run(...args)})})};
  const original='{"openTime":1,"close":2000}';
  const corrected='{"openTime":1,"close":2001}';
  const next='{"openTime":2,"close":2002}';
  const operations=[
    ['biquote/1m',1,[original]],
    ['biquote/1m',1,[original]], // repeat
    ['biquote/1m',1,[corrected]], // same-revision repair
    ['biquote/1m',1,[corrected]], // repeat
    ['biquote/1m',2,[corrected,next]], // new revision
    ['biquote/1m',1,[original]], // stale revision
    ['xaus/1m',1,[original]], // independent series
    ['biquote/1m',2,[corrected,next]], // repeat after interleave
    ['xaus/1m',2,[original]], // greater revision even with same payload
    ['xaus/1m',2,[original]], // repeat
  ];
  let oldWrites=0,newWrites=0;
  for(const [key,revision,rows] of operations){
    oldWrites+=Number(legacy.run(key,revision,JSON.stringify(rows)).changes);
    newWrites+=Number((await saveCandleMemo(api,key,revision,rows)).changes);
    const read=db=>db.prepare('SELECT source_key,revision,payload FROM bob_candle_window_memo_v1 ORDER BY source_key').all();
    assert.deepEqual(read(current),read(old));
  }
  assert.equal(oldWrites,9);
  assert.equal(newWrites,5);
});
