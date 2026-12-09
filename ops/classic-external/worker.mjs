import {DurableObject} from 'cloudflare:workers';
import {
  bookClassicObservation,
  classicProfiles,
  openClassicCampaign,
  prepareClassicInput,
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
  let ends;
  try { ends=JSON.parse(raw); } catch { throw Error('classic deadlines unavailable'); }
  if (!exactProfiles(ends) || classicProfiles.some(profile=>
      !Number.isSafeInteger(ends[profile]) || ends[profile]<=startAt)) {
    throw Error('classic deadlines unavailable');
  }
  return ends;
}

export function verifyClassicPacket(packet, scheduledTime) {
  if (!Number.isSafeInteger(scheduledTime) || scheduledTime<=0 ||
      !packet || typeof packet!=='object' || Array.isArray(packet) ||
      packet.scope!=='external-paper-comparison-v1' ||
      packet.classicInputStatus!=='policy-confirmed' ||
      !Number.isSafeInteger(packet.now) || packet.now<scheduledTime ||
      packet.now>=scheduledTime+60000 || !packet.classicMarket ||
      !exactProfiles(packet.selections) ||
      !packet.quotes || typeof packet.quotes!=='object' || Array.isArray(packet.quotes)) {
    throw Error('classic packet unavailable');
  }
  return packet;
}

async function boundedJson(response, label, limit=1048576) {
  if (!response.ok) throw Error(label+' unavailable');
  const raw=await response.arrayBuffer();
  if (raw.byteLength<2 || raw.byteLength>limit) throw Error(label+' size');
  try { return JSON.parse(new TextDecoder().decode(raw)); }
  catch { throw Error(label+' invalid'); }
}

async function firstInput(env, scheduledTime) {
  const response=await env.CLASSIC_INPUT.fetch('https://analysis.internal/classic-input',{
    method:'POST',headers:{'Content-Type':'application/json'},body:'{}',redirect:'manual'});
  return {previousSlot:null,input:verifyClassicPacket(
    await boundedJson(response,'classic input'),scheduledTime)};
}

async function planWith(env, snapshot, observationJson) {
  if(typeof env.CLASSIC_MODEL_VERSION!=='string' || !versionPattern.test(env.CLASSIC_MODEL_VERSION))
    throw Error('classic model version unavailable');
  const body=JSON.stringify({snapshot,observationJson});
  if (new TextEncoder().encode(body).length>1048576) throw Error('classic model request size');
  const response=await env.CLASSIC_MODEL.fetch('https://model.internal/classic-plan',{
    method:'POST',headers:{'Content-Type':'application/json',
      'X-Bob-Classic-Model-Version':env.CLASSIC_MODEL_VERSION},body,redirect:'manual'});
  if(response.headers.get('X-Bob-Classic-Model-Version')!==env.CLASSIC_MODEL_VERSION)
    throw Error('classic model version mismatch');
  return boundedJson(response,'classic model',2097152);
}

export class ClassicLedger extends DurableObject {
  async fetch(request) {
    const url=new URL(request.url);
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
    if(Math.abs(Date.now()-scheduledTime)>=60000)
      return Response.json({status:'blocked'},{status:409,headers:noStore});

    try {
      const storage=this.ctx.storage;
      const opened=storage.transactionSync(()=>storage.sql.exec(
        "SELECT count(*) AS n FROM sqlite_schema WHERE type='table' AND name='classic_campaign'").one().n===1);
      const prepared=opened ? await prepareClassicInput(storage,classicCampaign,this.env.CLASSIC_INPUT) :
        await firstInput(this.env,scheduledTime);
      const packet=verifyClassicPacket(prepared.input,scheduledTime);
      if (!opened) {
        await verifyClassicObservation(packet,packet.selections,packet.quotes);
        if(Object.keys(packet.monitoring).length!==0) throw Error('unexpected opening positions');
        openClassicCampaign(storage,classicCampaign,packet.now,
          campaignEnds(this.env.CLASSIC_PROFILE_ENDS,packet.now));
      }
      const result=await bookClassicObservation(storage,prepared.previousSlot,packet,
        packet.selections,packet.quotes,(snapshot,observationJson)=>
          planWith(this.env,snapshot,observationJson),Date.now,
        this.env.CLASSIC_EARLY_WARNING==='1');
      return Response.json({campaign:classicCampaign,slot:Math.floor(packet.now/30000),status:result.status},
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
    if (env.CLASSIC_ENABLED!=='1' || url.origin!=='https://classic.internal' ||
        url.pathname!=='/v1/tick' || request.method!=='POST' ||
        typeof env.CLASSIC_DISPATCH_TOKEN!=='string' || env.CLASSIC_DISPATCH_TOKEN.length<32 ||
        request.headers.get('Authorization')!=='Bearer '+env.CLASSIC_DISPATCH_TOKEN) {
      return new Response(null,{status:404,headers:noStore});
    }
    if (!env.CLASSIC_LEDGER || !env.CLASSIC_INPUT || !env.CLASSIC_MODEL ||
        typeof env.CLASSIC_MODEL_VERSION!=='string' || !versionPattern.test(env.CLASSIC_MODEL_VERSION) ||
        typeof env.CLASSIC_DO_TOKEN!=='string' || env.CLASSIC_DO_TOKEN.length<32) {
      return new Response(null,{status:503,headers:noStore});
    }
    const body=await request.arrayBuffer();
    if (body.byteLength<2 || body.byteLength>128) return new Response(null,{status:413,headers:noStore});
    return env.CLASSIC_LEDGER.get(env.CLASSIC_LEDGER.idFromName(classicCampaign)).fetch(
      new Request(internalOrigin+'/v1/tick',{method:'POST',headers:{
        'Content-Type':'application/json','X-Bob-Classic-Internal':env.CLASSIC_DO_TOKEN},body}));
  }
};
