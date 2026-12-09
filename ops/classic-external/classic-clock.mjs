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
