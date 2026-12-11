// Private handoff of an already committed paper evaluation. No provider calls.
let writtenForKey=null, lastBucket=-1;
const dayOf=t=>new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'}).format(t);
const positive=n=>typeof n==='number'&&Number.isFinite(n)&&n>0;
const sha=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
export async function retainLearningPair(db,result,now=Date.now()){
  const p=result?.learningPair,minute=result?.scheduledTime;
  if(!p||result.campaign!=='classic-model-price-20261210'||result.status!=='model-checked'||result.checked!==8||
     result.modelOnly!==true||result.realOrders!==false||!sha(result.receiptSha)||!sha(result.inputSha)||
     !Number.isSafeInteger(minute)||minute%60000||minute>now||now-minute>=60000||
     !['https://xaus.com/api/v1/spot?compact=1&currency=USD&unit=oz','https://xaus.com/api/v1/spot?compact=1','https://api.gold-api.com/price/XAU','https://api.gold-api.com/price/XAU/USD'].includes(p.goldSource)||
     !sha(p.key)||!positive(p.gold)||!positive(p.usdEur)||p.usdEur>=2||p.fxSource!=='BiQuote EUR/USD'||
     ![result.goldAt,result.fxAt].every(t=>Number.isSafeInteger(t)&&t<=now&&now-t<=60000)||
     Math.abs(result.goldAt-result.fxAt)>15000)return;
  const bucket=Math.floor(now/300000);
  if(lastBucket===bucket||writtenForKey===p.key)return;
  lastBucket=bucket;
  const sql=db.withSession('first-primary');
  const row=await sql.prepare("SELECT day,batch,payload FROM bob_classic_morning_research_v1 WHERE id=1").first();
  if(row?.day!==dayOf(now))return;
  const src=JSON.parse(row.payload||'null'),proof=src?.modelTermsRecovery;
  if(src?.scope!=='handset-membership-model-only'||src.executable!==false||src.realOrders!==false||
    proof?.key!==p.key||!sha(proof.receipt)||!proof.terms)return;
  if(src.learningLongPair?.receipt===proof.receipt&&src.learningLongPair?.key===p.key){writtenForKey=p.key;return;}
  const ids=Object.keys(proof.terms).filter(id=>{
    const t=proof.terms[id];return id===p.isin&&t?.checked===p.checked&&t.ko===p.ko&&t.strike===p.strike&&t.ratio===p.ratio&&src.items.some(x=>x.isin===id&&x.state!=='excluded-swiss-dots')&&
      t?.direction==='LONG'&&t.currency==='EUR'&&t.underlying==='XAU/USD'&&t.contractClockVersion===2&&
      t.termsBasis==='dated-issuer'&&t.termsDate===row.day&&t.validBefore===null&&Number.isSafeInteger(t.checked)&&
      dayOf(t.checked)===row.day&&t.checked<=Math.min(result.goldAt,result.fxAt)&&
      [t.ko,t.strike,t.ratio].every(positive)&&t.ko>=t.strike&&p.gold>t.ko;
  });
  if(!ids.length)return;
  const anchor={schema:'classic-live-long-pair-v1',key:p.key,receipt:proof.receipt,inputSha:result.inputSha,ledgerSha:result.receiptSha,
    observedAt:now,minute,gold:p.gold,goldSource:p.goldSource,goldAt:result.goldAt,usdEur:p.usdEur,fxAt:result.fxAt,fxSource:p.fxSource,ids};
  const upd=await sql.prepare("UPDATE bob_classic_morning_research_v1 SET payload=json_set(payload,'$.learningLongPair',json(?)) WHERE id=1 AND day=? AND batch=? AND payload=? AND (SELECT digest FROM bob_handset_runs_v1 ORDER BY rowid DESC LIMIT 1)=?")
      .bind(JSON.stringify(anchor),row.day,row.batch,row.payload,proof.receipt).run();
  if(upd.meta?.changes===1)writtenForKey=p.key;
}
