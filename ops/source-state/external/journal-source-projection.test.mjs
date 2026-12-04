import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,rm,readFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {createClient} from '@libsql/client';
import {sourceQuery,prepareWindow,applyWindow} from './journal-continuation.mjs';
import {applyMemberships} from './journal-source-projection.mjs';

const root='c7df9479d74515ece22627afff50414238fde88d15922002fd475ba763e0bf25';
const hash=x=>createHash('sha256').update(x).digest('hex');
async function window(stream,first,last,rows,previous=root){
 const raw=Buffer.from(JSON.stringify(rows));
 return prepareWindow({stream,first,last,previous,sqlSha256:hash(await sourceQuery(stream,first,last)),sourceSha256:hash(raw),sourceBytes:raw.length,sourceVersion:'fixed'},raw);
}

test('canonical D1 views preserve missing ordinals, original legacy and snapshot-specific evidence',async t=>{
 const path=await mkdtemp(join(tmpdir(),'journal-projection-')),db=createClient({url:'file:'+join(path,'target.db')});
 t.after(async()=>{db.close();await rm(path,{recursive:true,force:true});});
 for(const n of ['operations','ledger','status'])await db.executeMultiple((await readFile(new URL('../'+n+'-schema.sql',import.meta.url),'utf8')).replaceAll('bob_','bob_next_'));
 const pattern='[["x",1,0]]',stage='health',event=id=>JSON.stringify({id,stage,at:1.25,payload:{goodCodes:['x'],evidenceVersion:2}});
 for(const id of ['a','extra'])await db.execute({sql:'INSERT INTO bob_next_operations_v1 VALUES(?,?,1.25,2.25,?)',args:[id,stage,event(id)]});
 await db.execute({sql:'INSERT INTO bob_next_health_flags_v2 VALUES(?,?,1,0)',args:['x',pattern]});
 await db.execute({sql:'INSERT INTO bob_next_health_samples_v2 VALUES(?,1.25,?)',args:[pattern,'a']});
 const oldRows=[{t:0,n:2,a:'a',b:stage,c:'1.25',d:'2.25',e:event('a')},{t:1,n:null,a:'x',b:'1.25',c:'a',d:1,e:0}];
 const old=await window('history',1,2,oldRows);
 const writes=await applyWindow(db,old);
 assert.equal(writes[0].inserted,2);assert.equal((await applyWindow(db,old))[0].inserted,0);
 const count=async table=>(await db.execute('SELECT count(*) n FROM '+table)).rows[0].n;
 assert.equal(await count('bob_d1_operations_v1'),1);assert.equal(await count('bob_next_operations_v1'),2);
 assert.equal(await count('bob_d1_health_samples_v2'),0);assert.equal(await count('bob_next_health_samples_v2'),1);
 assert.equal(await count('bob_d1_operation_codes_v1'),1);assert.equal(await count('bob_next_operation_codes_v1'),0);
 const latest=await window('operations',7152,7152,[{...oldRows[0],n:7152,a:'fresh',e:event('fresh')},
   {t:2,n:null,a:'x',b:pattern,c:1,d:0,e:null},{t:3,n:null,a:pattern,b:'1.25',c:'fresh',d:null,e:null}]);
 await applyWindow(db,latest);
 const proof=[{receipt:latest.sha256,pairs:[[7152,'fresh']]}];
 await assert.rejects(applyMemberships(db,[{receipt:latest.sha256,pairs:[[7152,'extra']]}]),/digest differs/);
 assert.equal((await applyMemberships(db,proof))[0].inserted,1);
 assert.equal(await count('bob_d1_operations_v1'),2);assert.equal(await count('bob_d1_health_samples_v2'),1);
 const dict=await window('dictionary',1,1,[{t:2,n:null,a:'x',b:pattern,c:1,d:0,e:null}]);
 await applyWindow(db,dict);assert.equal(await count('bob_d1_health_flags_v2'),1);
 const repair=await window('repairs',1,1,[{t:4,n:1,a:'r',b:'kind',c:'x',d:'1.25',e:'2.25'}]);
 await applyWindow(db,repair);assert.equal(await count('bob_d1_repairs_v1'),1);
 const status=await window('status',1,1,[{t:5,n:null,a:'n',b:'k',c:'1.25',d:'{}',e:null}]);
 await applyWindow(db,status);assert.equal(await count('bob_d1_status_views_v1'),1);
 const bad=await window('history',3,3,[{...oldRows[0],n:3,d:'2.5'},oldRows[1]],old.sha256);
 await assert.rejects(applyWindow(db,bad),/field conflict/);
 assert.equal(await count('bob_d1_operations_v1'),2);
});
