/* Slow historical macro context, not an intraday observed factor. No network, Render, or orders. */
const DAY=86400000,VERSION="aurum-h10-context-v1";
const date=(s)=>{if(typeof s!=="string"||!/^\d{4}-\d{2}-\d{2}$/.test(s))throw Error("invalid UTC date");const t=Date.parse(s+"T00:00:00Z");if(!Number.isSafeInteger(t)||new Date(t).toISOString().slice(0,10)!==s)throw Error("invalid date");return t;};
function checkRelease(r){
 if(!r||r.series!=="FED_H10_BROAD"||r.unit!=="JAN06=100"||r.provenance!=="dated_board_archive"||typeof r.releaseDate!=="string"||r.url!==`https://www.federalreserve.gov/releases/h10/${r.releaseDate.replaceAll("-","")}/`||!Array.isArray(r.values)||r.values.length!==5)throw Error("invalid source release");
 const release=date(r.releaseDate),first=date(r.values[0]?.day);
 if(new Date(first).getUTCDay()!==1||release<first+7*DAY||release>first+9*DAY)throw Error("invalid previous-week release dates");
 let count=0;
 for(let i=0;i<5;i++){
  const row=r.values[i];
  if(date(row.day)!==first+i*DAY||row.day>=r.releaseDate||!(row.value===null||typeof row.value==="number"&&Number.isFinite(row.value)&&row.value>0&&row.value<1000))throw Error("invalid original daily index value");
  if(row.value!==null)count++;
 }
 if(count<2)throw Error("insufficient published index observations");
 return {release,first,eligible:release+DAY,values:r.values.filter(x=>x.value!==null)};
}
function deriveContext(releases,expected,decisionAt){
 const block=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false});
 try{
  if(!Array.isArray(releases)||releases.length>170||!Array.isArray(expected)||expected.length>170||!Number.isSafeInteger(decisionAt)||decisionAt<0)throw Error("bounded inputs required");
  const schedule=expected.map(date);
  if(schedule.some((x,i)=>i>0&&(x<=schedule[i-1]||x-schedule[i-1]<4*DAY||x-schedule[i-1]>11*DAY)))throw Error("invalid release schedule");
  const rows=new Map();let previous=-1,prevFirst=-1;
  for(const r of releases){
   const x=checkRelease(r);
   if(x.release<=previous||x.first<=prevFirst||!schedule.includes(x.release))throw Error("duplicate, unordered or unscheduled release");
   previous=x.release;prevFirst=x.first;rows.set(x.release,x);
  }
  const due=schedule.filter(x=>x+DAY<=decisionAt);
  if(due.length<2)return block("insufficient_prior_releases");
  const last=due.at(-1),prior=due.at(-2),x=rows.get(last),y=rows.get(prior);
  if(!x||!y)return block("missing_expected_release");
  if(decisionAt-x.eligible>10*DAY||x.first-y.first!==7*DAY)return block("stale_or_nonadjacent_week");
  const a=x.values.at(-1),b=y.values.at(-1),begin=x.values[0];
  return {...block("historical_macro_context_only"),source:"FED_H10_BROAD",decisionAt,releaseDate:new Date(last).toISOString().slice(0,10),
    modeledEligibleFrom:x.eligible,availability:"next_UTC_day_after_dated_release_assumption",observedAvailabilityVerified:false,archiveRevisionVerified:false,intradayFactor:false,
    latestIndex:a.value,latestObservationDate:a.day,priorReleaseIndex:b.value,
    weeklyChangeBps:(a.value/b.value-1)*10000,withinPublishedWeekChangeBps:(a.value/begin.value-1)*10000,
    missingDailyValues:5-x.values.length,calibrated:false};
 }catch(e){return block("invalid_source_or_schedule");}
}
export {VERSION,deriveContext};
