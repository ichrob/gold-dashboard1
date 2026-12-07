/* Research-only causal evaluation of frozen virtual exit-policy selection. */
import {createHash} from 'node:crypto';
import {MIN,DAY} from './aurum_shadow.mjs';
import {POLICIES} from './aurum_exit.mjs';
import {evaluateExitAnalogs,validCase} from './aurum_exit_analog.mjs';
const VERSION="aurum-exit-walkforward-v1",TRAIN_DAYS=365,MIN_TEST=30,MAX_DAYS=2000;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const digest=x=>createHash("sha256").update(JSON.stringify(x),"utf8").digest("hex");
const scheduleDigest=dates=>digest([VERSION,dates]);
const blocked=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false,spotOnly:true});
function check(c){
  if(!c||![c.modelSha,c.protocolSha,c.scheduleSha].every(sha)||typeof c.source!=="string"||!c.source||
    ![c.developmentStart,c.holdoutStart,c.holdoutEnd,c.asOf,c.clockMinute].every(Number.isSafeInteger)||
    [c.developmentStart,c.holdoutStart,c.holdoutEnd].some(t=>t<0||t%DAY)||
    !(c.developmentStart<c.holdoutStart&&c.holdoutStart<c.holdoutEnd)||c.asOf<c.holdoutEnd||
    c.clockMinute<0||c.clockMinute>=1440||
    !Array.isArray(c.expectedDecisionAts)||!c.expectedDecisionAts.length||c.expectedDecisionAts.length>MAX_DAYS||
    scheduleDigest(c.expectedDecisionAts)!==c.scheduleSha)throw Error("invalid frozen exit protocol");
  let prev=-1;
  for(const at of c.expectedDecisionAts){
    if(!Number.isSafeInteger(at)||at<c.developmentStart||at>=c.holdoutEnd||at%DAY!==c.clockMinute*MIN||at<=prev)
      throw Error("invalid independent exit schedule");
    prev=at;
  }
}
const empty=()=>({expected:0,observed:0,notOpen:0,warmupInsufficient:0,insufficient:0,invalid:0,paired:0,selected:Object.fromEntries(POLICIES.map(k=>[k,0])),
  exitNet:0,chosenNet:0,deltaNet:0,positiveDelta:0,negativeDelta:0,better:0,worse:0});
function summary(s){
  const {exitNet,chosenNet,deltaNet,positiveDelta,negativeDelta,better,worse,...counts}=s,n=s.paired;
  return {...counts,missing:s.expected-s.observed,pairedDays:n,
    status:n>=MIN_TEST?"descriptive_only":n?"insufficient_paired_days":"no_paired_observations",
    exitNowSpotProxyBps:n?exitNet:null,chosenSpotProxyBps:n?chosenNet:null,
    meanPairedDeltaBps:n?deltaNet/n:null,betterFraction:n?better/n:null,worseFraction:n?worse/n:null,
    deltaProfitFactor:negativeDelta>0?positiveDelta/negativeDelta:null};
}
async function exitWalkForward(events,c){
  try{
    check(c);
    let history=[],frozen=null,previous=-1,count=0;
    const development=empty(),holdout=empty(),expected=new Set(c.expectedDecisionAts);
    for(const at of expected)(at<c.holdoutStart?development:holdout).expected++;
    for await(const event of events){
      if(++count>MAX_DAYS)throw Error("fixed-clock one event per day budget");
      const t=event?.decisionAt;
      if(!Number.isSafeInteger(t)||t<0||t<=previous||t%DAY!==c.clockMinute*MIN||t>=c.holdoutEnd)
        throw Error("duplicate, future or incorrect event clock");
      previous=t;
      if(t>=c.holdoutStart&&frozen===null)
        frozen=history.filter(r=>r.observation.decisionAt>=c.holdoutStart-TRAIN_DAYS*DAY&&r.matureAt<c.holdoutStart);
      const s=t<c.holdoutStart?development:holdout,needed=expected.has(t);
      if(needed)s.observed++;
      // A missing/unavailable position is recorded separately, not a loss,
      // candidate, or retroactively constructed no-trade.
      if(event.status==="position_not_open_at_observed_review"||event.status==="insufficient_position_warmup"){
        if(event.row!==undefined||!sha(event.sourceProofSha)||!Number.isSafeInteger(event.observedAt)||event.observedAt<t||event.observedAt>=t+MIN)
          throw Error("non-position observation source proof required");
        if(needed){if(event.status==="position_not_open_at_observed_review")s.notOpen++;else s.warmupInsufficient++;}
        continue;
      }
      const row=event.row,o=row?.observation;
      if(event.status!=="observed_spot_proxy_position"||o?.decisionAt!==t)
        throw Error("unexpected exit evidence");
      validCase(row,c,{decisionAt:c.asOf});
      if(needed){
        const prior=t<c.holdoutStart?history.filter(r=>r.observation.decisionAt>=t-TRAIN_DAYS*DAY&&r.matureAt<t):frozen;
        // Current label is never passed to selector. Score only after policy chosen.
        const result=await evaluateExitAnalogs(o,prior,{...c,asOf:o.recordedAt});
        if(result.status==="insufficient_distinct_exit_days")s.insufficient++;
        else if(result.status!=="experimental_exit_analog_only")s.invalid++;
        else{
          const selected=POLICIES.indexOf(result.shadowPolicy);
          if(selected<0)throw Error("unknown exit arm");
          const baseline=row.outcomes[0].netBps,chosen=row.outcomes[selected].netBps,delta=chosen-baseline;
          s.paired++;s.selected[result.shadowPolicy]++;s.exitNet+=baseline;s.chosenNet+=chosen;s.deltaNet+=delta;
          if(delta>0){s.better++;s.positiveDelta+=delta;}
          if(delta<0){s.worse++;s.negativeDelta-=delta;}
        }
      }
      if(t<c.holdoutStart){
        history=history.filter(r=>r.observation.decisionAt>=t-TRAIN_DAYS*DAY);
        if(history.length>TRAIN_DAYS)throw Error("training bound");
        history.push(row);
      }
    }
    return {...blocked("descriptive_exit_walkforward_only"),development:summary(development),holdout:summary(holdout),
      protocolSha:c.protocolSha,scheduleSha:c.scheduleSha,holdoutFrozen:true,validated:false,
      calibrated:false,productReturnsVerified:false};
  }catch(e){return blocked("exit_walkforward_input_or_provenance_invalid");}
}
export {exitWalkForward,scheduleDigest,VERSION};
