import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import worker from './worker.mjs';

test('private archive accepts only authenticated immutable content and verifies its hash', async () => {
  const objects = new Map();
  const env = {WRITE_TOKEN:'test', CANDLE_ARCHIVE:{
    put(key, data, options) {
      assert.deepEqual(options.onlyIf,{etagDoesNotMatch:'*'});
      if (!objects.has(key)) objects.set(key,data);
    },
    get(key) {return objects.has(key) ? {body:objects.get(key)} : null;}
  }};
  const bytes = new TextEncoder().encode('example');
  const hex = createHash('sha256').update(bytes).digest('hex');
  const url = 'https://worker.test/v1/candle-archive/pages/'+hex;
  async function call(method, body, token='test') {
    const headers = {Authorization:'Bearer '+token};
    if (body) headers['Content-Length']=String(body.length);
    return worker.fetch(new Request(url,{method,headers,body}),env);
  }
  assert.equal((await call('PUT',bytes,'other')).status,403);
  assert.equal((await call('GET')).status,404);
  assert.equal((await call('PUT',new Uint8Array([1]))).status,400);
  for(let n=0;n<2;n++) assert.equal((await call('PUT',bytes)).status,204);
  assert.equal(objects.size,1);
  assert.equal(await (await call('GET')).text(),'example');
  assert.equal((await call('DELETE')).status,405);
});
