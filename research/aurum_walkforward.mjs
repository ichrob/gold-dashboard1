/* Frozen one-pass, fixed-UTC-clock paired research. No account, network, Render, or live orders. */
import {createHash} from 'node:crypto';
import {MIN,DAY,HORIZONS,HOLDS,ACTIONS,validateRecord,validateSession,state} from './aurum_shadow.mjs';
import {compareJoint,spotRevisionDigest} from './aurum_joint.mjs';
const VERSION="aurum-walkforward-v1", MAX_EVENTS=50000,MAX_DAYS=2000,TRAIN_DAYS=365,MIN_TEST=30;
const sha=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
const digest=x=>createHash("sha256").update(JSON.stringify(x),"utf8").digest("hex");
const scheduleDigest=dates=>digest(["aurum-fixed-utc-clock-v1",dates]);
const stopped=reason=>({version:VERSION,status:reason,action:"WAIT",productionEligible:false});
function checkConfig(c){
  if(!c||!sha(c.protocolSha)||!sha(c.sourceSetSha)||!sha(c.modelSha)||!sha(c.scheduleSha)||
    !Number.isSafeInteger(c.developmentStart)||!Number.isSafeInteger(c.holdoutStart)||!Number.isSafeInteger(c.holdoutEnd)||
    [c.developmentStart,c.holdoutStart,c.holdoutEnd].some(t=>t<0||t%DAY)||
    !(c.developmentStart<c.holdoutStart&&c.holdoutStart<c.holdoutEnd)||
    !Number.isSafeInteger(c.asOf)||c.asOf<c.holdoutEnd||
    !Number.isSafeInteger(c.clockMinute)||c.clockMinute<0||c.clockMinute>=1440||c.clockMinute%60!==2||
    typeof c.source!=="string"||!c.source||!Number.isFinite(c.costBps)||c.costBps<0||c.costBps>100||
    !Array.isArray(c.expectedDecisionAts)||!c.expectedDecisionAts.length||c.expectedDecisionAts.length>MAX_DAYS||
    scheduleDigest(c.expectedDecisionAts)!==c.scheduleSha)throw Error("invalid independently frozen schedule/protocol");
  let last=-1;
  for(const t of c.expectedDecisionAts){
    if(!Number.isSafeInteger(t)||t<c.developmentStart||t>=c.holdoutEnd||
      t%DAY!==c.clockMinute*MIN||t<=last)throw Error("invalid scheduled clock");
    last=t;
  }
}
const empty=()=>({expected:0,observed:0,paired:0,unavailableReaction:0,insufficient:0,invalid:0,
  path:HORIZONS.map(minutes=>({minutes,spotBrier:0,jointBrier:0,spotAbsMedian:0,jointAbsMedian:0,spotCoverage:0,jointCoverage:0,spotWidth:0,jointWidth:0})),
  spot:{net:0,stress:0,entries:0,wins:0},joint:{net:0,stress:0,entries:0,wins:0}});
