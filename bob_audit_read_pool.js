/* Shared authenticated read-only product audit fetch.
 * Deduplicates only concurrent/near-simultaneous UI reads on the same page.
 * The original audit times are untouched and never become broker approvals.
 */
(function(root){
'use strict';
function createAuditReadPool(context, options={}){
 const expiryMs=Number.isFinite(options.cacheMs)?Math.min(Math.max(options.cacheMs,0),5000):3000;
 const timeoutMs=Number.isFinite(options.timeoutMs)?Math.min(Math.max(options.timeoutMs,100),40000):35000;
 const retryMs=Number.isFinite(options.retryMs)?Math.min(Math.max(options.retryMs,0),30000):15000;
 let cached=null,cacheAt=0,flight=null,retryAt=0,lastError=null;
 let phase='idle',lastReport=null;
 const listeners=new Set();
 function state(){return {phase,error:lastError,retryAt,lastReport:lastReport?{...lastReport}:null};}
 function announce(){const current=state();Promise.resolve().then(()=>{for(const listener of listeners){try{listener(current);}catch(_){/* A view cannot invalidate a valid read. */}}});}
 function subscribe(listener){if(typeof listener!=='function')return ()=>{};listeners.add(listener);return ()=>listeners.delete(listener);}
 const counters={network:0,shared:0,cached:0,failures:0};
 const copy=source=>JSON.parse(JSON.stringify(source));
 function clear(){cached=null;cacheAt=0;context.BobProductAuditReport=null;}
 function failure(error){
  clear();
  const message=String(error?.message||'');
  phase=context.BobSession?.expired?.()===true||message==='Anmeldung abgelaufen'?'auth':'failed';
  const known=['Originalzeit des Prüfberichts unbestätigt','Prüfbericht-Antwort ungültig',
   'Prüfbericht-Datenformat nicht bestätigt','Zeitlimit beim Berichtabruf',
   'Netzwerkverbindung zum Prüfbericht unterbrochen','Der Berichtabruf ist nicht verfügbar'];
  lastError=phase==='auth'?'Anmeldung abgelaufen':
   /^Prüfbericht HTTP [1-5][0-9]{2}$/.test(message)||known.includes(message)?message:
   'Prüfbericht momentan nicht erreichbar';
  if(phase==='auth')lastReport=null;
  retryAt=Date.now()+retryMs;announce();
 }
 async function fetchReport(){
  const ctl=new AbortController(),timer=setTimeout(()=>ctl.abort(),timeoutMs);
  phase='loading';announce();
  try{
   if(typeof context.fetch!=='function')throw Error('Der Berichtabruf ist nicht verfügbar');
   counters.network++;
   let response;
   try{response=await context.fetch('/api/degiro/audit',{
    credentials:'same-origin',cache:'no-store',signal:ctl.signal
   });}catch(_){throw Error(ctl.signal.aborted?'Zeitlimit beim Berichtabruf':'Netzwerkverbindung zum Prüfbericht unterbrochen');}
   if(response.status===401||response.status===403||
       (response.redirected&&/\/login(?:[?#]|$)/.test(response.url||'')))throw Error('Anmeldung abgelaufen');
   if(!response.ok)throw Error('Prüfbericht HTTP '+response.status);
   const contentType=response.headers?.get?.('content-type');
   if(contentType&&!/^application\/json(?:\s*;|$)/i.test(contentType))throw Error('Prüfbericht-Antwort ungültig');
   let body;
   try{body=await response.json();}catch(_){throw Error(ctl.signal.aborted?'Zeitlimit beim Berichtabruf':'Prüfbericht-Antwort ungültig');}
   if(!body||!['ok','partial','stale'].includes(body.status)||
      !Array.isArray(body.items)||body.items.length>500||
      typeof body.lastCheckedAt!=='string')
    throw Error('Prüfbericht-Datenformat nicht bestätigt');
   // Only a strict original source timestamp; never set or renew checkedAt.
   const time=Date.parse(body.lastCheckedAt);
   if(!/(?:Z|[+-]\d{2}:\d{2})$/i.test(body.lastCheckedAt)||
      !Number.isFinite(time)||time>Date.now())throw Error('Originalzeit des Prüfberichts unbestätigt');
   if(ctl.signal.aborted)throw Error('Zeitlimit beim Berichtabruf');
   if(context.BobSession?.expired?.()===true)throw Error('Anmeldung abgelaufen');
   cached=copy(body);cacheAt=Date.now();
   // Publish once for all readers, even when an individual view cannot render.
   context.BobProductAuditReport=copy(body);
   lastReport={count:body.items.length,checkedAt:body.lastCheckedAt,status:body.status};
   phase='ready';retryAt=0;lastError=null;announce();
   return copy(body);
  }catch(error){counters.failures++;failure(error);throw error;}
  finally{clearTimeout(timer);}
 }
 function read({force=false}={}){
  if(context.BobSession?.expired?.()===true){
   const error=Error('Anmeldung abgelaufen');failure(error);return Promise.reject(error);
  }
  if(flight){counters.shared++;return flight.then(copy);}
  if(!force&&cached&&Date.now()>=cacheAt&&Date.now()-cacheAt<=expiryMs){
   counters.cached++;return Promise.resolve(copy(cached));
  }
  // A failed shared request must not cause one immediate retry per widget.
  // The visible existing report timers/explicit refresh retry after cooldown.
  if(Date.now()<retryAt)return Promise.reject(Error(lastError||'Prüfbericht momentan nicht erreichbar'));
  flight=fetchReport().finally(()=>{flight=null;});
  return flight.then(copy);
 }
 function diagnostics(){
  return {...counters,inFlight:!!flight,cacheAgeMs:cached?Math.max(0,Date.now()-cacheAt):null,
   // No ISINs, product prices, credentials, private payloads or account data.
   cacheMs:expiryMs,readOnly:true,tradeable:false};
 }
 return {read,clear,diagnostics,state,subscribe};
}
const api=createAuditReadPool(root);
root.BobProductAuditReadPool=api;
if(typeof module==='object'&&module.exports)module.exports={createAuditReadPool};
})(typeof window!=='undefined'?window:globalThis);
