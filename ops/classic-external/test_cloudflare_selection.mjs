// Run against the exact statically built module, using an isolated workerd.
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';

const root = fileURLToPath(new URL('../../', import.meta.url));
const require = createRequire(new URL('../../paper_selection.js', import.meta.url));
const runtimeRequire = process.env.BOB_CF_TEST_MODULES
  ? createRequire(resolve(process.env.BOB_CF_TEST_MODULES, 'package.json'))
  : require;
const {Miniflare} = runtimeRequire('miniflare');
const original = require('./paper_selection.js');
const calls = [];
const originalEvaluate = original.evaluate;
const normalized = value => JSON.parse(JSON.stringify(value));
try {
  // Reuse the existing positive, negative, ranking and risk fixtures.
  original.evaluate = (input, now) => {
    const result = originalEvaluate(input, now);
    calls.push({input: normalized(input), now, expected: normalized(result)});
    return result;
  };
  require('./test_paper_selection_quotes.js');
} finally {
  original.evaluate = originalEvaluate;
}
assert.ok(calls.length >= 6);
const source = await readFile(process.argv[2], 'utf8');
const runtime = new Miniflare({
  modules: true, compatibilityDate: '2026-07-01', outboundService: () => { throw Error('Unexpected network request'); },
  script: source + `
    export default {async fetch(request) {
      const {kind,input,now} = await request.json();
      return Response.json(kind === 'profiles' ? selectProfiles(input) : evaluate(input, now));
    }};
  `,
});
async function run(kind,input,now) {
  const response = await runtime.dispatchFetch('https://unit.test', {
    method:'POST',body:JSON.stringify({kind,input,now})
  });
  if (!response.ok) throw Error('Local Worker failed: ' + response.status + ' ' + await response.text());
  return response.json();
}
try {
  for (const {input, now, expected} of calls) {
    assert.deepEqual(await run('evaluate',input,now),expected);
  }
  const {input,now} = calls[0];
  const profiles = ['trend800nov','normal1000nov','ema3000nov','noema5000nov',
    'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
  for (const source of [null,'two-candle-5m-paper-v1']) {
    const markets = Object.fromEntries(profiles.map(p => [p,{...input.market}]));
    if(source) markets.early5m1000nov.paperEntrySource=source;
    const packet={...input,now,markets};
    const expected=JSON.parse(execFileSync(process.execPath,['ops/classic-repeat/select-profiles.cjs'],
      {cwd:root,input:JSON.stringify(packet),encoding:'utf8'}));
    const actual=await run('profiles',packet);
    assert.deepEqual(Object.keys(actual),profiles);
    assert.deepEqual(actual,expected);
    assert.ok(actual.trend800nov.choices.some(p=>p.paperOnly));
    if(!source) assert.deepEqual(actual.early5m1000nov.choices,[]);
  }
  console.log(`workerd matched ${calls.length} original evaluation cases and 2 × 8 profile selections`);
} finally {
  await runtime.dispose();
}
