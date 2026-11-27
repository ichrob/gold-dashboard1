/* Two-stage, read-only product stop assistant. Never issues broker orders or approves trades. */
(function(root){
 'use strict';
 const positive=v=>typeof v==='number'&&Number.isFinite(v)&&v>0;
 const atMs=v=>typeof v==='string'&&/(?:Z|[+-]\d{2}:\d{2})$/.test(v)?Date.parse(v):NaN;
 const recent=(v,now,age)=>Number.isFinite(atMs(v))&&now>=atMs(v)&&now-atMs(v)<=age;
 const side=x=>x==='LONG'||x==='SHORT';
 function eligibleQuoteSources(q,isin,now=Date.now(),currency='EUR'){
  if(!q||q.isin!==isin||q.productVerified!==true||q.sourceDisabled
    ||q.metadata?.status!==1||q.metadata?.tradingHalted===true) return [];
  if(!['EUR','CHF'].includes(currency))return [];
  const candidates=[];
  const native=q.nativeChartEvidence?.currency===currency?{...q.nativeChartEvidence,isin,bidAt:q.nativeChartEvidence.pointAt,askAt:q.nativeChartEvidence.pointAt,source:q.nativeChartEvidence.source||q.source||'SG · CHF-Chart',priceKind:'issuer-chart',isExecutableQuote:false,degiroExecutable:false}:null;
  for(const [origin,row] of [['issuer',q],['comdirect',q.secondaryQuote],
    ['analysis',q.analysisQuote],['swissquote',q.thirdQuote],['native-chart',native]]){
   if(!row||row.isin!==isin||row.currency!==currency||!positive(row.bid)
      ||!positive(row.ask)||row.ask<row.bid||!recent(row.bidAt,now,90000)
      ||!recent(row.askAt,now,90000)||row.delayed===true||row.estimated===true
      ||!String(row.source||'').trim()||['calculated','unavailable'].includes(row.priceKind)) continue;
   // A native issuer orderable quote and a secondary market observation are
   // different evidence. Neither is an authenticated DEGIRO execution.
   if(origin==='issuer'&&q.found!==true) continue;
   const issuer=origin==='issuer'&&q.found===true&&row.isExecutableQuote===true
     &&!q.sourceFailure&&!q.quoteFailureCode&&!q.sourceFailureCode
     &&row.priceKind!=='issuer-chart'&&row.priceKind!=='research'&&row.researchOnly!==true;
   if(origin!=='issuer'&&(row.isExecutableQuote!==false||row.degiroExecutable!==false)) continue;
   if(origin==='issuer'&&!issuer&&row.isExecutableQuote!==false) continue;
   candidates.push({isin,currency,bid:row.bid,ask:row.ask,at:row.bidAt,askAt:row.askAt,
     source:row.source,venue:row.venue||'',origin,kind:issuer?'issuer':'research',chart:row.priceKind==='issuer-chart',
     delayed:false,error:false,degiroExecutable:false});
  }
  // Latest original bid clock wins; prefer a native issuer quote on equal time.
  candidates.sort((a,b)=>atMs(b.at)-atMs(a.at)||
    Number(b.kind==='issuer')-Number(a.kind==='issuer'));
  return candidates;
 }
 // Every provider contributes only its OWN independently sourced timestamps.
 // Pairwise differences are observations, not proofs of executable broker quotes.
 function compareQuoteSources(q,isin,now=Date.now(),currency='EUR'){
  const quotes=eligibleQuoteSources(q,isin,now,currency);
  const comparisons=[];
  for(let i=0;i<quotes.length;i++)for(let j=i+1;j<quotes.length;j++){
   const left=quotes[i],right=quotes[j];
   const bidGap=Math.abs(atMs(left.at)-atMs(right.at));
   const askGap=Math.abs(atMs(left.askAt)-atMs(right.askAt));
   if(bidGap>30000||askGap>30000||
      Math.abs(atMs(left.at)-atMs(left.askAt))>30000||
      Math.abs(atMs(right.at)-atMs(right.askAt))>30000)continue;
   const bidDifference=Number((left.bid-right.bid).toFixed(6));
   const askDifference=Number((left.ask-right.ask).toFixed(6));
   const bidPct=Math.abs(bidDifference)/Math.max(left.bid,right.bid)*100;
   const askPct=Math.abs(askDifference)/Math.max(left.ask,right.ask)*100;
   comparisons.push({sources:[left.source,right.source],origins:[left.origin,right.origin],
    bidDifference,askDifference,clockGapSeconds:Math.max(bidGap,askGap)/1000,
    sameVenue:!!left.venue&&left.venue===right.venue,divergent:Math.max(bidPct,askPct)>1});
  }
  return {isin,quotes,comparisons,automaticOrder:false,degiroExecutable:false};
 }
 function selectQuote(q,isin,now=Date.now(),currency='EUR'){
  const comparison=compareQuoteSources(q,isin,now,currency);
  return comparison.quotes.length?{...comparison.quotes[0],comparison}:null;
 }
 function evaluate({product,stopGold,targetGold,spots,quote,now=Date.now()}={}){
  const unavailable=(reason)=>({available:false,stage:'unavailable',reason,
    model:null,observed:null,degiroExecutable:false,automaticOrder:false});
  if(!product||!side(product.direction)||!['EUR','CHF'].includes(product.currency)
    ||product.simpleSpotTurbo!==true||product.referenceConfirmed!==true
    ||!positive(stopGold)||!positive(targetGold))
    return unavailable('Bestätigtes einfaches EUR-/CHF-Gold-Spot-Turbo und Gold-Stopp-/Zielplan fehlen.');
  const calc=root.BobTradeProduct;
  if(!calc)return unavailable('Produktrechner nicht geladen.');
  const stop=calc.price(product,stopGold),target=calc.price(product,targetGold);
  // A tightened stop may be above the purchase price and deliberately lock
  // in profit. Requiring stop < entry would wrongly disable monitoring then.
  // The independent essentials are positive product prices and stop < target.
  if(!stop?.available||!target?.available||!(stop.price<target.price))
    return unavailable('Stopp/Ziel im Produktkurs nicht verlässlich berechenbar (Produktbedingungen oder KO prüfen).');
  const result={available:true,stage:'waiting-market',reason:'Aktuelle Gold-/FX-Referenz fehlt.',
    stopEur:stop.price,targetEur:target.price,currency:product.currency,
    model:null,observed:null,degiroExecutable:false,automaticOrder:false};
  const fx=spots?.[product.currency==='CHF'?'usd_chf_meta':'usd_eur_meta'],stamp=spots?.spot_price_as_of;
  if(spots?.is_genuine_xauusd_spot===true&&!spots?.spot_error
     &&recent(stamp,now,60000)&&positive(spots.xaus)
     &&positive(fx?.rate)&&!fx?.error&&recent(fx?.fetchedAt,now,90000)){
   const updated=calc.withFx(product,spots,now);
   if(updated?.fxDetails?.delayed===false){
    const st=calc.price(updated,stopGold),tg=calc.price(updated,targetGold),
      current=calc.price(updated,spots.xaus);
    if(st.available&&tg.available&&current.available&&st.price<tg.price){
     const room=Math.max(0,product.entry-st.price);
     const boundary=Math.max(room*0.2,0.01);
     const signal=current.price<=st.price?'model-stop-zone':
       current.price-st.price<=boundary?'model-stop-near':
       current.price>=tg.price?'model-target-zone':'model-ok';
     result.model={signal,currency:product.currency,price:current.price,stopEur:st.price,targetEur:tg.price,
       spotAt:stamp,fxFetchedAt:fx.fetchedAt,
       note:'Nur theoretisch: gleicher Gold-Spot-Datensatz, aktuelle FX-Abrufzeit, konstante Produktannahmen. Keine bestätigte Ausführung.'};
     result.stopEur=st.price;result.targetEur=tg.price;
     result.stage=signal;
     result.reason='Produktwert aus Gold und FX geschätzt; keine Orderauslösung.';
    }
   }
  }
  if(quote?.isin===product.isin&&(quote.currency||'EUR')===product.currency&&quote.kind==='issuer'&&
     positive(quote.bid)&&positive(quote.ask)&&quote.ask>=quote.bid
     &&recent(quote.at,now,90000)&&recent(quote.askAt,now,90000)
     &&quote.error!==true&&quote.delayed!==true){
   // Only compare the issuer bid against stop/target levels when current
   // Spot AND FX have independently qualified this scenario. An old FX
   // assumption must never transform an issuer price into a stop alert.
   const signal=!result.model?'issuer-price-only':
     quote.bid<=result.stopEur?'issuer-stop-observed':
     quote.bid>=result.targetEur?'issuer-target-observed':'issuer-ok';
   result.observed={signal,bid:quote.bid,at:quote.at,source:quote.source,
     note:'Datierte Anbieterbeobachtung, kein DEGIRO-Brokerkurs und keine garantierte Orderausführung.'};
   result.stage=signal;
   result.reason=result.model?
     'Originalanbieter-Kurs gegen den aktuellen Modellstopp geprüft; bei Schwellenüberschreitung DEGIRO selbst kontrollieren.':
     'Originalanbieter-Geldkurs vorhanden, aber ohne aktuellen Gold-/FX-Modellstopp keine Schwellenbestätigung.';
  }
  // Research-only quotes deliberately never promote to "issuer observed".
  return result;
 }
 /** Only current model + original Spot/FX evidence may form an offline
  * simulation proposal. The payload is NEVER an executable quote/order. */
 function simulationDraft({product,stopGold,targetGold,spots,quote,now=Date.now()}={}){
  const model=evaluate({product,stopGold,targetGold,spots,quote,now});
  const quantity=product?.quantity;
  const stop=model?.model?.stopEur;
  const cents=typeof stop==='number'?Math.floor(stop*100+1e-8):0;
  if(product?.currency!=='EUR'||!model?.model||
     !/^[A-Z]{2}[A-Z0-9]{10}$/.test(product?.isin||'')||
     !Number.isSafeInteger(quantity)||quantity<1||quantity>1000000||
     !Number.isSafeInteger(cents)||cents<1||cents>100000000||
     !Number.isFinite(now)||now<=0)
    return {available:false,reason:'Kein aktueller EUR-Modellstopp mit gültiger ISIN, ganzer Stückzahl und frischen Gold-/FX-Daten.'};
  return {available:true,isin:product.isin,quantity,stopEur:cents/100,
    raw:['BOB-STOP/1',product.isin,'EUR',quantity,(cents/100).toFixed(2),Math.trunc(now)].join('|'),
    source:'Bob-Modell · keine DEGIRO-Ausführung',timestamp:now,
    automaticOrder:false,degiroExecutable:false};
 }
 /** Read-only comparison with a user-reported existing SELL stop.
  * The result is a model observation, never an executable broker instruction. */
 function compareProtection({product,stopGold,targetGold,spots,quote,now=Date.now(),
   existingStop=null,noExistingStop=false}={}){
  const out=(status,reason,extra={})=>({status,reason,...extra,automaticOrder:false,degiroExecutable:false});
  const validPrevious=typeof existingStop==='number'&&positive(existingStop);
  if(!product||product.currency!=='EUR'||!/^[A-Z]{2}[A-Z0-9]{10}$/.test(product.isin||'')||
    !Number.isSafeInteger(product.quantity)||product.quantity<1)
   return out('unavailable','Bestätigte EUR-Position mit ganzer Stückzahl fehlt.');
  if((existingStop!==null&&!validPrevious)||(!validPrevious&&!noExistingStop)||(validPrevious&&noExistingStop))
   return out('unknown-existing','Offene Verkaufsstopps selbst prüfen und bisherigen Stop oder ausdrücklich keinen Stop angeben.');
  const model=evaluate({product,stopGold,targetGold,spots,quote,now});
  if(!model.model||!model.observed||model.observed.signal!=='issuer-ok')
   return out('unavailable','Frischer Modellstopp und unverletzte Anbieter-Kursschwellen erforderlich; DEGIRO separat prüfen.');
  const next=Math.floor(model.model.stopEur*100+1e-8)/100;
  const bid=model.observed.bid;
  if(!positive(next)||next>=bid||next>=model.model.price)
   return out('unavailable','Modellstopp liegt nicht unter den aktuellen beobachteten und modellierten Produktwerten.');
  const extra={isin:product.isin,currency:'EUR',quantity:product.quantity,modelStop:next,
   existingStop:validPrevious?existingStop:null,issuerBid:bid,issuerAt:model.observed.at};
  if(validPrevious&&existingStop>=bid)
   return out('review-existing','Gemeldeter bisheriger Stop liegt am oder über dem Anbieter-Geldkurs; tatsächlichen Orderstatus prüfen.',extra);
  if(validPrevious&&next<=existingStop)
   return out('unchanged','Modellstopp verbessert den gemeldeten Schutz nicht. Keine Anpassung vorgeschlagen.',extra);
  return out(validPrevious?'tighter-model':'initial-model',
   (validPrevious?'Modellstopp höher als gemeldeter Stop. ':'Erster Modellstopp; kein offener Stop vom Nutzer gemeldet. ')+
   'Tatsächlichen Brokerkurs, Orderstatus und Menge selbst prüfen.',extra);
 }
 function instructions({isin,quantity,stopEur,currency='EUR'}={}){
  if(!/^[A-Z]{2}[A-Z0-9]{10}$/.test(isin||'')||
     !Number.isSafeInteger(quantity)||quantity<=0||!positive(stopEur)||!['EUR','CHF'].includes(currency))
     return {available:false,reason:'ISIN, ganze Stückzahl und bestätigter Produkt-Modell-Stopp fehlen. Brokerkurs separat prüfen.'};
  return {available:true,isin,quantity,stopEur,currency,
   steps:[
    '1. DEGIRO öffnen, im Portfolio die exakt gleiche ISIN und die gehaltene Stückzahl prüfen.',
    '2. Falls für dieses Produkt unterstützt: VERKAUFEN wählen und den verfügbaren Stopp-Ordertyp prüfen.',
    '3. Produkt-Stopp als Orientierung verwenden. Den aktuellen DEGIRO-Geldkurs, Trigger und ggf. Stop-Limit selbst prüfen; ein Stop-Limit kann unausgeführt bleiben.',
    '4. Stückzahl, Währung, Börsenplatz und Orderbedingungen kontrollieren und den Auftrag ausschließlich selbst bestätigen.',
    '5. Im DEGIRO-Orderstatus prüfen, ob der Schutzauftrag tatsächlich angenommen wurde. Bob kann dies nicht bestätigen.'
   ],note:'Modellpreis ist kein ausführbarer Kurs. Knock-out, Handelsunterbrechung und Kurslücken können die Ausführung verhindern.'};
 }
 let panel=null,latestInfo=null,protectionIdentity=null;
 function update(info){
  if(typeof document==='undefined')return;
  const stopPanel=document.getElementById('stopPanel');
  if(!stopPanel)return;
  const {product,stopGold,targetGold,spots,quote,now=Date.now()}=info||{};
  if(!panel){
   panel=document.createElement('section');panel.id='bobTwoStageStop';panel.style.cssText='border:1px solid #cbd5e1;border-radius:12px;padding:12px;margin:12px 0;';
   panel.innerHTML='<h4>Zweistufiger Produkt-Stopp · ohne automatische Orders</h4><p data-stop-stage role="status"></p><p data-stop-model></p><p data-stop-issuer></p><details><summary>Quellenvergleich und Originalzeiten</summary><p data-stop-sources style="white-space:pre-line"></p></details><details><summary>Manuellen DEGIRO-Schutzstopp vorbereiten</summary><p data-stop-instructions style="white-space:pre-line"></p><p><button type="button" data-copy-isin>ISIN kopieren</button> <button type="button" data-copy-stop>Modell-Stopp kopieren</button> <button type="button" data-copy-simulation>Offline-Simulation: Bob-Modellwerte kopieren</button></p><p data-copy-status role="status"></p></details><details><summary>Bestehenden Verkaufsstopp vergleichen (EUR)</summary><p>Nur manuell geprüfter Orderstatus; keine automatische Orderänderung.</p><label>Bisheriger Stop (EUR) <input type="number" min="0.01" step="0.01" data-existing-stop></label><label><input type="checkbox" data-no-existing-stop> Selbst geprüft: kein offener Verkaufsstopp</label><p data-protection-comparison role="status"></p></details>';
   stopPanel.insertAdjacentElement('afterend',panel);
   panel.addEventListener('click',async e=>{
    const key=e.target?.dataset?.copyIsin!==undefined?'isin':
      e.target?.dataset?.copyStop!==undefined?'stop':
      e.target?.dataset?.copySimulation!==undefined?'simulation':null;
    if(!key)return;
    const message=panel.querySelector('[data-copy-status]');
    // Recalculate at the moment of the deliberate clipboard click: stale
    // Gold/FX evidence must never be exported as a fresh Bob model.
    const proposal=key==='simulation'?simulationDraft({...latestInfo,now:Date.now()}):null;
    const value=key==='simulation'?(proposal?.available?proposal.raw:''):panel.dataset[key];
    if(!value){message.textContent='Für die Simulation fehlt ein frischer berechneter EUR-Modellwert oder eine bestätigte ISIN/Stückzahl.';return;}
    try{
     if(!navigator?.clipboard?.writeText)throw Error('not-supported');
     await navigator.clipboard.writeText(value);
     message.textContent=key==='simulation'?
       'Modellvorschlag kopiert: nur für Bobs OFFLINE-Simulation, keine Broker-Freigabe.':
       'Wert kopiert. Bei DEGIRO selbst einfügen und prüfen.';
    }catch(_){message.textContent='Kopieren nicht möglich; Wert bitte manuell prüfen.';}
   });
  }
  const identity=[product?.isin,product?.currency,product?.quantity,product?.direction].join('|');
  if(identity!==protectionIdentity){
   panel.querySelector('[data-existing-stop]').value='';
   panel.querySelector('[data-no-existing-stop]').checked=false;
   protectionIdentity=identity;
  }
  latestInfo=info;
  function renderProtection(){
   const raw=panel.querySelector('[data-existing-stop]').value;
   const comparison=compareProtection({...latestInfo,now:Date.now(),
    existingStop:raw===''?null:Number(raw),
    noExistingStop:panel.querySelector('[data-no-existing-stop]').checked});
   const amounts=comparison.modelStop===undefined?'':' · Modellstopp '+comparison.modelStop.toFixed(2)+' EUR · bisher '+
    (comparison.existingStop===null?'kein gemeldeter Stop':comparison.existingStop.toFixed(2)+' EUR');
   panel.querySelector('[data-protection-comparison]').textContent=comparison.reason+amounts;
  }
  panel.querySelector('[data-existing-stop]').oninput=renderProtection;
  panel.querySelector('[data-no-existing-stop]').onchange=renderProtection;
  renderProtection();
  const v=evaluate({product,stopGold,targetGold,spots,quote,now});
  const fmt=n=>positive(n)?n.toFixed(4)+' '+(product?.currency||'EUR')+'/Stück':'nicht verfügbar';
  panel.dataset.isin=product?.isin||'';
  panel.dataset.stop=v.model?String(Number(v.model.stopEur.toFixed(4))):'';
  const stage=panel.querySelector('[data-stop-stage]');
  stage.textContent=v.available?'Status: '+v.stage+' · '+v.reason:'Nicht verfügbar: '+v.reason;
  panel.querySelector('[data-stop-model]').textContent=v.model?
   'Stufe A · Modell: '+fmt(v.model.price)+' · Stopp '+fmt(v.model.stopEur)+
   ' · Ziel '+fmt(v.model.targetEur)+' · '+v.model.note:
   'Stufe A: aktueller Modellkurs nicht belastbar (frischen Gold-Spot, FX-Abruf und Produktbedingungen prüfen).';
  panel.querySelector('[data-stop-issuer]').textContent=v.observed?
   'Stufe B · Anbieter-Geldkurs '+fmt(v.observed.bid)+' · '+v.observed.at+
   ' · '+v.observed.source+' · '+v.observed.note:
   'Stufe B: kein vollständig datierter originaler Anbieter-Geld-/Briefkurs. Kein bestätigtes Stop-/Zielereignis.';
  const comparison=quote?.error===true?null:quote?.comparison;
  const rows=(comparison?.quotes||[]).filter(row=>
    recent(row.at,now,90000)&&recent(row.askAt,now,90000));
  const compareLines=rows.length?[
   rows.length+' aktuell datierte Kursquelle(n) dieser ISIN; kein DEGIRO-Ausführungsnachweis.',
   ...rows.map(row=>(row.kind==='issuer'?'Emittent':'Recherche')+' · '+row.source+
     ' · Geld '+row.bid.toFixed(4)+' '+(row.currency||'EUR')+' ('+row.at+')'+
     ' · Brief '+row.ask.toFixed(4)+' '+(row.currency||'EUR')+' ('+row.askAt+')'+
     (row.venue?' · '+row.venue:'')),
   ...(rows.length===comparison.quotes.length?comparison.comparisons.map(pair=>
     pair.sources.join(' / ')+' · Geld-Differenz '+pair.bidDifference.toFixed(4)+
     ' '+(product?.currency||'EUR')+' · Brief-Differenz '+pair.askDifference.toFixed(4)+' '+(product?.currency||'EUR')+
     (pair.divergent?' · Abweichung über 1 %':'')+
     (pair.sameVenue?' · gleicher gemeldeter Handelsplatz':' · Handelsplätze nicht gleich bestätigt')):[]),
   'Zeitvergleich nur bei höchstens 30 Sekunden Unterschied der getrennten Originalzeiten. Übereinstimmung ist keine Ausführungszusage.'
  ]:['Kein aktuelles, vollständig datiertes Geld-/Briefpaar aus den verbundenen Quellen. Modellvorwarnungen bleiben getrennt.'];
  panel.querySelector('[data-stop-sources]').textContent=compareLines.join('\n');
  const guide=instructions({isin:product?.isin,quantity:product?.quantity,
    stopEur:v.model?.stopEur,currency:product?.currency});
  panel.querySelector('[data-stop-instructions]').textContent=guide.available?
    guide.steps.join('\n')+'\n'+guide.note:guide.reason;
  panel.querySelector('[data-copy-stop]').disabled=!guide.available;
  panel.querySelector('[data-copy-simulation]').disabled=!simulationDraft({product,stopGold,targetGold,spots,quote,now}).available;
  panel.querySelector('[data-copy-isin]').disabled=!product?.isin;
 }
 root.BobStopAssistant={selectQuote,compareQuoteSources,evaluate,simulationDraft,compareProtection,instructions,update};
 if(typeof module!=='undefined')module.exports=root.BobStopAssistant;
})(typeof window!=='undefined'?window:globalThis);
