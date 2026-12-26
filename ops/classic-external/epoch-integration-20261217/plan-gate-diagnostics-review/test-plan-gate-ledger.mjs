import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const src=readFileSync('review/model-price-ledger.mjs','utf8');
const helper=src.slice(src.indexOf('function safePlanGateDetails('),src.indexOf('\nfunction init(storage)'));
const safe = new Function(helper+'\nreturn safePlanGateDetails')();
const ps=['a','b','c','d','e','f','g','h'];
const base={state:{accounts:Object.fromEntries(ps.map(p=>[p,{reason:'gate-invalid-plan',status:'waiting',position:null}]))},events:Object.fromEntries(ps.map(p=>[p,[]]))};
const good={...base,planGateDetails:{a:'plan-missing',b:'plan-unit',c:'plan-order'}};
assert.deepEqual(safe(good,ps),good.planGateDetails);
const checks=[undefined,null,[],{}, 'plan-order', {x:'plan-unit'}, {a:'some-private-text'}, {a:1},{a:'plan-unit',b:false}, JSON.parse('{"__proto__":"plan-unit"}')];
for(const x of checks) assert.equal(safe({...base,planGateDetails:x},ps),undefined);
for(const mutate of [o=>o.state.accounts.a.status='model-position',o=>o.state.accounts.a.position={},o=>o.state.accounts.a.reason='other',o=>o.events.a.push({kind:'model-entry'}),o=>delete o.events.a]){
 const o=structuredClone(good);mutate(o);assert.equal(safe(o,ps),undefined);
}
assert.equal(src.match(/INSERT INTO mp_receipts/g).length,1);
assert.equal(src.match(/INSERT INTO mp_events/g).length,1);
assert.equal(src.match(/INSERT INTO mp_state/g).length,1);
console.log('16/16 receipt metadata validation cases passed; original SQL commit statements unchanged');
