'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const listeners={},writes=[];
let skips=0,opens=0;
const self={location:{origin:'https://bob.example'},addEventListener:(name,fn)=>listeners[name]=fn,
 skipWaiting:()=>skips++,registration:{getNotifications:async()=>[]}};
const cache={put:async(...args)=>writes.push(args),match:async()=>null,keys:async()=>[]};
vm.runInNewContext(fs.readFileSync('sw.js','utf8'),{
 self,caches:{open:async()=>{opens++;return cache;}},Response,Date,URL,
 fetch:()=>{throw Error('Message must not make a network request in this fixture');}});
async function message(origin,type){let work;listeners.message({origin,data:{type,general:true,trade:true},waitUntil:p=>work=p});await work;}
(async()=>{
 for(const origin of [undefined,'','null','https://evil.example','https://bob.example.evil.test','http://bob.example']){
  await message(origin,'BOB_SKIP_WAITING');await message(origin,'BOB_PUSH_PREFERENCES');
 }
 assert.equal(skips,0);assert.equal(opens,0);assert.equal(writes.length,0);
 await message('https://bob.example','BOB_SKIP_WAITING');assert.equal(skips,1);
 await message('https://bob.example','BOB_PUSH_PREFERENCES');
 const stored=await writes.find(x=>x[0]==='/__bob_push_preferences__')[1].json();
 assert.equal(stored.general,true);assert.equal(stored.trade,true);
 console.log('Worker rejects missing, opaque and foreign message origins before any side effects');
})().catch(error=>{console.error(error);process.exitCode=1;});
