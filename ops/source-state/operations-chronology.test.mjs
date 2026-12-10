import assert from 'node:assert/strict';
import {test} from 'node:test';
import {DatabaseSync} from 'node:sqlite';
import {operationChronology} from './worker.mjs';
const archiveSql='SELECT id,received,event FROM bob_operations_v1 WHERE (received,id)>(?,?) AND received<min(?,unixepoch()-604800) ORDER BY received,id LIMIT 128';
const recentSql="SELECT id,stage,received,json_extract(event,'$.payload.outcome') outcome FROM bob_operations_v1 ORDER BY received DESC,id DESC LIMIT 64";
for(const stages of [[],['health'],['health','transport','push-delivery'],['','future','health','healthy','q','push-delivery','t','transport','zzz','Ä']]){
  test('chronology matches original across pages and tied timestamps: '+stages.length,()=>{
    const db=new DatabaseSync(':memory:');
    try {
      db.exec('CREATE TABLE bob_operations_v1(id TEXT PRIMARY KEY,stage TEXT NOT NULL,received REAL NOT NULL,event TEXT NOT NULL); CREATE INDEX bob_operations_sample ON bob_operations_v1(stage,received DESC)');
      const clock=Math.floor(Date.now()/1000);
      const put=db.prepare('INSERT INTO bob_operations_v1 VALUES(?,?,?,?)');
      if(stages.length) for(let i=0;i<580;i++) put.run(i.toString(16).padStart(32,'0'),stages[i%stages.length],i<570?1000+Math.floor(i/31)*0.5:clock,JSON.stringify({payload:{outcome:i}}));
      const wrap={prepare(sql){const q=db.prepare(sql);return {all:()=>q.all(),bind:(...v)=>({all:()=>q.all(...v)})}}};
      assert.deepEqual(operationChronology(wrap,false).all(),db.prepare(recentSql).all());
      let at=0,id='',seen=new Set();
      for(let n=0;n<7;n++){
        const args=[at,id,clock-604800], rows=operationChronology(wrap,true,args).all();
        assert.deepEqual(rows,db.prepare(archiveSql).all(...args));
        if(!rows.length)break;
        for(const r of rows){assert.ok(!seen.has(r.id));seen.add(r.id);}
        ({received:at,id}=rows.at(-1));
      }
      assert.equal(seen.size,stages.length?570:0);
    }finally{db.close()}
  });
}
