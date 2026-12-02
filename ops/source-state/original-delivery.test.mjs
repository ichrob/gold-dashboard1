import assert from 'node:assert/strict';
import test from 'node:test';
import worker from './worker.mjs';

test('late source correction, retry, readback and concurrent writes retain original receipts', async () => {
  const objects = new Map();
  let puts = 0;
  const bucket = {
    async get(key) { return objects.get(key) ?? null; },
    async put(key, data, {onlyIf}) {
      const old = objects.get(key);
      if (onlyIf.etagDoesNotMatch === '*' ? old : old?.etag !== onlyIf.etagMatches) return null;
      const object = {size:data.length, etag:String(++puts), async json() {return JSON.parse(data);}};
      objects.set(key,object);
      return object;
    }
  };
  const env = {WRITE_TOKEN:'test', CANDLE_ARCHIVE:bucket};
  const t = Date.UTC(2026,0,1), base = {source_key:'xaus/1h',open_time:t,fingerprint:'a'.repeat(64),
    recorded_at:'2026-01-02T07:00:00.000321Z',
    payload:{openTime:t,open:5,close:6,high:7,low:4,isOpen:false,providerIsOpen:false,
      source:'XAUS · datierte XAU/USD-Historie',instrument:'XAU/USD'}};
  const send = async (rows,token='test') => {
    const body=JSON.stringify(rows);
    return worker.fetch(new Request('https://example.invalid/v1/candle-originals/xaus/1h',{
      method:'POST',body,headers:{Authorization:'Bearer '+token,'Content-Length':String(Buffer.byteLength(body))}
    }),env,{});
  };
  assert.equal((await send([base],'wrong')).status,403);
  assert.equal((await send([{...base,source_key:'biquote/1h'}])).status,400);
  const second={...base,fingerprint:'b'.repeat(64),payload:{...base.payload,close:6.5}};
  const responses=await Promise.all([send([base]),send([second])]);
  for(const r of responses) assert.equal(r.status,200);
  assert.equal((await objects.values().next().value.json()).length,2);
  const previous=puts;
  assert.deepEqual(await (await send([base])).json(),[[t,base.fingerprint,base.recorded_at]]);
  assert.equal(puts,previous);
  await assert.rejects(send([{...base,recorded_at:'2026-01-02T07:01:00.000321Z'}]),/Conflicting/);
});
