import {classicTradingMinute} from '../classic-external/classic-clock.mjs';
export {classicTradingMinute};

export async function dispatchClassicTick(env,scheduledTime) {
  if (env.CLASSIC_CAMPAIGN_ENABLED!=='1') return {status:'disabled'};
  if(!Number.isSafeInteger(scheduledTime)||scheduledTime<=0||scheduledTime%60000)
    throw Error('classic dispatch clock');
  if(!classicTradingMinute(scheduledTime))return {status:'outside-session'};
  if (!env.CLASSIC_WRITER || typeof env.CLASSIC_DISPATCH_TOKEN!=='string' ||
      env.CLASSIC_DISPATCH_TOKEN.length<32 ||
      !Number.isSafeInteger(scheduledTime) || scheduledTime<=0) throw Error('classic dispatch unavailable');
  const response=await env.CLASSIC_WRITER.fetch('https://classic.internal/v1/tick',{
    method:'POST',redirect:'manual',headers:{'Content-Type':'application/json',
      Authorization:'Bearer '+env.CLASSIC_DISPATCH_TOKEN},body:JSON.stringify({scheduledTime})});
  const raw=await response.arrayBuffer();
  if (raw.byteLength<2 || raw.byteLength>4096) throw Error('classic dispatch response');
  let result;
  try { result=JSON.parse(new TextDecoder().decode(raw)); }
  catch { throw Error('classic dispatch response'); }
  const firstSlot=Math.floor(scheduledTime/30000);
  if (!response.ok || result.campaign!=='classic-cloudflare-20261209' ||
      !['booked','duplicate'].includes(result.status) ||
      ![firstSlot,firstSlot+1].includes(result.slot)) {
    throw Error('classic dispatch blocked');
  }
  return result;
}
