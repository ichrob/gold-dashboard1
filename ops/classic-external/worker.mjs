import {modelPriceTick,modelCampaign} from './model-price-ledger.mjs';
import {DurableObject} from 'cloudflare:workers';
import {classicProductBindingReady,readClassicProductInput,composeClassicPacket} from './classic-input-bridge.mjs';
import {selectProfiles,evaluate} from './classic-selection.mjs';
import {classicTradingMinute,originalClassicEnds} from './classic-clock.mjs';
import {
  bookClassicObservation,
  classicProfiles,
  classicMarketInputVersion,classicMarketInputHeaders,verifyClassicMarketCompute,
  openClassicCampaign,
  prepareClassicInput,
  readClassicScheduledReceipt,
  verifyClassicObservation,
} from './cloudflare-ledger.mjs';

const noStore={'Cache-Control':'private, no-store'};
const internalOrigin='https://classic-ledger.internal';
const classicCampaign='classic-cloudflare-20261209';
const versionPattern=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function exactProfiles(value) {
  return value && typeof value==='object' && !Array.isArray(value) &&
    Object.keys(value).length===classicProfiles.length &&
    classicProfiles.every(profile=>Object.hasOwn(value,profile));
}

export function campaignEnds(raw, startAt) {
  if (raw === 'original-december-2026-v1') return originalClassicEnds(startAt);
  let ends;
  try { ends=JSON.parse(raw); } catch { throw Error('classic deadlines unavailable'); }
  if (!exactProfiles(ends) || classicProfiles.some(profile=>
      !Number.isSafeInteger(ends[profile]) || ends[profile]<=startAt)) {
    throw Error('classic deadlines unavailable');
  }
  return ends;
}

function verifyClassicMarketPacket(packet, scheduledTime) {
  if (!Number.isSafeInteger(scheduledTime) || scheduledTime<=0 ||
      !packet || typeof packet!=='object' || Array.isArray(packet) ||
      packet.scope!=='external-paper-comparison-v1' ||
      packet.classicInputStatus!=='policy-confirmed' ||
      !Number.isSafeInteger(packet.now) || packet.now<scheduledTime ||
      packet.now>=scheduledTime+60000 || !packet.classicMarket ||
      !packet.monitoring || typeof packet.monitoring!=='object' || Array.isArray(packet.monitoring)) {
    throw Error('classic packet unavailable');
  }
  return packet;
}
export function verifyClassicPacket(packet, scheduledTime) {
  verifyClassicMarketPacket(packet,scheduledTime);
  if(!exactProfiles(packet.selections) || !packet.quotes ||
     typeof packet.quotes!=='object' || Array.isArray(packet.quotes) || !packet.productInputEvidence)
    throw Error('classic complete input unavailable');
  return packet;
}

async function boundedJson(response, label, limit=1048576) {
  if (!response.ok) throw Error(label+' unavailable');
  const raw=await response.arrayBuffer();
  if (raw.byteLength<2 || raw.byteLength>limit) throw Error(label+' size');
  try { return JSON.parse(new TextDecoder().decode(raw)); }
  catch { throw Error(label+' invalid'); }
}

async function firstInput(env, scheduledTime, beforeInput) {
  const productInput=await beforeInput([]);
  const response=await env.CLASSIC_INPUT.fetch('https://analysis.internal/classic-input',{
    method:'POST',headers:classicMarketInputHeaders(env.CLASSIC_INPUT_VERSION),body:'{}',redirect:'manual'});
  const marketComputeEvidence=verifyClassicMarketCompute(response,env.CLASSIC_INPUT_VERSION);
  return {previousSlot:null,input:{...verifyClassicMarketPacket(
    await boundedJson(response,'classic input'),scheduledTime),marketComputeEvidence},productInput};
}

function modelComputeReady(env) {
  const ns=env.CLASSIC_MODEL_COMPUTE;
  return typeof ns?.idFromName==='function' && typeof ns?.get==='function';
}

async function callModel(env, route, payload) {
  if(!modelComputeReady(env) || typeof env.CLASSIC_MODEL_VERSION!=='string' || !versionPattern.test(env.CLASSIC_MODEL_VERSION))
    throw Error('classic model compute binding or version unavailable');
  const body=JSON.stringify(payload);
  if (new TextEncoder().encode(body).length>1048576) throw Error('classic model request size');
  const ns=env.CLASSIC_MODEL_COMPUTE;
  // Direct private cross-Worker SQLite DO binding. Do not invoke the ordinary
  // Python HTTP isolate (observed 234 ms cold CPU on the Free account).
  const response=await ns.get(ns.idFromName('classic-model-v1')).fetch('https://model.internal/'+route,{
    method:'POST',headers:{'Content-Type':'application/json',
      'X-Bob-Classic-Model-Version':env.CLASSIC_MODEL_VERSION},body,redirect:'manual'});
  if(response.headers.get('X-Bob-Classic-Model-Version')!==env.CLASSIC_MODEL_VERSION)
    throw Error('classic model version mismatch');
  return boundedJson(response,'classic model',2097152);
}
const planWith=(env,snapshot,observationJson)=>callModel(env,'classic-plan',{snapshot,observationJson});

