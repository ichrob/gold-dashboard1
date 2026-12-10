// Real local SQLite; no provider, data source, network or actual account.
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import test from 'node:test';
import {classicProfiles,openClassicCampaign,commitClassicSlot,
  readClassicScheduledReceipt} from './cloudflare-ledger.mjs';

const campaign='classic-cloudflare-20261209';
const scheduledTime=1800000000;
const slot=scheduledTime/30000;

function open() {
  const db=new DatabaseSync(':memory:');
  db.exec('PRAGMA foreign_keys=ON');
  const storage={
    sql:{exec(statement,...args){
      const rows=db.prepare(statement).all(...args);
      return {toArray:()=>rows,one:()=>{
        if(rows.length!==1)throw Error('not exactly one row');
        return rows[0];
      }};
    }},
    transactionSync(fn){
      db.exec('BEGIN IMMEDIATE');
      try{const result=fn();db.exec('COMMIT');return result;}
      catch(error){db.exec('ROLLBACK');throw error;}
    }
  };
  openClassicCampaign(storage,campaign,scheduledTime,
    Object.fromEntries(classicProfiles.map(p=>[p,scheduledTime+86400000])));
  return {db,storage};
}

const event=(s=slot,t=scheduledTime,previousSlot=null,inputSha='a'.repeat(64))=>
  ({campaign,slot:s,scheduledTime:t,previousSlot,inputSha});
function debit(exec,p,before){
  exec('UPDATE bob_paper_'+p+'_control SET payload=? WHERE id=1',
    JSON.stringify({...before,cash:before.cash-1}));
}
function receipts(db){return db.prepare('SELECT slot FROM receipts ORDER BY slot').all().map(r=>r.slot);}
function originalDebits(db){
  return classicProfiles.map(p=>JSON.parse(db.prepare('SELECT payload FROM bob_paper_'+p+'_control WHERE id=1').get().payload))
    .map(p=>p.initialCapital-p.cash);
}

test('same provider minute, different original snapshots: one atomic booking and original receipt',()=>{
  const {db,storage}=open();
  try{
    assert.equal(readClassicScheduledReceipt(storage,scheduledTime),null);
    const first=commitClassicSlot(storage,event(),debit,()=>true);
    assert.equal(first.status,'booked');
    assert.equal(first.slot,slot);
    const never=()=>assert.fail('a retry must not debit any account');
    const second=commitClassicSlot(storage,event(slot+1,scheduledTime,slot,'b'.repeat(64)),never,()=>false);
    assert.deepEqual(second,{...first,status:'duplicate'});
    assert.deepEqual(readClassicScheduledReceipt(storage,scheduledTime),second);
    assert.deepEqual(receipts(db),[slot]);
    assert.deepEqual(originalDebits(db),Array(8).fill(1));
    assert.equal(commitClassicSlot(storage,event(slot+2,scheduledTime+60000,slot,'c'.repeat(64)),debit,()=>true).status,'booked');
    assert.deepEqual(receipts(db),[slot,slot+2]);
    assert.deepEqual(originalDebits(db),Array(8).fill(2));
  }finally{db.close();}
});

test('rollback permits one later valid attempt but never a second debit',()=>{
  const {db,storage}=open();
  try{
    assert.throws(()=>commitClassicSlot(storage,event(),debit,()=>false),/expired/);
    assert.equal(readClassicScheduledReceipt(storage,scheduledTime),null);
    assert.deepEqual(receipts(db),[]);
    assert.deepEqual(originalDebits(db),Array(8).fill(0));
    const first=commitClassicSlot(storage,event(slot+1),debit,()=>true);
    assert.equal(first.slot,slot+1);
    assert.throws(()=>commitClassicSlot(storage,event(slot+2),debit,()=>true),/scheduler slot/);
    assert.throws(()=>commitClassicSlot(storage,event(slot+1,scheduledTime+1),debit,()=>true),/scheduler slot/);
    assert.deepEqual(commitClassicSlot(storage,event(),()=>assert.fail('duplicate debit'),()=>true),
      {...first,status:'duplicate'});
    assert.deepEqual(receipts(db),[slot+1]);
  }finally{db.close();}
});

import {originalClassicEnds} from './classic-clock.mjs';
test('original research deadlines follow actual opening, including the four Swiss closure days',()=>{
  for (const [dec,jan] of [[9,11],[10,12],[11,13],[14,14],[15,15]]) {
    const e=originalClassicEnds(Date.UTC(2026,11,dec,7,0,30));
    assert.deepEqual(Object.keys(e).sort(),[...classicProfiles].sort());
    for (const id of classicProfiles.slice(0,4))assert.equal(e[id],Date.UTC(2027,0,jan,15));
    for (const id of classicProfiles.slice(4))assert.equal(e[id],Date.UTC(2026,11,15,15));
  }
  for(const bad of [Date.UTC(2026,11,12,8),Date.UTC(2026,11,15,15),Date.UTC(2026,11,10,5),NaN])
    assert.throws(()=>originalClassicEnds(bad));
});
