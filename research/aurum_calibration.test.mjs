import assert from 'node:assert/strict';
import {MIN,DAY,HORIZONS,VERSION} from './aurum_shadow.mjs';
import {calibrate,assessHoldout,forecastDigest,labelDigest} from './aurum_calibration.mjs';
const sha=x=>x.repeat(64), c={source:"SYNTHETIC_TEST",modelSha:sha("a"),protocolSha:sha("b"),
  calibrationStart:100*DAY,holdoutStart:150*DAY,holdoutEnd:200*DAY};
function row(day,up=true,p=.8){
  const t=day*DAY+360*MIN;
  const forecast={version:VERSION,productionEligible:false,source:c.source,modelSha:c.modelSha,protocolSha:c.protocolSha,
    decisionAt:t,recordedAt:t+1,inputSha:sha("c"),forecastSha:sha("d"),
    paths:HORIZONS.map(minutes=>({minutes,upFraction:p,p10Bps:-1,medianBps:0,p90Bps:1}))};
  forecast.forecastSha=forecastDigest(forecast);
  const r={forecast,forecastSha:forecast.forecastSha,availability:"observed_only",
    labels:HORIZONS.map(minutes=>({minutes,returnBps:up?3:-3,availableAt:t+minutes*MIN+1}))};
  r.labelSha=labelDigest(r);return r;
}
const past=Array.from({length:40},(_,i)=>row(100+i,i%2===0));
const target=row(151).forecast,holdout=Array.from({length:35},(_,i)=>row(150+i,i%2===0));
let n=0; function check(a,b){assert.deepEqual(a,b);n++;}
const q=calibrate(target,past,c);
check(q.status,"experimental_calibration_only");check(q.productionEligible,false);check(q.paths.length,7);
check(q.paths[0].calibratedUpFraction,.5);check(q.paths[0].lowerBps,-3);check(q.paths[0].upperBps,3);
check(calibrate(target,past.slice(0,29),c).status,"insufficient_calibration_days");
check(calibrate(row(151,true,.1).forecast,past,c).paths[0].calibratedUpFraction,null);
check(calibrate(target,[...past,row(150)],c).status,"calibration_input_or_split_invalid");
check(calibrate(target,[...past,past.at(-1)],c).status,"calibration_input_or_split_invalid");
let bad=structuredClone(past);bad[0].labels[0].availableAt=bad[0].forecast.decisionAt;
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
bad=structuredClone(past);bad[0].forecast.protocolSha=sha("f");
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
bad=structuredClone(past);bad[0].availability="modeled";
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
bad=structuredClone(past);bad[0].forecast.recordedAt+=MIN;
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
check(assessHoldout(past,holdout,c,199*DAY).status,"holdout_not_mature_or_calibration_insufficient");
check(assessHoldout(past,holdout.slice(0,29),c,200*DAY).status,"insufficient_holdout_days");
const a=assessHoldout(past,holdout,c,200*DAY);
check(a.status,"descriptive_holdout_only");check(a.productionEligible,false);check(a.paths[0].pairedProbabilityDays,35);
check(a.paths[0].pairedCalibratedBrier,.25);
assert(a.paths[0].pairedRawBrier>a.paths[0].pairedCalibratedBrier);n++;
check(a.paths[0].rawCoverage,0);check(a.paths[0].expandedCoverage,1);check(a.paths[0].rawMeanWidthBps,2);check(a.paths[0].expandedMeanWidthBps,6);
check(assessHoldout(past,[past[0],...holdout],c,200*DAY).status,"holdout_input_or_split_invalid");
bad=structuredClone(holdout);bad[0].forecastSha=sha("f");
check(assessHoldout(past,bad,c,200*DAY).status,"holdout_input_or_split_invalid");
check(assessHoldout(past,Array.from({length:35},(_,i)=>row(150+i,i%2===0,.1)),c,200*DAY).paths[0].pairedRawBrier,null);
bad=structuredClone(past);bad[0].labels[0].returnBps=42;
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
bad=structuredClone(past);bad[0].forecast.paths[0].upFraction=.3;
check(calibrate(target,bad,c).status,"calibration_input_or_split_invalid");
console.log("AURUM calibration assertions passed:",n);
