// Real workerd R2/D1 in a disposable Wrangler --local process.
// The pinned Wrangler CLI owns Miniflare's private configuration schema.
// No account credentials, remote bindings, deployment, or persistent state.
import assert from 'node:assert/strict';
import {readFile,mkdtemp,writeFile,rm,copyFile} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawn} from 'node:child_process';
import {createServer} from 'node:net';
import {randomUUID} from 'node:crypto';
import {setTimeout as delay} from 'node:timers/promises';

assert.equal(process.env.BOB_R2_LOCAL_D1,'1','explicit local-only test gate');
assert.ok(process.env.WRANGLER_DIR,'existing pinned Wrangler required');
const dir=await mkdtemp(join(tmpdir(),'bob-r2-local-stream-'));
let child,exited=false,logs='';
try{
  const schema=await readFile(new URL('./schema.sql',import.meta.url),'utf8');
  const ddl=schema.split(/(?=^CREATE (?:TABLE|VIEW|TRIGGER) )/m)
    .filter(x=>x.startsWith('CREATE ')).map(x=>x.slice(0,x.lastIndexOf(';')+1));
  assert.equal(ddl.length,5);
  const nonce=randomUUID();
  const worker=`
import {openR2Batch} from './batch.mjs';
const ddl=${JSON.stringify(ddl)},nonce=${JSON.stringify(nonce)};
function check(ok,message){if(!ok)throw new Error(message);}
export default {async fetch(request,env){
  const path=new URL(request.url).pathname;
  if(path==='/ready')return Response.json({nonce});
  if(path!=='/test/'+nonce)return new Response('not found',{status:404});
  const db=env.R2_BUDGET,bucket=env.ARCHIVE;
  try{
    check((await db.batch(ddl.map(sql=>db.prepare(sql)))).every(x=>x.success),'schema setup');
    const now=Date.now(),date=new Date(now),start=Date.UTC(date.getUTCFullYear(),date.getUTCMonth(),1),
      end=Date.UTC(date.getUTCFullYear(),date.getUTCMonth()+1,1);
    await db.prepare('INSERT INTO bob_r2_budget_state_v1 VALUES (1,?,?,?,?,?,?,?,?,0,0,0)')
      .bind(start,end,Math.max(start,now-1000),1,1,0,0,0).run();
    async function run(mode){
      const payload=mode==='short'?[1]:mode==='long'?[1,2,3,4]:[1,2,3];
      const r=await openR2Batch({R2_BUDGET:db,ARCHIVE:bucket,
        R2_BUDGET_BATCH_ENABLED:'1',R2_PRIVATE_STANDARD_VERIFIED:'1',
        R2_D1_HEADROOM_UNTIL_MS:String(Date.now()+120000)},
        'ARCHIVE','stream-'+mode,{bytes:3,classA:1,classB:0});
      const source=new ReadableStream({start(c){c.enqueue(Uint8Array.from(payload));c.close();}});
      try{
        const saved=await r.putFixedLength(mode==='collision'?'exact':mode,source,3,
          {onlyIf:{etagDoesNotMatch:'*'}});
        return {size:saved?.size??null,status:saved===null?'exists':'stored'};
      }catch(e){return {status:'failed'};}
      finally{r.close();}
    }
    const exact=await run('exact');
    check(exact.status==='stored'&&exact.size===3,'actual fixed length put');
    const original=await bucket.get('exact');
    check(original&&String([...new Uint8Array(await original.arrayBuffer())])==='1,2,3','exact original bytes');
    const collision=await run('collision');
    check(collision.status==='exists'&&collision.size===null,'conditional collision');
    check((await run('short')).status==='failed','short stream rejected');
    check((await run('long')).status==='failed','long stream rejected');
    check(await bucket.head('short')===null&&await bucket.head('long')===null,'failed streams absent');
    const same=await bucket.get('exact');
    check(same&&same.etag===original.etag&&String([...new Uint8Array(await same.arrayBuffer())])==='1,2,3','original preserved');
    check((await db.prepare('SELECT COUNT(*) AS n FROM bob_r2_budget_reservations_v1').first()).n===4,'burned durable reservations');
    return Response.json({nonce,passed:true});
  }catch(e){return Response.json({nonce,passed:false,error:String(e)},{status:500});}
}};
`;
  await writeFile(join(dir,'worker.mjs'),worker);
  for(const name of ['batch.mjs','reserve.mjs'])
    await copyFile(new URL('./'+name,import.meta.url),join(dir,name));
  await writeFile(join(dir,'wrangler.json'),JSON.stringify({
    name:'bob-r2-stream-local-test',main:'worker.mjs',compatibility_date:'2026-07-01',
    d1_databases:[{binding:'R2_BUDGET',database_name:'bob-r2-stream-local',
      database_id:'00000000-0000-4000-8000-000000000001',remote:false}],
    r2_buckets:[{binding:'ARCHIVE',bucket_name:'bob-r2-stream-local',remote:false}],
  }));
  const server=createServer();
  await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
  const port=server.address().port;
  await new Promise((resolve,reject)=>server.close(e=>e?reject(e):resolve()));
  const env=Object.fromEntries(Object.entries(process.env).filter(([k])=>!/^CLOUDFLARE_|^CF_/.test(k)));
  env.WRANGLER_SEND_METRICS='false';
  child=spawn('wrangler',['dev','--local','--config',join(dir,'wrangler.json'),
    '--ip','127.0.0.1','--port',String(port),'--persist-to',join(dir,'data')],{
    cwd:dir,env,stdio:['ignore','pipe','pipe'],
  });
  child.once('error',e=>{exited=true;logs+=String(e);});
  child.once('exit',()=>{exited=true;});
  for(const stream of [child.stdout,child.stderr])
    stream.on('data',chunk=>{logs=(logs+String(chunk)).slice(-16000);});
  const origin='http://127.0.0.1:'+port;
  let ready=false;
  for(let i=0;i<120&&!exited;i++){
    try{
      const r=await fetch(origin+'/ready',{signal:AbortSignal.timeout(1000)});
      if(r.ok&&(await r.json()).nonce===nonce){ready=true;break;}
    }catch{}
    await delay(250);
  }
  assert.ok(ready,'local Wrangler startup: '+logs);
  const r=await fetch(origin+'/test/'+nonce,{signal:AbortSignal.timeout(30000)});
  const body=await r.json();
  assert.deepEqual(body,{nonce,passed:true},'real local R2/D1 test: '+JSON.stringify(body));
  assert.ok(r.ok);
  console.log('Actual local workerd FixedLengthStream/R2/D1 success, conditional collision, short/long body rejection and burned reservations passed.');
}finally{
  if(child&&!exited){
    child.kill('SIGTERM');
    await Promise.race([new Promise(resolve=>child.once('exit',resolve)),delay(2000)]);
    if(!exited)child.kill('SIGKILL');
  }
  await rm(dir,{recursive:true,force:true});
}
