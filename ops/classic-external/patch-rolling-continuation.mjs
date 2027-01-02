// Bob owner instruction 2026-12-15: rolling continuation in EXISTING single writer.
// This patch is for the exact active model-price-ledger.mjs module, not the old branch.
export const expectedBaseSha256="1aae8baaef1c7fb81d2746eb9629dc1286f6a6e038f31b9dc5f3be6c262b7165";
export function rollingContinuation(state,minute){
 const ids=["trend800nov","normal1000nov","ema3000nov","noema5000nov","trend1000dec","normal1000dec","early1000dec","early5m1000nov"];
 const capital=[800,1000,3000,5000,1000,1000,1000,1000];
 const DAY=86400000;
 if(!state)return {state,extensions:[]};
 if(state.campaign!=="classic-model-price-20261210"||state.version!=="intrinsic-paper-v1"||state.modelOnly!==true||state.realOrders!==false||!Number.isSafeInteger(minute)||minute%60000!==0||!Number.isSafeInteger(state.startAt)||!Number.isSafeInteger(state.lastMinute)||state.startAt>state.lastMinute||state.lastMinute>=minute||Object.keys(state.accounts??{}).length!==8)throw Error("continuation identity");
 const stateCopy=JSON.parse(JSON.stringify(state)),extensions=[];
 const target=minute+30*DAY;
 for(let i=0;i<ids.length;i++){
  const profile=ids[i],a=stateCopy.accounts[profile];
  if(!a||a.profile!==profile||a.initialCapital!==capital[i]||!Number.isSafeInteger(a.endAt)||a.endAt<=state.startAt||![a.cash,a.realized,a.fees].every(Number.isFinite)||!Object.hasOwn(a,"position"))throw Error("continuation account");
  if(a.endAt>minute+7*DAY||a.position!==null)continue;
  extensions.push({profile,previousEndAt:a.endAt,endAt:target,effectiveMinute:minute,policy:"owner-rolling-30d-20261215"});
  a.endAt=target;
 }
 return {state:stateCopy,extensions};
}

export function patchLiveLedger(source) {
  const replace=(old,replacement)=>{
    if(source.split(old).length!==2)throw Error("unexpected live module anchor");
    source=source.replace(old,replacement);
  };
  replace("export async function modelPriceTick(",rollingContinuation.toString()+"\nexport async function modelPriceTick(");
  replace("  const ends=state?Object.fromEntries(Object.entries(state.accounts).map(([p,a])=>[p,a.endAt])):originalClassicEnds(sample.now);",
    "  const continuation=rollingContinuation(state,scheduledTime);\n  const modelState=continuation.state;\n  const ends=modelState?Object.fromEntries(Object.entries(modelState.accounts).map(([p,a])=>[p,a.endAt])):originalClassicEnds(sample.now);");
  replace("callModel({state,ends,scheduledTime,sample,terms,fx:fxValue})","callModel({state:modelState,ends,scheduledTime,sample,terms,fx:fxValue})");
  replace("plan.state.accounts?.[p]?.checkedAt===sample.now&&Object.hasOwn(plan.events,p)","plan.state.accounts?.[p]?.checkedAt===sample.now&&plan.state.accounts[p].endAt===ends[p]&&Object.hasOwn(plan.events,p)");
  replace("const inputSha=await digest(JSON.stringify({sample,terms,fx:fxValue}));","const inputSha=await digest(JSON.stringify({sample,terms,fx:fxValue,...(continuation.extensions.length?{deadlineExtensions:continuation.extensions}:{})}));");
  replace("eventSha,inputSha};","eventSha,inputSha,...(continuation.extensions.length?{deadlineExtensions:continuation.extensions}:{})};");
  return source;
}
