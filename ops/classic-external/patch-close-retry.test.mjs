import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {patchCloseRetry} from './patch-close-retry.mjs';

const sample=`export function retryDelay(minute, now) {
  const target=Math.max(now+6000,minute+36000);
  return Number.isSafeInteger(now)&&now>=minute&&target<=minute+45000?target-now:null;
}
let aligned=false,parallelRetry=false;
const delay=retryDelay(scheduledTime,clock());
parallelRetry=['market-code-spot-timeout'].includes(e?.message);`;
const original=process.env.BOB_OFFLINE_LEDGER ? readFileSync(process.env.BOB_OFFLINE_LEDGER,'utf8') : sample;
const patched=patchCloseRetry(original);
const delay=runInNewContext(patched.slice(patched.indexOf('export function retryDelay')).split('\n}')[0].replace('export ','')+'\n}\nretryDelay');
const close=Date.parse('2026-12-11T13:30:00Z');

test('only a delayed closed history at the boundary uses second 42',()=>{
  for(const t of [close,close+1800000]){
    assert.equal(delay(t,t+21000,true),21000);
    assert.equal(delay(t,t+21000,false),15000);
    assert.equal(delay(t+60000,t+81000,true),15000);
    assert.equal(delay(t,t+39000,true),6000);
    assert.equal(delay(t,t+39001,true),null);
    assert.equal(delay(t,t-1,true),null);
    assert.equal(delay(t,NaN,true),null);
  }
});
test('source guard refuses stale, repeated and ambiguous patches',()=>{
  for(const raw of ['',patched,original+original])assert.throws(()=>patchCloseRetry(raw),/unexpected retry source/);
  assert.match(patched,/staleClose=e\?\.message==='market-code-classic-history-stale'/);
  assert.ok(patched.includes('const delay=retryDelay(scheduledTime,clock(),staleClose);'));
});