export class ClassicLedger extends DurableObject {
  async fetch(request) {
    const url=new URL(request.url);
    if(url.origin===internalOrigin&&url.pathname==='/v1/model-price-tick'&&request.method==='POST'&&
       this.env.CLASSIC_MODEL_MODE==='1'&&typeof this.env.CLASSIC_DO_TOKEN==='string'&&this.env.CLASSIC_DO_TOKEN.length>=32&&
       request.headers.get('X-Bob-Classic-Internal')===this.env.CLASSIC_DO_TOKEN){
      const b=await request.arrayBuffer();if(b.byteLength>128||b.byteLength<2)return new Response(null,{status:413});
      try{const v=JSON.parse(new TextDecoder().decode(b));
        if(Object.keys(v).length!==1)return new Response(null,{status:400});
        return await modelPriceTick(this.ctx.storage,this.env,v.scheduledTime,p=>callModel(this.env,'model-price-plan',p));
      }catch(e){console.error('BOB_MODEL_PRICE_FAILED',e.name);return new Response(null,{status:503});}
    }
    if(this.env.CLASSIC_MODEL_MODE==='1')return new Response(null,{status:404,headers:noStore});
    if (url.origin!==internalOrigin || url.pathname!=='/v1/tick' || request.method!=='POST' ||
        !this.env.CLASSIC_DO_TOKEN ||
        request.headers.get('X-Bob-Classic-Internal')!==this.env.CLASSIC_DO_TOKEN) {
      return new Response(null,{status:404,headers:noStore});
    }
    let scheduledTime;
    try {
      const raw=await request.arrayBuffer();
      if(raw.byteLength<2 || raw.byteLength>128)return new Response(null,{status:413,headers:noStore});
      const body=JSON.parse(new TextDecoder().decode(raw));
      if (Object.keys(body).length!==1 || !Number.isSafeInteger(body.scheduledTime) ||
          body.scheduledTime%60000!==0) throw Error();
      scheduledTime=body.scheduledTime;
    } catch { return new Response(null,{status:400,headers:noStore}); }
    if(Date.now()<scheduledTime || Date.now()-scheduledTime>=60000)
      return Response.json({status:'blocked'},{status:409,headers:noStore});
    if(!classicTradingMinute(scheduledTime))
      return Response.json({status:'outside-session'},{status:409,headers:noStore});

    try {
      const storage=this.ctx.storage;
      const opened=storage.transactionSync(()=>storage.sql.exec(
        "SELECT count(*) AS n FROM sqlite_schema WHERE type='table' AND name='classic_campaign'").one().n===1);
      if(opened){
        const saved=readClassicScheduledReceipt(storage,scheduledTime);
        if(saved)return Response.json({campaign:classicCampaign,slot:saved.slot,status:saved.status},
          {headers:noStore});
      }
      const beforeInput=held=>readClassicProductInput(this.env,scheduledTime,held);
      const prepared=opened ? await prepareClassicInput(storage,classicCampaign,this.env.CLASSIC_INPUT,this.env.CLASSIC_INPUT_VERSION,beforeInput) :
        await firstInput(this.env,scheduledTime,beforeInput);
      const market=verifyClassicMarketPacket(prepared.input,scheduledTime);
      const packet=verifyClassicPacket(await composeClassicPacket(market,prepared.productInput,classicProfiles,
        data=>callModel(this.env,'classic-select-inputs',data),selectProfiles,evaluate,prepared.previousSlot===null),scheduledTime);
      if (!opened) {
        await verifyClassicObservation(packet,packet.selections,packet.quotes);
        if(Object.keys(packet.monitoring).length!==0) throw Error('unexpected opening positions');
        openClassicCampaign(storage,classicCampaign,packet.now,
          campaignEnds(this.env.CLASSIC_PROFILE_ENDS,packet.now));
      }
      const result=await bookClassicObservation(storage,prepared.previousSlot,packet,
        packet.selections,packet.quotes,(snapshot,observationJson)=>
          planWith(this.env,snapshot,observationJson),Date.now,
        this.env.CLASSIC_EARLY_WARNING==='1',scheduledTime);
      return Response.json({campaign:classicCampaign,slot:result.slot,status:result.status},
        {headers:noStore});
    } catch (error) {
      console.error('BOB_CLASSIC_TICK_FAILED',error instanceof Error?error.name:'Error');
      return Response.json({status:'blocked'},{status:503,headers:noStore});
    }
  }
}

