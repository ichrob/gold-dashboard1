import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {createHash} from 'node:crypto';
import {modelPriceTick} from './patched.mjs';
const sha=x=>createHash('sha256').update(x).digest('hex');
const minute=Date.UTC(2026,11,16,7),now=minute+20000,day=86400000;
Date.now=()=>now;
const ids=["trend800nov","normal1000nov","ema3000nov","noema5000nov","trend1000dec","normal1000dec","early1000dec","early5m1000nov"],caps=[800,1000,3000,5000,1000,1000,1000,1000];
const initial={campaign:"classic-model-price-20261210",version:"intrinsic-paper-v1",modelOnly:true,realOrders:false,startAt:minute-6*day,lastMinute:minute-60000,accounts:Object.fromEntries(ids.map((p,i)=>[p,{profile:p,initialCapital:caps[i],cash:caps[i],equity:caps[i],realized:0,fees:0,entries:0,exits:0,unknown:0,position:null,status:i<4?"waiting":"completed",endAt:i<4?minute+20*day:minute-day}]))};
const db=new DatabaseSync(':memory:');
const storage={sql:{exec(q,...p){const stmt=db.prepare(q);return {toArray:()=>stmt.columns().length?stmt.all(...p):(stmt.run(...p),[])};}},transactionSync(fn){db.exec('BEGIN');try{let x=fn();db.exec('COMMIT');return x;}catch(e){db.exec('ROLLBACK');throw e;}}};
// Durable Object statement writes execute immediately; SELECTs supply a cursor.
storage.sql.exec=(q,...p)=>{const st=db.prepare(q);const rows=st.columns().length?st.all(...p):(st.run(...p),[]);return {toArray:()=>rows};};
db.exec('CREATE TABLE mp_state(id INTEGER PRIMARY KEY,minute INTEGER NOT NULL,sha TEXT NOT NULL,payload TEXT NOT NULL); CREATE TABLE mp_receipts(minute INTEGER PRIMARY KEY,sha TEXT NOT NULL,prior_sha TEXT,receipt TEXT NOT NULL); CREATE TABLE mp_terms(id INTEGER PRIMARY KEY,payload TEXT NOT NULL);');
const original=JSON.stringify(initial),prior=sha(original);
db.prepare('INSERT INTO mp_state VALUES(1,?,?,?)').run(initial.lastMinute,prior,original);
db.prepare('INSERT INTO mp_receipts VALUES(?,?,?,?)').run(initial.lastMinute,prior,null,JSON.stringify({checked:8,receiptSha:prior,priorSha:null}));
const key='a'.repeat(64),terms={DE0000000000:{dummy:true}},date='2026-12-16';
db.prepare('INSERT INTO mp_terms VALUES(1,?)').run(JSON.stringify({day:date,listDigest:key,terms}));
const env={CLASSIC_MODEL_MODE:'1',CLASSIC_RESEARCH_INPUT:{fetch:async()=>Response.json({scope:'model-price-terms-v1',status:'list-ready',modelOnly:true,executable:false,realOrders:false,day:date,listDigest:key})}};
const fx={source:'BiQuote EUR/USD',at:now-1000,rate:0.93};
const options={clock:()=>now,fx:async()=>fx,market:async()=>({now,classicMarket:{dataAt:fx.at,price:3700},modelFxAt:fx.at,spots:{},source:'https://biquote.io/api/XAUUSD'}),sleep:async()=>{}};
let calls=0;
const compute=async({state,ends,scheduledTime,sample})=>{
 calls++; assert.equal(state.lastMinute,initial.lastMinute);
 assert.ok(ids.every(p=>state.accounts[p].endAt===ends[p]));
 assert.equal(ends[ids[4]],minute+30*day);
 const result=structuredClone(state);
 for(const p of ids){const a=result.accounts[p];a.checkedAt=sample.now;a.lastGoldAt=fx.at;a.status=a.endAt>now?'waiting':'completed';}
 result.lastMinute=scheduledTime;
 return {campaign:initial.campaign,version:initial.version,modelOnly:true,realOrders:false,checked:8,goldAt:fx.at,fxAt:fx.at,priceCount:1,state:result,events:Object.fromEntries(ids.map(p=>[p,[]]))};
};
const rejected=await modelPriceTick(storage,env,minute,async()=>{throw Error('synthetic failure');},options); // intentional compute failure, no commit
assert.equal(rejected.status,503);
assert.equal(db.prepare('SELECT sha FROM mp_state').get().sha,prior);
const success=await modelPriceTick(storage,env,minute,compute,options);assert.equal(success.status,200);
const receipt=await success.json();assert.equal(receipt.status,'model-checked');assert.equal(receipt.deadlineExtensions.length,4);assert.equal(receipt.priorSha,prior);
const saved=db.prepare('SELECT * FROM mp_state').get();assert.equal(saved.sha,sha(saved.payload));assert.equal(saved.sha,receipt.receiptSha);
const state=JSON.parse(saved.payload);assert.ok(ids.every(p=>state.accounts[p].status==='waiting'&&state.accounts[p].cash===initial.accounts[p].cash));
assert.equal(db.prepare('SELECT COUNT(*) AS n FROM mp_events').get().n,0);assert.equal(db.prepare('SELECT COUNT(*) AS n FROM mp_receipts').get().n,2);
const before=calls;const duplicate=await modelPriceTick(storage,env,minute,compute,options);assert.equal((await duplicate.json()).status,'model-duplicate');assert.equal(calls,before);assert.equal(db.prepare('SELECT COUNT(*) AS n FROM mp_receipts').get().n,2);
console.log('actual patched writer + isolated SQLite: reject, atomic extension receipt, balance/chain, retry passed');