function actionOutcome(arm,target,cost){
  const a=arm.bestAlternative;
  // No forced trade; zero/negative score and no-trade are flat.
  if(!a||a.scoreBps<=0||a.side==="NONE")return {net:0,stress:0,entered:false};
  const h=HOLDS.indexOf(a.holdMinutes),i=ACTIONS.findIndex(x=>x.side===a.side&&x.mode===a.mode);
  if(h<0||i<0)throw Error("unknown frozen action");
  const o=target.outcomes[h][i];
  return {net:o.net,stress:o.net-(o.entered?2*cost:0),entered:o.entered};
}
function score(s,forecast,target,cost){
  s.paired++;
  HORIZONS.forEach((_,i)=>{
    const x=target.changes[i],p=forecast.spotOnly.paths[i],q=forecast.spotAndReaction.paths[i],a=s.path[i],up=Number(x>0);
    a.spotBrier+=(p.upFraction-up)**2;a.jointBrier+=(q.upFraction-up)**2;
    a.spotAbsMedian+=Math.abs(x-p.medianBps);a.jointAbsMedian+=Math.abs(x-q.medianBps);
    a.spotCoverage+=Number(x>=p.p10Bps&&x<=p.p90Bps);a.jointCoverage+=Number(x>=q.p10Bps&&x<=q.p90Bps);
    a.spotWidth+=p.p90Bps-p.p10Bps;a.jointWidth+=q.p90Bps-q.p10Bps;
  });
  for(const [key,a] of [["spot",forecast.spotOnly],["joint",forecast.spotAndReaction]]){
    const o=actionOutcome(a,target,cost),r=s[key];r.net+=o.net;r.stress+=o.stress;
    if(o.entered){r.entries++;r.wins+=Number(o.net>0);}
  }
}
function finalize(s){
  const {path,spot,joint,...counts}=s,n=s.paired;
  const arm=a=>({entries:a.entries,totalSpotProxyBps:n?a.net:null,stressedTotalSpotProxyBps:n?a.stress:null,
    winFraction:a.entries?a.wins/a.entries:null,meanPerPairedDecisionBps:n?a.net/n:null});
  return {...counts,missing:s.expected-s.observed,status:n>=MIN_TEST?"descriptive_only_insufficient_independent_validation":n?"insufficient_paired_days":"no_paired_observations",
    paths:path.map(({minutes,...v})=>({minutes,...Object.fromEntries(Object.entries(v).map(([k,x])=>[k,n?x/n:null]))})),
    spot:arm(spot),joint:arm(joint)};
}
async function walkForward(events,c){
  try{
    checkConfig(c);
    const development=empty(),holdout=empty(),expected=new Set(c.expectedDecisionAts);
    for(const at of expected)(at<c.holdoutStart?development:holdout).expected++;
    let history=[],frozen=null,prev=-1,count=0;
    for await(const ev of events){
      if(++count>MAX_EVENTS)throw Error("event budget");
      const record=ev?.record,t=record?.decisionAt;
      validateRecord(record,c.source,c.costBps,c.asOf);
      if(t<=prev)throw Error("duplicate or unordered event");
      prev=t;
      if(t>=c.holdoutEnd)continue;
      if(t%DAY!==c.clockMinute*MIN)continue;
      validateSession(ev.raw,c.source);
      const v=state(ev.raw,ev.raw.length-1);
      if(ev.raw.length!==61||ev.raw.at(-1).openTime+2*MIN!==t||!v||
        v.vector.some((x,i)=>x!==record.vector[i]))throw Error("raw/record mismatch");
      const row={record,reaction:ev.reaction??null,spotRevisionSha:spotRevisionDigest(ev.raw)};
      if(t>=c.holdoutStart&&frozen===null){
        // Freeze BEFORE first holdout forecast. No holdout outcomes update it.
        frozen=history.filter(x=>x.record.decisionAt>=c.holdoutStart-TRAIN_DAYS*DAY&&x.record.matureAt<c.holdoutStart);
      }
      if(expected.has(t)){
        const s=t<c.holdoutStart?development:holdout;s.observed++;
        if(row.reaction===null)s.unavailableReaction++;
        else{
          const candidates=(t<c.holdoutStart?history.filter(x=>x.record.decisionAt>=t-TRAIN_DAYS*DAY&&x.record.matureAt<t):frozen)
            .filter(x=>x.record.day<record.day);
          // Prediction sees only observed raw prefix, immutable reaction receipt,
          // and earlier matured records. Target changes/outcomes are read only
          // after both predictions have been fixed.
          const f=await compareJoint(ev.raw,candidates,row.reaction,{...c,asOf:row.reaction.recordedAt});
          if(f.status==="experimental_joint_comparison_only")score(s,f,record,c.costBps);
          else if(f.status==="insufficient_paired_analog_days")s.insufficient++;
          else s.invalid++;
        }
      }
      // Predeclared fixed UTC slot, rolling at most 365 distinct days. During
      // development each future test can train on already matured older labels.
      // Never add holdout observations to the fit.
      if(t<c.holdoutStart){
        history=history.filter(x=>x.record.decisionAt>=t-TRAIN_DAYS*DAY);
        if(history.length>TRAIN_DAYS)throw Error("training budget");
        history.push(row);
      }
    }
    return {...stopped("descriptive_walkforward_only"),development:finalize(development),holdout:finalize(holdout),
      scheduleSha:c.scheduleSha,protocolSha:c.protocolSha,source:c.source,trainingDays:TRAIN_DAYS,
      holdoutFrozen:true,calibrated:false,productReturnsVerified:false,validated:false};
  }catch(e){return stopped("walkforward_inputs_or_provenance_invalid");}
}
export {walkForward,scheduleDigest,VERSION};
