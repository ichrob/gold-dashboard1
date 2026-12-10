// Keep the original classic writer's 08:00–22:00 Zurich workflow and
// December-cohort holiday calendar. This is not an exchange-hours claim.
const dates=new Set(['2026-12-24','2026-12-25','2026-12-31','2027-01-01']);
const zurich=new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',
  year:'numeric',month:'2-digit',day:'2-digit',weekday:'short',hour:'2-digit',hourCycle:'h23'});
export function classicTradingMinute(timestamp){
  if(!Number.isSafeInteger(timestamp)||timestamp<=0||timestamp%60000)return false;
  const parts=Object.fromEntries(zurich.formatToParts(timestamp).map(p=>[p.type,p.value]));
  return !['Sat','Sun'].includes(parts.weekday) && !dates.has([parts.year,parts.month,parts.day].join('-')) &&
    Number(parts.hour)>=8 && Number(parts.hour)<22;
}

// The four repeat accounts end at 16:00 Zurich on their twentieth trading
// day, counting their actual first day. The other four retain their original
// paper_portfolios December deadline; never extend it on restart.
export function originalClassicEnds(startAt) {
  if (!Number.isSafeInteger(startAt) || !classicTradingMinute(startAt-startAt%60000))
    throw Error('outside classic start window');
  const fixed=Date.UTC(2026,11,15,15);
  if(startAt>=fixed || startAt<Date.UTC(2026,11,9))throw Error('expired or unknown cohort');
  const day=new Date(startAt);day.setUTCHours(15,0,0,0);
  let remaining=19;
  while(remaining){day.setUTCDate(day.getUTCDate()+1);
    if(classicTradingMinute(day.getTime()))remaining--;}
  const end=day.getTime();
  return {trend800nov:end,normal1000nov:end,ema3000nov:end,noema5000nov:end,
    trend1000dec:fixed,normal1000dec:fixed,early1000dec:fixed,early5m1000nov:fixed};
}
