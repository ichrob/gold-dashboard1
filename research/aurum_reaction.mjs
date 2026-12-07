/* AURUM observed cross-market reaction fingerprint; pure, bounded, shadow-only. No acquisition, broker, network or Render. */
const MIN=60000,DAY=86400000,HORIZONS=[5,15,30],FACTORS=["dollar","yield","silver","futures"],KEYS=["gold","dollar","yield","silver","futures"],MAX_DAYS=365,MIN_DAYS=30;
const UNITS={"gold":"price","dollar":"price","yield":"percent","silver":"price","futures":"price"};
function observedSnapshot(series,specs,decisionAt){
  if(!Number.isSafeInteger(decisionAt)||decisionAt<32*MIN||decisionAt%MIN)throw Error("invalid observed decision clock");
  if(!series||!specs)throw Error("independent source specs required");
  const anchor=decisionAt-2*MIN,values={},provenance={};
  for(const key of KEYS){
    const rows=series[key],spec=specs[key];
    if(!spec||typeof spec.instrument!=="string"||!spec.instrument||typeof spec.source!=="string"||!spec.source||spec.unit!==UNITS[key]||!Array.isArray(rows)||rows.length!==31)throw Error("missing factor or invalid source identity/unit");
    if(key==="gold"&&spec.instrument!=="XAU/USD")throw Error("incorrect gold instrument");
    // The upstream owner must verify the instrument IDs, units, rights and
    // evidence of these observed original availability times independently.
    const contract=key==="futures"?rows[0]?.contract:null;
    if(key==="futures"&&(typeof contract!=="string"||!contract||contract.length>80))throw Error("specific futures contract required");
    for(let i=0;i<rows.length;i++){
      const row=rows[i],t=anchor-(30-i)*MIN;
      if(!row||row.instrument!==spec.instrument||row.source!==spec.source||row.unit!==spec.unit||
         row.openTime!==t||!Number.isSafeInteger(row.availableAt)||row.availableAt<t+MIN||row.availableAt>t+2*MIN||row.availableAt>decisionAt||
         row.isOpen!==false||row.estimated===true||row.providerIsOpen===true||
         !Number.isFinite(row.close)||row.close<=0||
         key==="futures"&&row.contract!==contract)throw Error("factor unavailable, revised, misaligned or contract roll");
    }
    const c=rows[30].close;
    values[key]=HORIZONS.map(h=>key==="yield"?(c-rows[30-h].close)*100:(c/rows[30-h].close-1)*10000);
    if(!values[key].every(x=>Number.isFinite(x)&&Math.abs(x)<1e5))throw Error("invalid factor movement");
    provenance[key]={instrument:spec.instrument,source:spec.source,unit:spec.unit,...(contract?{contract}:{})};
  }
  return {version:"aurum-reaction-v1",decisionAt,anchor,values,provenance,availability:"observed_only",productionEligible:false};
}

function validateSnapshot(s,specs){
  if(s?.version!=="aurum-reaction-v1"||s.availability!=="observed_only"||s.productionEligible!==false||!Number.isSafeInteger(s.decisionAt)||s.decisionAt%MIN||s.anchor!==s.decisionAt-2*MIN)throw Error("invalid reaction snapshot");
  for(const key of KEYS){
    const p=s.provenance?.[key],spec=specs[key],v=s.values?.[key];
    if(!spec||!p||p.instrument!==spec.instrument||p.source!==spec.source||p.unit!==spec.unit||p.unit!==UNITS[key]||key==="futures"&&(typeof p.contract!=="string"||!p.contract)||!Array.isArray(v)||v.length!==HORIZONS.length||v.some(x=>!Number.isFinite(x)||Math.abs(x)>=1e5))throw Error("invalid or mixed snapshot identity");
  }
}

function solveSystem(a,b){
  const n=b.length,m=a.map((row,i)=>[...row,b[i]]);
  for(let i=0;i<n;i++){
    let pivot=i;
    for(let j=i+1;j<n;j++)if(Math.abs(m[j][i])>Math.abs(m[pivot][i]))pivot=j;
    if(Math.abs(m[pivot][i])<1e-10)throw Error("singular reaction fit");
    [m[i],m[pivot]]=[m[pivot],m[i]];
    const d=m[i][i];for(let k=i;k<=n;k++)m[i][k]/=d;
    for(let j=0;j<n;j++)if(j!==i){const c=m[j][i];for(let k=i;k<=n;k++)m[j][k]-=c*m[i][k];}
  }
  return m.map(r=>r[n]);
}

