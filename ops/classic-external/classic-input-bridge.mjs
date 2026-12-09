// The candle evaluator supplies market observations, not product selections.
// Compose the two private original-source inputs without granting execution.
const versionPattern=/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const clockPattern=/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/;
const hex=/^[a-f0-9]{64}$/;
const record=v=>v && typeof v==='object' && !Array.isArray(v);
const time=v=>typeof v==='string' && clockPattern.test(v)?Date.parse(v):NaN;
const sameKeys=(v,expected)=>record(v) && Object.keys(v).length===expected.length &&
  expected.every(k=>Object.hasOwn(v,k));

function validIsin(s) {
  if(typeof s!=='string'||!/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(s))return false;
  const digits=Array.from(s,c=>/[A-Z]/.test(c)?String(c.charCodeAt(0)-55):c).join('');
  let sum=0,double=false;
  for(let i=digits.length-1;i>=0;i--,double=!double){
    const x=Number(digits[i])*(double?2:1);sum+=x>9?x-9:x;
  }
  return sum%10===0;
}
async function sha256(text) {
  const bytes=new TextEncoder().encode(text);
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),
    n=>n.toString(16).padStart(2,'0')).join('');
}

export function classicProductBindingReady(env) {
  return !!env.CLASSIC_PRODUCTS && typeof env.CLASSIC_PRODUCTS_VERSION==='string' &&
    versionPattern.test(env.CLASSIC_PRODUCTS_VERSION) &&
    typeof env.CLASSIC_PRODUCTS_TOKEN==='string' && env.CLASSIC_PRODUCTS_TOKEN.length>=32;
}

// Private provider service; no Render request, no fallback to stored charts,
// no caller-supplied product prices. A missing binding is an actual blocker.
export async function readClassicProductInput(env,scheduledTime,heldIsins,clock=Date.now) {
  if(!classicProductBindingReady(env) || !Number.isSafeInteger(scheduledTime) ||
     scheduledTime<=0 || scheduledTime%60000 || !Array.isArray(heldIsins) ||
     heldIsins.length>8 || heldIsins.some(s=>!validIsin(s)))throw Error('classic product source unavailable');
  const held=[...new Set(heldIsins)].sort();
  const response=await env.CLASSIC_PRODUCTS.fetch('https://classic-products.internal/v1/observation',{
    method:'POST',redirect:'manual',
    headers:{'Content-Type':'application/json',Authorization:'Bearer '+env.CLASSIC_PRODUCTS_TOKEN,
      'X-Bob-Classic-Products-Version':env.CLASSIC_PRODUCTS_VERSION},
    body:JSON.stringify({scheduledTime,heldIsins:held})});
  if(!response.ok || response.headers.get('X-Bob-Classic-Products-Version')!==env.CLASSIC_PRODUCTS_VERSION)
    throw Error('classic product source unavailable');
  const body=await response.arrayBuffer();
  if(body.byteLength<2 || body.byteLength>1048576)throw Error('classic product input size');
  const input=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(body));
  const now=clock();
  if(!record(input) || input.scope!=='classic-original-product-source-v1' ||
     input.scheduledTime!==scheduledTime || !Number.isSafeInteger(input.capturedAt) ||
     input.capturedAt<scheduledTime || input.capturedAt>=scheduledTime+60000 || input.capturedAt>now ||
     typeof input.listJson!=='string' || !hex.test(input.listSha256) ||
     await sha256(input.listJson)!==input.listSha256)throw Error('classic product provenance');
  const list=JSON.parse(input.listJson);
  const uploaded=time(list?.listUploadedAt);
  if(!record(list) || list.listOrigin!=='degiro-screenshot' || !(uploaded<=input.capturedAt) ||
     !Array.isArray(list.products) || list.products.length<1 || list.products.length>12 ||
     list.products.some(p=>!record(p)||!validIsin(p.isin)))throw Error('classic product identity');
  const ids=list.products.map(p=>p.isin);
  if(new Set(ids).size!==ids.length)throw Error('duplicate classic product identity');
  if(list.listCorrection!=null){
    const c=list.listCorrection, corrected=time(c?.at);
    if(!record(c)||!hex.test(c.previousVersion)||!(uploaded<=corrected&&corrected<=input.capturedAt))
      throw Error('classic product correction provenance');
  }
  const expected=[...new Set([...ids,...held])];
  if(!sameKeys(input.quotes,expected) || expected.some(id=>{
    const q=input.quotes[id];
    return !record(q)||q.isin!==id||q.paperQuoteAccepted===true||q.paperSelectionOnly===true;
  }))throw Error('classic product coverage');
  // Keep the original terms, quotes and clocks, including explicit unavailable
  // observations. A capture time is never substituted for a bid/ask source time.
  return {products:list.products,quotes:input.quotes,issuerFx:input.issuerFx??null,
    evidence:{listSha256:input.listSha256,listUploadedAt:list.listUploadedAt,listIsins:ids,
      ...(list.listCorrection?{listCorrectionAt:list.listCorrection.at}:{}),
      capturedAt:input.capturedAt,sourceVersion:env.CLASSIC_PRODUCTS_VERSION}};
}

