export default async () => {
  // Management read only: no Worker invocation, Render call, D1 write or booking.
  const root="/accounts/"+accountId+"/workers/durable_objects/namespaces";
  const fail=(reason)=>({status:"unavailable",reason,source:"cloudflare-classic-model-ledger",realOrders:false,readOnly:true});
  const ns=await cloudflare.request({method:"GET",path:root,query:{per_page:100}});
  const matches=ns.result.filter(x=>x.script==="bob-classic-paper"&&x.class==="ClassicLedger"&&x.use_sqlite===true);
  if(matches.length!==1)return fail("ambiguous-ledger-namespace");
  const path=root+"/"+matches[0].id;
  const objects=await cloudflare.request({method:"GET",path:path+"/objects",query:{limit:10}});
  const active=objects.result.filter(x=>x.hasStoredData===true);
  if(active.length!==1||objects.result.length>=10)return fail("ambiguous-ledger-object");
  const response=await cloudflare.request({method:"POST",path:path+"/query/v2",body:{
    durable_object_id:active[0].id,queries:[
      {sql:"SELECT s.minute,s.sha,s.payload,r.sha,r.prior_sha,r.receipt FROM mp_state s LEFT JOIN mp_receipts r ON s.minute=r.minute WHERE s.id=1"},
      {sql:"SELECT COUNT(*) FROM mp_events"}
    ]
  }});
  const [state,eventCount]=response.result.results;
  if(state.rows.length!==1||eventCount.rows.length!==1)return fail("missing-ledger-state");
  const [minute,sha,payload,receiptSha,priorSha,receipt]=state.rows[0];
  const a=JSON.parse(payload),r=receipt?JSON.parse(receipt):null;
  const hex=x=>typeof x==="string"&&/^[a-f0-9]{64}$/.test(x);
  const profiles=["trend800nov","normal1000nov","ema3000nov","noema5000nov","trend1000dec","normal1000dec","early1000dec","early5m1000nov"];
  const capitals=[800,1000,3000,5000,1000,1000,1000,1000];
  const now=Date.now(),finite=x=>typeof x==="number"&&Number.isFinite(x);
  if(a.campaign!=="classic-model-price-20261210"||a.version!=="intrinsic-paper-v1"||a.modelOnly!==true||a.realOrders!==false||
     !Number.isSafeInteger(minute)||minute%60000!==0||minute>now+5000||a.lastMinute!==minute||
     !hex(sha)||receiptSha!==sha||!r||r.receiptSha!==sha||r.priorSha!==priorSha||r.checked!==8||
     !hex(r.inputSha)||!hex(r.eventSha)||(priorSha!==null&&!hex(priorSha))||
     !a.accounts||Object.keys(a.accounts).length!==8)return fail("campaign-or-receipt-mismatch");
  const rows=[];
  for(let i=0;i<profiles.length;i++){
    const p=profiles[i],x=a.accounts[p];
    if(!x||x.profile!==p||x.initialCapital!==capitals[i]||![x.cash,x.realized,x.fees,x.openingEquity,x.checkedAt,x.lastGoldAt].every(finite)||
       (x.equity!==null&&!finite(x.equity))||![x.entries,x.exits,x.unknown].every(n=>Number.isSafeInteger(n)&&n>=0)||
       x.exits>x.entries||x.checkedAt<minute||x.checkedAt>now+5000||x.lastGoldAt>x.checkedAt||
       x.lastGoldAt!==r.goldAt||typeof x.status!=="string")return fail("account-control-mismatch");
    rows.push({profile:p,initialCapital:x.initialCapital,cash:x.cash,equity:x.equity,realized:x.realized,fees:x.fees,
      entries:x.entries,exits:x.exits,unknown:x.unknown,positionOpen:x.position!==null,
      status:x.status,reason:x.reason,checkedAt:x.checkedAt});
  }
  const events=eventCount.rows[0][0];
  if(!Number.isSafeInteger(events)||events<0)return fail("invalid-event-count");
  const noTrades=events===0&&rows.every(x=>x.entries===0&&x.exits===0&&x.unknown===0&&!x.positionOpen&&x.cash===x.initialCapital&&x.equity===x.initialCapital&&x.realized===0&&x.fees===0);
  const parts=Object.fromEntries(new Intl.DateTimeFormat("en-GB",{timeZone:"Europe/Zurich",weekday:"short",hour:"2-digit",minute:"2-digit",hourCycle:"h23"}).formatToParts(now).map(x=>[x.type,x.value]));
  const localMinutes=Number(parts.hour)*60+Number(parts.minute);
  const inWindow=!["Sat","Sun"].includes(parts.weekday)&&localMinutes>=480&&localMinutes<1320;
  const maxAgeSeconds=Math.max(...rows.map(x=>(now-x.checkedAt)/1000));
  const ageSeconds=Math.max(0,(now-minute)/1000);
  const status=!inWindow?"outside-user-window":maxAgeSeconds>120||ageSeconds>180?"stale":"current";
  return {schema:"classic-model-ledger-status-v1",source:"cloudflare-classic-model-ledger",campaign:a.campaign,
    status,legacyRenderAuthority:false,readOnly:true,modelOnly:true,realOrders:false,
    observedAt:new Date(now).toISOString(),lastMinute:new Date(minute).toISOString(),receiptSha:sha,
    priorSha,checked:rows.length,priceCount:r.priceCount,ageSeconds,maxAgeSeconds,events,
    accounting:noTrades?"flat-zero-events-reconciled":"requires-event-reconciliation",
    naturalFillVerified:false,brokerFillVerified:false,netProductReturnsVerified:false,
    rows};
};
