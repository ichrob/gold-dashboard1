import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import {test} from 'node:test';
import {memberIds} from './research-input.mjs';
import {modelTermsResponse,selectModelOwnerList} from './model-terms-route.mjs';
const A='DE000FB14450',B='DE000FB08XE9',C='DE000FH1BRU3';
const hour=3600000;
const monday=Date.parse('2026-12-14T08:00:00+01:00'),tuesday=monday+24*hour;
const digest=s=>createHash('sha256').update(s).digest('hex');
const iso=t=>new Date(t).toISOString();
const packet=(upload,ids=[A,B],matched=ids,batch='a',received=upload+60000)=>JSON.stringify({
  scope:'unverified-app-observations-not-market-inputs',tradeApproved:false,realOrders:false,
  originalList:{batchId:batch.repeat(32),uploadedAt:iso(upload)},receivedAt:iso(received),isins:ids,
  results:matched.map(isin=>({isin,matchedCurrentList:true,observation:{fields:{KO:9999,Geld:9999,Brief:9999}}})),
});
function setup(){
  const sql=new DatabaseSync(':memory:');
  sql.exec('CREATE TABLE bob_handset_runs_v1(digest TEXT PRIMARY KEY,payload TEXT NOT NULL)');
  sql.exec(readFileSync(new URL('./model-owner-list-index.sql',import.meta.url),'utf8'));
  return {
    put(payload,hash=digest(payload)){sql.prepare('INSERT INTO bob_handset_runs_v1 VALUES(?,?)').run(hash,payload);return hash;},
    db:{prepare(q){
      const query=sql.prepare(q);
      const bound=(...v)=>({all:async()=>({results:query.all(...v)}),first:async()=>query.get(...v)});
      return {...bound(),bind:bound};
    }},
  };
}
const read=()=>{throw Error('no independent report in selector test')};
test('yesterday, several days and weeks old: unchanged universe and original date',async()=>{
  const {db,put}=setup(),receipt=put(packet(monday));
  for(const now of [monday+hour,tuesday,tuesday+48*hour,tuesday+60*24*hour]){
    const r=await modelTermsResponse(db,read,false,now);
    assert.equal(r.status,'list-ready');assert.deepEqual(r.members,[A,B]);
    assert.equal(r.sourceReceipt,receipt);assert.equal(r.listUploadedAt,iso(monday));
    assert.equal(r.carriedList,now!==monday+hour);assert.equal(r.realOrders,false);
    assert.equal(r.terms,undefined);
  }
});
test('new import switches automatically only when complete; old receipt cannot roll it back',async()=>{
  const {db,put}=setup();put(packet(monday));
  const now=tuesday+hour;const old=await selectModelOwnerList(db,now);
  put(packet(tuesday,[B,C],[C],'b'));
  assert.equal((await selectModelOwnerList(db,now+100)).list.key,old.list.key);
  put(packet(tuesday,[C],[C],'b',tuesday+90000));
  assert.equal((await selectModelOwnerList(db,now+200)).list.key,old.list.key);
  const newest=put(packet(tuesday,[B,C],[B,C],'b',tuesday+180000));
  assert.equal((await selectModelOwnerList(db,now+300)).row.digest,newest);
  put(packet(monday,[A],[A],'a',tuesday+180000));
  assert.deepEqual((await selectModelOwnerList(db,now+400)).list.ids,[B,C]);
});
test('targeted rereads do not shrink the active list or reset its identity',async()=>{
  const {db,put}=setup();const full=put(packet(monday));
  for(let i=0;i<40;i++)put(packet(monday,[A],[A],'a',monday+90000+i));
  assert.equal((await selectModelOwnerList(db,tuesday)).row.digest,full);
});
test('no synthesis across incomplete receipts, bad hashes, future clocks or stale reread promotion',async()=>{
  const {db,put}=setup();const older=put(packet(monday-72*hour));
  put('invalid JSON');
  put(packet(monday,[A,B],[A],'b'));put(packet(monday,[A,B],[B],'b',monday+180000));
  put(packet(tuesday,[A],[A],'d',tuesday+16*hour));
  put(packet(tuesday-1,[C],[C],'f',tuesday+2),'0'.repeat(64));
  put(packet(tuesday+hour,[C],[C],'e'));
  assert.equal((await selectModelOwnerList(db,tuesday+10000)).row.digest,older);
});
test('list-only exception does not relax the normal handset read',async()=>{
  const p=packet(monday),row={payload:p,digest:digest(p)};
  assert.deepEqual(await memberIds(row,tuesday),[]);
  assert.deepEqual(await memberIds(row,tuesday,{listOnly:true}),[A,B]);
});
test('old handset KO and bid/ask cannot replace fresh independent terms',async()=>{
  const {db,put}=setup();
  const now=Date.now();put(packet(now-48*hour));
  const fake=async (row,market,provider,n,clock,rd,only,option)=>{
    assert.deepEqual(await memberIds(row,n,option),[A,B]);
    assert.equal(await market(),null); // No extra spot read.
    return {items:[{isin:A,state:'missing-current-gold-or-fx',researchTerms:{
      contractClockVersion:2,checked:now-24*hour,validBefore:null,ko:9999,strike:9999,ratio:1,
    }}]};
  };
  const r=await modelTermsResponse(db,read,true,now,fake);
  assert.equal(r.status,'no-eligible-terms');
  assert.deepEqual(r.terms,{});
});
test('revalidated terms bind to the selected list; mid-refresh import cancels old result',async()=>{
  const {db,put}=setup();const now=Date.now();put(packet(now-48*hour));
  const current={contractClockVersion:2,checked:now,validBefore:null,ko:2000,strike:2000,ratio:.1};
  const item=(isin,t)=>({isin,state:'missing-current-gold-or-fx',researchTerms:t});
  const fresh=await modelTermsResponse(db,read,true,now,async()=>({items:[item(A,current),item(C,current)]}));
  assert.equal(fresh.status,'terms-ready');assert.deepEqual(Object.keys(fresh.terms),[A]);
  const changed=await modelTermsResponse(db,read,true,now,async()=>{
    put(packet(now-240000,[B,C],[B,C],'b'));
    return {items:[item(A,current)]};
  });
  assert.equal(changed.status,'list-changed');assert.equal(changed.terms,undefined);
});
