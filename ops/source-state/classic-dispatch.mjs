import {classicTradingMinute} from '../classic-external/classic-clock.mjs';
export {classicTradingMinute};

// Cloudflare's scheduled event clock may carry seconds. Use the minute
// containing that provider timestamp; never mint a slot from wall time.
export function classicCronMinute(eventTime){
  if(!Number.isSafeInteger(eventTime)||eventTime<60000)throw Error('invalid provider clock');
  return eventTime-eventTime%60000;
}

export async function dispatchClassicTick(env,scheduledTime) {
  if (env.CLASSIC_CAMPAIGN_ENABLED!=='1') return {status:'disabled'};
  if(!Number.isSafeInteger(scheduledTime)||scheduledTime<=0||scheduledTime%60000)
    throw Error('classic dispatch clock');
  if(!classicTradingMinute(scheduledTime))return {status:'outside-session'};
  if (!env.CLASSIC_WRITER || typeof env.CLASSIC_DISPATCH_TOKEN!=='string' ||
      env.CLASSIC_DISPATCH_TOKEN.length<32 ||
      !Number.isSafeInteger(scheduledTime) || scheduledTime<=0) throw Error('classic dispatch unavailable');
  const modeled=env.CLASSIC_MODEL_MODE==='1';
  // The existing minute collector publishes the newly closed 1m window
  // asynchronously. Dispatch within that same original minute after its
  // normal publication window, never accept the previous closed bar.
  if(modeled){
    const wait=Math.max(0,scheduledTime+20000-Date.now());
    if(wait>0&&wait<=20000)await new Promise(resolve=>setTimeout(resolve,wait));
  }
  const response=await env.CLASSIC_WRITER.fetch('https://classic.internal/v1/'+(modeled?'model-price-tick':'tick'),{
    method:'POST',redirect:'manual',headers:{'Content-Type':'application/json',
      Authorization:'Bearer '+env.CLASSIC_DISPATCH_TOKEN},body:JSON.stringify({scheduledTime})});
  const raw=await response.arrayBuffer();
  if (raw.byteLength<2 || raw.byteLength>4096) throw Error('classic dispatch response');
  let result;
  try { result=JSON.parse(new TextDecoder().decode(raw)); }
  catch { throw Error('classic dispatch response'); }
  if(modeled){
    if(result?.campaign!=='classic-model-price-20261210'||result?.modelOnly!==true||result?.realOrders!==false||
       result.scheduledTime!==scheduledTime)throw Error('model-price dispatch envelope');
    if(response.status===503&&['waiting-terms','waiting-input','waiting-compute','waiting-commit'].includes(result.status))return result;
    if(!response.ok||!['model-checked','model-duplicate'].includes(result.status)||result.checked!==8||
       !Number.isInteger(result.priceCount)||result.priceCount<1||!/^[a-f0-9]{64}$/.test(result.receiptSha)||
       !(result.priorSha===null||/^[a-f0-9]{64}$/.test(result.priorSha)))throw Error('model-price dispatch blocked');
    return result;
  }
  if(response.status===503 && result?.status==='waiting-for-original-products' &&
     result.campaign==='classic-cloudflare-20261209' && result.scheduledTime===scheduledTime &&
     result.booked===false && !Object.hasOwn(result,'slot'))return result;
  const firstSlot=Math.floor(scheduledTime/30000);
  if (!response.ok || result.campaign!=='classic-cloudflare-20261209' ||
      !['booked','duplicate'].includes(result.status) ||
      ![firstSlot,firstSlot+1].includes(result.slot)) {
    throw Error('classic dispatch blocked');
  }
  return result;
}
