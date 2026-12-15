// Actual workerd FixedLengthStream and ephemeral local R2/D1. No remote API.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
assert.equal(process.env.BOB_R2_LOCAL_D1,'1');
assert.ok(process.env.WRANGLER_DIR);
const require=createRequire(join(process.env.WRANGLER_DIR,'package.json'));
const {Miniflare}=require('miniflare');
const root=fileURLToPath(new URL('.',import.meta.url));
const worker=`
import {openR2Batch} from './batch.mjs';
export default {async fetch(request,env){
  const mode=new URL(request.url).pathname.slice(1);
  const payload=mode==='short'?[1]:mode==='long'?[1,2,3,4]:[1,2,3];
  const r=await openR2Batch({...env,R2_D1_HEADROOM_UNTIL_MS:String(Date.now()+120000)},
    'ARCHIVE','stream-'+mode,{bytes:3,classA:1,classB:0});
  const source=new ReadableStream({start(c){c.enqueue(Uint8Array.from(payload));c.close();}});
  try{
    const saved=await r.putFixedLength(mode==='collision'?'exact':mode,source,3,
      {onlyIf:{etagDoesNotMatch:'*'}});
    return Response.json({size:saved?.size??null,status:saved===null?'exists':'stored'});
  }catch(e){return Response.json({status:'failed'});}
  finally{r.close();}
}};
`;
const mf=new Miniflare({
  modulesRoot:root,modules:[
    {type:'ESModule',path:join(root,'worker-stream-test.mjs'),contents:worker},
    ...await Promise.all(['batch.mjs','reserve.mjs'].map(async name=>({
      type:'ESModule',path:join(root,name),contents:await readFile(join(root,name),'utf8'),
    }))),
  ],
  compatibilityDate:'2026-07-01',
  d1Databases:{R2_BUDGET:'00000000-0000-4000-8000-000000000001'},
  r2Buckets:{ARCHIVE:'local-stream-test'},
  bindings:{R2_BUDGET_BATCH_ENABLED:'1',R2_PRIVATE_STANDARD_VERIFIED:'1'},
  d1Persist:false,r2Persist:false,
});
try{
  const db=await mf.getD1Database('R2_BUDGET');
  const bucket=await mf.getR2Bucket('ARCHIVE');
  const schema=await readFile(new URL('./schema.sql',import.meta.url),'utf8');
  const ddl=schema.split(/(?=^CREATE (?:TABLE|VIEW|TRIGGER) )/m)
    .filter(x=>x.startsWith('CREATE ')).map(x=>x.slice(0,x.lastIndexOf(';')+1));
  assert.equal(ddl.length,5);
  assert.ok((await db.batch(ddl.map(sql=>db.prepare(sql)))).every(x=>x.success));
  const now=Date.now(),date=new Date(now),start=Date.UTC(date.getUTCFullYear(),date.getUTCMonth(),1),
    end=Date.UTC(date.getUTCFullYear(),date.getUTCMonth()+1,1);
  await db.prepare('INSERT INTO bob_r2_budget_state_v1 VALUES (1,?,?,?,?,?,?,?,?,0,0,0)')
    .bind(start,end,Math.max(start,now-1000),1,1,0,0,0).run();
  const run=async mode=>(await mf.dispatchFetch('http://localhost/'+mode)).json();
  assert.deepEqual(await run('exact'),{size:3,status:'stored'});
  const original=await bucket.get('exact');
  assert.deepEqual([...new Uint8Array(await original.arrayBuffer())],[1,2,3]);
  assert.deepEqual(await run('collision'),{size:null,status:'exists'});
  assert.deepEqual(await run('short'),{status:'failed'});
  assert.deepEqual(await run('long'),{status:'failed'});
  assert.equal(await bucket.head('short'),null);
  assert.equal(await bucket.head('long'),null);
  assert.equal((await bucket.head('exact')).etag,original.etag);
  assert.equal((await db.prepare('SELECT COUNT(*) AS n FROM bob_r2_budget_reservations_v1').first()).n,4);
  console.log('Actual local workerd FixedLengthStream/R2/D1 success, conditional collision, short/long body rejection and burned reservations passed.');
}finally{await mf.dispose();}