function fitReaction(current,history,specs){
  const blocked=reason=>({version:"aurum-reaction-v1",status:reason,action:"WAIT",productionEligible:false});
  if(!Array.isArray(history)||history.length>MAX_DAYS)return blocked("history_budget");
  try{
    validateSnapshot(current,specs);
    const days=new Set(),samples=[];
    const day=Math.floor(current.decisionAt/DAY),minute=current.decisionAt%DAY;
    for(const r of history){
      validateSnapshot(r,specs);
      const d=Math.floor(r.decisionAt/DAY);
      if(d>=day||r.decisionAt>=current.decisionAt||days.has(d))throw Error("future or duplicate day");
      days.add(d);
      // Match a fixed UTC minute (no selecting past samples based on outcomes).
      // DST/session effects need independent validation in later studies.
      if(r.decisionAt%DAY===minute)samples.push(r);
    }
    if(samples.length<MIN_DAYS)return {...blocked("insufficient_aligned_days"),distinctDays:samples.length};
    const n=samples.length;
    const results=HORIZONS.map((minutes,h)=>{
      const stats=FACTORS.map(key=>{
        const v=samples.map(r=>r.values[key][h]),mean=v.reduce((s,x)=>s+x,0)/n;
        return {mean,sd:Math.sqrt(v.reduce((s,x)=>s+(x-mean)**2,0)/(n-1))};
      });
      if(stats.some(x=>!Number.isFinite(x.sd)||x.sd<1e-6))throw Error("insufficient factor variation");
      const x=row=>[1,...FACTORS.map((key,i)=>Math.max(-4,Math.min(4,(row.values[key][h]-stats[i].mean)/stats[i].sd)))];
      const xs=samples.map(x),ys=samples.map(r=>r.values.gold[h]),p=FACTORS.length+1;
      const a=Array.from({length:p},(_,i)=>Array.from({length:p},(_,j)=>xs.reduce((s,v)=>s+v[i]*v[j],0)+(i===j&&i>0?1:0)));
      const b=Array.from({length:p},(_,i)=>xs.reduce((s,v,j)=>s+v[i]*ys[j],0));
      const coefficients=solveSystem(a,b),predict=row=>x(row).reduce((s,v,i)=>s+v*coefficients[i],0);
      const expected=predict(current),actual=current.values.gold[h],residual=actual-expected;
      const residualScale=Math.sqrt(samples.reduce((s,r,j)=>s+(ys[j]-predict(r))**2,0)/(n-p));
      // Avoid a falsely certain score for an exactly fitted synthetic/model case.
      if(!Number.isFinite(residualScale)||residualScale<1e-3)throw Error("insufficient residual variance");
      const z=residual/residualScale;
      const extrapolated=FACTORS.some((key,i)=>Math.abs((current.values[key][h]-stats[i].mean)/stats[i].sd)>4);
      return {minutes,expectedContextBps:expected,actualGoldBps:actual,residualBps:residual,residualScore:z,extrapolated,coefficientsBpsPerSD:Object.fromEntries(FACTORS.map((key,i)=>[key,coefficients[i+1]])),reaction:extrapolated?"OUT_OF_RANGE":z>1.5?"STRONGER_THAN_CONTEXT":z< -1.5?"WEAKER_THAN_CONTEXT":"WITHIN_CONTEXT"};
    });
    return {version:"aurum-reaction-v1",status:"descriptive_observed_reaction",action:"WAIT",productionEligible:false,calibrated:false,decisionAt:current.decisionAt,distinctDays:n,news:"not_included",results,fingerprint:results.map(r=>r.extrapolated?null:Math.tanh(r.residualScore/2))};
  }catch(e){return blocked("reaction_input_or_fit_invalid");}
}
export {MIN,DAY,HORIZONS,KEYS,observedSnapshot,fitReaction};