export async function composeClassicPacket(packet,productInput,profiles,project,selectProfiles,evaluate,opening) {
  if(!record(packet)||!record(productInput)||!record(productInput.evidence)||
     !Number.isSafeInteger(packet.now)||productInput.evidence.capturedAt>packet.now||
     packet.now-productInput.evidence.capturedAt>=60000)throw Error('classic product input expired');
  // The private, version-bound Python service uses the original account_market
  // and paper_quote functions; the existing static JS selector is unchanged.
  const projection=await project({now:packet.now,classicMarket:packet.classicMarket,
    monitoring:packet.monitoring,quotes:productInput.quotes,issuerFx:productInput.issuerFx});
  const exactSubset=ids=>Array.isArray(ids)&&new Set(ids).size===ids.length&&
    ids.every(id=>typeof id==='string'&&Object.hasOwn(productInput.quotes,id));
  if(!record(projection)||!sameKeys(projection.markets,profiles)||
     !sameKeys(projection.quotes,Object.keys(productInput.quotes))||
     !exactSubset(projection.observedQuoteIsins)||!exactSubset(projection.entryQuoteIsins)||
     projection.entryQuoteIsins.some(id=>!projection.observedQuoteIsins.includes(id)))
    throw Error('classic profile selection projection');
  // Admit only original, executable issuer-venue pairs for new entries.
  // Filtering BEFORE the original ranking avoids a high-ranked research-only
  // quote displacing an otherwise eligible lower-ranked product.
  const entryProducts=productInput.products.filter(p=>projection.entryQuoteIsins.includes(p.isin));
  const admitted=new Set(entryProducts.map(p=>p.isin));
  if(opening&&!admitted.size)throw Error('classic original executable issuer venue quote unavailable');
  const bundle={spots:packet.spots,history:{bars_by_tf:Object.fromEntries(
    Object.entries(packet.barRows).map(([tf,rows])=>[tf,rows.map(JSON.parse)]))}};
  const input={products:entryProducts,quotes:projection.quotes,bundle,now:packet.now,
    markets:Object.fromEntries(profiles.filter(p=>!Object.hasOwn(packet.monitoring,p))
      .map(p=>[p,projection.markets[p]]))};
  const selections=selectProfiles(input);
  const held=profiles.filter(p=>Object.hasOwn(packet.monitoring,p));
  if(held.length){
    // The original local writer uses the shared main selection for open cases.
    const main=evaluate({...input,market:packet.classicMarket},packet.now);
    for(const p of held)selections[p]=main;
  }
  if(!sameKeys(selections,profiles)||profiles.some(p=>!Array.isArray(selections[p]?.choices)))
    throw Error('classic profile selection incomplete');
  // Restrict *both* original candidate arrays; the model can consult either.
  // A paperOnly study label is not itself a non-executable quote (2x5m has
  // such labels); the independently checked raw venue proof decides.
  for(const p of profiles){
    const s=selections[p];
    for(const field of ['choices','researchCandidates']){
      if(!Object.hasOwn(s,field))continue;
      if(!Array.isArray(s[field]))throw Error('classic candidate shape');
      s[field]=s[field].filter(c=>record(c)&&admitted.has(c.isin)&&!c.indicative&&!c.estimated);
    }
  }
  return {...packet,quotes:productInput.quotes,selections,issuerFx:productInput.issuerFx,
    productInputEvidence:{...productInput.evidence,entryQuoteIsins:[...admitted]}};
}