export default {
  async fetch(request,env) {
    const url=new URL(request.url);
    if (url.origin==='https://classic.internal' && url.pathname==='/v1/research-values' && request.method==='GET' &&
        typeof env.CLASSIC_RESEARCH_TOKEN==='string' && env.CLASSIC_RESEARCH_TOKEN.length>=32 &&
        request.headers.get('Authorization')==='Bearer '+env.CLASSIC_RESEARCH_TOKEN && env.CLASSIC_RESEARCH_INPUT) {
      return env.CLASSIC_RESEARCH_INPUT.fetch('https://research.internal/v1/classic-research-list',
        {method:'GET',redirect:'manual',headers:{Authorization:'Bearer '+env.CLASSIC_RESEARCH_TOKEN}});
    }
    if(env.CLASSIC_MODEL_MODE==='1'&&env.CLASSIC_ENABLED==='1'&&url.origin==='https://classic.internal'&&
       url.pathname==='/v1/model-price-tick'&&request.method==='POST'&&
       typeof env.CLASSIC_DISPATCH_TOKEN==='string'&&env.CLASSIC_DISPATCH_TOKEN.length>=32&&
       request.headers.get('Authorization')==='Bearer '+env.CLASSIC_DISPATCH_TOKEN){
      if(!env.CLASSIC_LEDGER||!env.CLASSIC_INPUT||!modelComputeReady(env)||!classicMarketInputVersion(env.CLASSIC_INPUT_VERSION)||
         !env.CLASSIC_RESEARCH_INPUT||typeof env.CLASSIC_RESEARCH_TOKEN!=='string'||env.CLASSIC_RESEARCH_TOKEN.length<32||
         typeof env.CLASSIC_DO_TOKEN!=='string'||env.CLASSIC_DO_TOKEN.length<32)return new Response(null,{status:503});
      const body=await request.arrayBuffer();if(body.byteLength<2||body.byteLength>128)return new Response(null,{status:413});
      return env.CLASSIC_LEDGER.get(env.CLASSIC_LEDGER.idFromName(modelCampaign)).fetch(
        new Request(internalOrigin+'/v1/model-price-tick',{method:'POST',headers:{
          'Content-Type':'application/json','X-Bob-Classic-Internal':env.CLASSIC_DO_TOKEN},body}));
    }
    if(env.CLASSIC_MODEL_MODE==='1')return new Response(null,{status:404,headers:noStore});
    if (env.CLASSIC_ENABLED!=='1' || url.origin!=='https://classic.internal' ||
        url.pathname!=='/v1/tick' || request.method!=='POST' ||
        typeof env.CLASSIC_DISPATCH_TOKEN!=='string' || env.CLASSIC_DISPATCH_TOKEN.length<32 ||
        request.headers.get('Authorization')!=='Bearer '+env.CLASSIC_DISPATCH_TOKEN) {
      return new Response(null,{status:404,headers:noStore});
    }
    if (!env.CLASSIC_LEDGER || !env.CLASSIC_INPUT || !modelComputeReady(env) ||
        !classicMarketInputVersion(env.CLASSIC_INPUT_VERSION) ||
        typeof env.CLASSIC_MODEL_VERSION!=='string' || !versionPattern.test(env.CLASSIC_MODEL_VERSION) ||
        typeof env.CLASSIC_DO_TOKEN!=='string' || env.CLASSIC_DO_TOKEN.length<32) {
      return new Response(null,{status:503,headers:noStore});
    }
    const body=await request.arrayBuffer();
    if (body.byteLength<2 || body.byteLength>128) return new Response(null,{status:413,headers:noStore});
    if (!classicProductBindingReady(env)) {
      let t;try{t=JSON.parse(new TextDecoder().decode(body)).scheduledTime;}catch{}
      if(!Number.isSafeInteger(t)||t<=0||t%60000!==0)return new Response(null,{status:400,headers:noStore});
      return Response.json({campaign:classicCampaign,scheduledTime:t,status:'waiting-for-original-products',booked:false},
        {status:503,headers:noStore});
    }
    return env.CLASSIC_LEDGER.get(env.CLASSIC_LEDGER.idFromName(classicCampaign)).fetch(
      new Request(internalOrigin+'/v1/tick',{method:'POST',headers:{
        'Content-Type':'application/json','X-Bob-Classic-Internal':env.CLASSIC_DO_TOKEN},body}));
  }
};
