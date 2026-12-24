"""Private visualisation of server-side DEGIRO list evidence checks."""
PANEL = r'''<section id="bobProductAudit" class="card">
<p class="small">Produktprobleme sind über den privaten Bob-Lesezugang für die automatische KI-Prüfung verfügbar. Kein manuelles Teilen erforderlich.</p>
<p id="bobAuditShareHint" class="small">Produktprüfung wird geladen.</p>
<div hidden aria-hidden="true">
<button id="bobAuditShareChatGPT" type="button" style="width:100%;white-space:normal" aria-describedby="bobAuditShareHint">DEGIRO Goldhebelprodukte Probleme</button>

<p id="bobAuditShareStatus" hidden role="status" class="small"></p>
<div id="bobAuditShareActions" hidden>
<button id="bobAuditCopyText" type="button">Bericht kopieren</button>
<button id="bobAuditNativeShare" type="button">Über andere App teilen</button>
</div>
<textarea id="bobAuditShareFallback" hidden readonly aria-label="Privaten Bericht zum manuellen Kopieren" style="width:100%;min-height:140px"></textarea>
</div>
<div hidden>
<p id="bobProductAuditStatus"></p>
<p id="bobProductAuditUpdated"></p>
<div id="bobProductAuditItems"></div>
</div>
</section>
<section id="bobHandyReadEvidence" class="card">
<h3>DEGIRO Handy · Kursanzeige-Nachweise</h3>
<p class="small">Abgelesene Geld-/Briefkurse mit angezeigter Zeit; getrennt von unabhängigen Emittenten-Nachweisen. Keine bestätigten Live- oder Ausführungskurse und keine Handelsfreigabe.</p>
<div id="bobHandyReadEvidenceItems" role="status"></div>
</section>
<section id="bobDegiroExecutionResearch" class="card">
<details>
<summary>DEGIRO · zusätzliche Handelsplatz- und Ausführungsprüfungen</summary>
<p class="small">Nur originale Beobachtungen. Gleiche ISIN auf mehreren Handelsplätzen ist nicht automatisch ein anderes Produkt. Stop-Auslösung ist keine Ausführung. Keine neuen Datenquellen, Orders oder Handelsfreigaben.</p>
<div id="bobDegiroExecutionResearchItems" role="status"></div>
</details>
</section>
<section id="bobProductAuditProblem" class="card">
<h3>Produktprobleme · KI-Hilfe</h3>
<p id="bobProductAuditProblemCount"></p>
<div id="bobProductAuditProblemItems"></div>
</section>
<script>
(function(){
 const byId=id=>document.getElementById(id);
 let latestReport=null;
 let preparedAuditText='';
 const safe=value=>String(value??'unbekannt').replace(/[\r\n\t\u0000-\u001f\u007f]/g,' ').replace(/\s+/g,' ').slice(0,180);
 const factorExcluded=item=>['DE000PU0D101','DE000PK778A1'].includes(item?.isin) ||
  item?.state==='excluded-factor' ||
  (Array.isArray(item?.missing)&&item.missing.includes('factor')) ||
  /\b(faktor(?:produkt)?|factor(?:product)?|constant leverage)\b/i
   .test(String(item?.name||''));
 const activeProducts=items=>Array.isArray(items)?items.filter(x=>!factorExcluded(x)):[];
 // Privacy boundary: user initiated only. No account, order, quote amounts,
 // raw stored screenshots, credentials or automatic outbound transmission.
 function auditTextForChatGPT(r){
  const items=activeProducts(r?.items);
  const time=value=>typeof value==='string'&&Number.isFinite(Date.parse(value))?safe(value):'nicht nachgewiesen';
  const lines=[
   'Bob – privater Gold-Hebelprodukt-Prüfbericht (vom Nutzer bewusst geteilt)',
   'Auftrag an ChatGPT: Fehlende Werte pro ISIN untersuchen, vorhandene freigegebene Datenquellen und Bob-Code prüfen, Fehler beheben. Original-Zeitstempel nicht erfinden. Keine Orders oder Handelsfreigaben.',
   'Prüfstatus: '+safe(r?.status),
   'Letzte Hintergrundprüfung: '+time(r?.lastCheckedAt),
   'DEGIRO-Listenstand: '+time(r?.listUploadedAt),
   'Produkte im Prüfbericht: '+(Number.isInteger(r?.total)?r.total:'unbekannt'),
   'Geteilte Prüfpositionen: '+items.length,
   'Davon abweichende Kartenanzeige: '+items.filter(item=>item.cardDiscrepancy===true).length,
   'Unvollständige Produkte: '+(Number.isInteger(r?.incomplete)?r.incomplete:'unbekannt'),
   'Wichtig: Bei Status stale, unavailable oder checking-new-list keine Fehler als behoben werten.'
  ];
  for(const [index,item] of items.entries()){
   const isin=typeof item.isin==='string'&&/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/.test(item.isin)?item.isin:'nicht bestätigt';
   const missing=Array.isArray(item.missing)?item.missing.slice(0,22).map(safe):[];
   const messages=Array.isArray(item.messages)?item.messages.slice(0,22).map(safe):[];
   const lev=item.leverageObservation||{};
   lines.push(
    '',
    (index+1)+'. '+isin+' · '+safe(item.direction)+' · '+safe(item.state),
    'Fehlende Nachweise: '+(missing.length?missing.join(', '):'keine aufgelistet'),
    'Einordnung: '+(item.cardDiscrepancy===true?'Abweichende Kartenanzeige: Server meldet vollständige Analysewerte, Produktkarte meldet offene Punkte. Ursache noch prüfen; keine Handelsfreigabe.':'Offene Prüfung laut Bericht'),
    'Fehlerbeschreibung: '+(messages.length?messages.join(' | '):'keine'),
    'Hinweise aus der aktuellen Produktkarte: '+(Array.isArray(item.cardMessages)&&item.cardMessages.length?item.cardMessages.map(safe).join(' | '):'keine zusätzlichen Kartenhinweise'),
    'Automatische Quellenreparatur: '+(Array.isArray(item.sourceRecovery)&&item.sourceRecovery.length?item.sourceRecovery.map(event=>safe(event.stage)+' · '+safe(event.state)).join(' | '):'keine technische Quellenstörung gemeldet'),
    'Reparaturplan: '+(item.repairLearning?Object.values(item.repairLearning.incidents||{}).map(x=>safe(x.action)+' · '+safe(x.state)).join(' | ')||'keine offene Reparaturprüfung':'noch nicht erfasst'),
    'Quelle: '+safe(item.source),
    'Geld/Brief-Quelle: '+safe(item.dataQuoteSource),
    'Geld/Brief-Zeit: '+time(item.quoteSourceAt),
    'Emittentenhebel-Originalzeit: '+time(item.leverageSourceAt),
    'Hebel-Näherung/Zeitart: '+safe(lev.kind)+' · '+time(lev.at),
    'Historischer Referenzhebel (nicht aktuell, keine Handelsfreigabe): '+(Number.isFinite(item.leverageReference?.value)?item.leverageReference.value.toFixed(2)+'x · '+safe(item.leverageReference.kind)+' · '+time(item.leverageReference.at):'nicht verfügbar'),
    'Handelsplatz: '+safe(item.issuerVenue),
    'Konkreter nächster Schritt: '+(item.venueAction?safe(item.venueAction):item.cardDiscrepancy===true?'Datenstand und Prüflogik der Produktkarte mit dem Serverbericht abgleichen.':'Offene Nachweise anhand ihrer Originalquellen prüfen.'),
    'Nachprüfungsstand: '+(item.needsKiHelp===true?'KI-Hilfe offen':'keine bestätigte KI-Eskalation'),
    'Automatische Handelsfreigabe: '+(item.tradeApproved===true?'laut Bericht ja (unabhängig prüfen)':'nein')
   );
  }
  if(!items.length)lines.push('Keine Problemprodukte im Bericht enthalten. Bei fehlender Liste oder nicht aktueller Prüfung keine Entwarnung.');
  return lines.join('\n');
 }
 function displayedProductProblems(){
  const cards=document.querySelectorAll('#dgMissingProducts [data-product-isin]');
  return [...cards].flatMap(card=>{
   const labels=card.querySelector('[data-product-problems]')?.textContent?.trim();
   if(!labels)return [];
   const messages=[...card.querySelectorAll('[data-product-help], [data-direction-data-status], [data-product-next], [data-product-auto-check]')]
    .map(node=>node.textContent.trim()).filter(Boolean);
   return [{isin:card.dataset.productIsin,labels,messages}];
  });
 }
 function problemReport(report,local){
  const source=activeProducts(report?.items);
  const selected=new Map(source.filter(item=>item.state!=='terminated'&&
   (item.state==='incomplete'||item.needsKiHelp===true||(Array.isArray(item.missing)&&item.missing.length)))
   .map(item=>[item.isin,{...item}]));
  for(const card of local){
   if(card.isin==='DE000PU0D101')continue;
   const original=selected.get(card.isin)||source.find(item=>item.isin===card.isin)||{isin:card.isin,state:'local-product-problem'};
   if(factorExcluded(original))continue;
   const cardDiscrepancy=report?.status==='ok'&&['analysis-evidence-complete','issuer-evidence-complete'].includes(original.state)
    &&Array.isArray(original.missing)&&!original.missing.length&&original.needsKiHelp!==true;
   selected.set(card.isin,{...original,cardDiscrepancy,cardMessages:[card.labels,...card.messages]});
  }
  return {...(report||{status:'unavailable'}),items:[...selected.values()]};
 }
 function mobileAuditPayload(){
  const local=displayedProductProblems();
  if(!latestReport&&!local.length)return null;
  const report=problemReport(latestReport,local);
  if(!report.items.length)return null;
  return auditTextForChatGPT(report);
 }
 function handoffStatus(message){const node=byId('bobAuditShareStatus');if(node){node.textContent=message;node.hidden=false;}}
 async function copyMobileAudit(){
  const value=preparedAuditText;
  if(!value){handoffStatus('Noch keine Problemprodukte zum Teilen verfügbar. Bitte die Produktliste und den Prüfbericht laden lassen.');return;}
  try{
   if(!navigator.clipboard?.writeText)throw Error('Clipboard not available');
   await navigator.clipboard.writeText(value);
   handoffStatus('Bericht kopiert. Jetzt in ChatGPT einfügen. Es wurden keine Daten automatisch versendet.');
  }catch(_){
   // Visible, selectable fallback when clipboard access is blocked by Android.
   const target=byId('bobAuditShareFallback');if(!target)return;
   target.value=value;target.hidden=false;target.focus();target.select();
   handoffStatus('Automatisches Kopieren nicht verfügbar. Text unten markieren und kopieren, dann in ChatGPT einfügen.');
  }
 }
 async function shareMobileAudit(){
  const value=mobileAuditPayload();
  if(!value){handoffStatus('Noch keine Problemprodukte zum Teilen verfügbar. Bitte die Produktliste und den Prüfbericht laden lassen.');return;}
  // Keep the exact report visible and copyable even when Android drops shared text.
  preparedAuditText=value;
  const target=byId('bobAuditShareFallback');
  if(target){target.value=value;target.hidden=false;}
  const actions=byId('bobAuditShareActions');if(actions)actions.hidden=false;
  const share=byId('bobAuditNativeShare');if(share)share.hidden=typeof navigator.share!=='function';
  // User explicitly selected sharing: avoid copying private diagnostics
  // to the clipboard unless the fallback button is pressed.
  if(typeof navigator.share==='function')await sharePreparedAudit();
  else handoffStatus('Android-Teilen nicht verfügbar. Den Ersatzweg „Bericht kopieren“ wählen.');
 }
 async function sharePreparedAudit(){
  const value=preparedAuditText;
  if(!value)return;
  if(typeof navigator.share!=='function'){await copyMobileAudit();return;}
  try{
   await navigator.share({title:'Bob · Gold-Hebelprodukte Prüfbericht',text:value});
   handoffStatus('Teilen-Dialog geschlossen. Ob ChatGPT den Text übernommen hat, ist nicht bestätigt. Falls das Eingabefeld leer bleibt: Bericht kopieren, in ChatGPT einfügen und absenden.');
  }catch(error){
   handoffStatus(error?.name==='AbortError'?'Teilen abgebrochen. Der Bericht bleibt unten zum Kopieren bereit.':'Textübergabe fehlgeschlagen. Bitte Bericht kopieren und in ChatGPT einfügen.');
  }
 }
 const fmt=iso=>{const d=new Date(iso);return Number.isNaN(d.getTime())?'unbekannt':d.toLocaleString('de-CH',{timeZone:'Europe/Zurich',dateStyle:'short',timeStyle:'medium'});};
 function leverageTimeLabel(item){
  if(item.leverageSourceAt)return fmt(item.leverageSourceAt)+' (eigene Emittenten-Quellenzeit)';
  const observation=item.leverageObservation;
  if(observation?.kind==='shared-issuer-observation'&&observation.current)
   return fmt(observation.at)+' (gemeinsamer SG-Quellenzeitbezug; kein eigener Original-Hebelzeitstempel)';
  if(observation?.kind==='calculated-gearing'&&observation.current)
   return fmt(observation.at)+' (berechneter Analysewert; keine Original-Hebelzeit)';
  return 'nicht aktuell nachgewiesen';
 }
 // Issuer-gearing evidence is separate from the DEGIRO handset observation:
 // its numeric value must be visible without silently filling an absent LV.
 function leverageObservationLabel(item,reportStatus){
  if(reportStatus!=='ok')return 'Prüfbericht nicht aktuell; kein neuer Hebelnachweis';
  const evidence=item?.leverageObservation||{};
  if(!Number.isFinite(evidence.value)||evidence.value<=0||evidence.current!==true)return 'kein aktueller Analyse-Hebel nachgewiesen';
  const type=evidence.kind==='shared-issuer-observation'
   ?'SG-Recherchebeobachtung (gemeinsamer Quellzeitbezug)'
   :evidence.kind==='calculated-gearing'
   ?'berechnet aus datierten Markteingaben'
   :'Analysewert aus getrennter Quelle';
  return evidence.value.toFixed(2)+'× · '+type+' · nicht aus DEGIRO abgelesen · keine Handelsfreigabe';
 }
 // A previously complete *analysis* is not a new market/issuer proof.
 // This label never modifies stored evidence or trading gates.
 function productCardHeadline(reportStatus,item){
  const isin=typeof item?.isin==='string'?item.isin:'ISIN unbekannt';
  if(item?.state==='terminated')return isin+(item?.sourceStatusEvidence?.terminalKind==='knocked_out'?' – ausgenockt':' · Produkt beendet');
  if(reportStatus!=='ok')return '⚠ '+isin+' · Historische Prüfdaten · aktuelle Quellenprüfung fehlt';
  if(['issuer-evidence-complete','analysis-evidence-complete'].includes(item?.state))
   return '✓ '+isin+' · Produktnachweise im aktuellen Prüfbericht vorhanden';
  return '⚠ '+isin+' · Fehlende Nachweise: '+(Array.isArray(item?.missing)?item.missing.length:'unbekannt');
 }
 function mount(){
  const products=byId('dgSavedProductsSummary')?.closest('details');
  const audit=byId('bobProductAudit');
  if(products&&audit)products.after(audit);
  else if(byId('bob-view-products')&&audit)byId('bob-view-products').append(audit);
  const handset=byId('bobHandyReadEvidence');
  if(audit&&handset)audit.after(handset);
  const execution=byId('bobDegiroExecutionResearch');
  if(handset&&execution)handset.after(execution);
  const problems=byId('bob-view-problems');
  if(problems)problems.append(byId('bobProductAuditProblem'));
  else {const main=document.querySelector('main');if(main)main.append(byId('bobProductAuditProblem'));}
 }
 function render(r){
  const update=()=>renderReport(r);
  return window.BobDegiro?.preserveReadingPosition?window.BobDegiro.preserveReadingPosition(update):update();
 }
 function renderReport(r){
  const status=byId('bobProductAuditStatus'),updated=byId('bobProductAuditUpdated'),out=byId('bobProductAuditItems');
  const problem=byId('bobProductAuditProblemCount'),details=byId('bobProductAuditProblemItems');
  const opened=new Map([...out.children].map(el=>[el.dataset.isin,el.open]));
  out.replaceChildren();details.replaceChildren();
  const good=r.status==='ok',rawItems=Array.isArray(r.items)?r.items:[],
   items=activeProducts(rawItems),factorCount=rawItems.length-items.length,
   incomplete=Number.isInteger(r.incomplete)?r.incomplete:null;
  const execution=byId('bobDegiroExecutionResearchItems');
  if(execution){
   execution.replaceChildren();
   if(!good){
    const note=document.createElement('p');note.className='small';
    note.textContent='Kein aktueller Produktbericht: Ausführungsinformationen nicht bestätigt.';
    execution.append(note);
   }else for(const item of items){
    const research=item.executionResearch||{},listing=research.listing||{},
     account=research.accountCategory||{},settlement=research.knockoutSettlement||{};
    const row=document.createElement('p');row.className='small';
    const venueNames=Array.isArray(listing.venues)?listing.venues.slice(0,4).map(safe):[];
    row.textContent=safe(item.isin)+' · Handelsplätze: '+(venueNames.length?venueNames.join(' / '):'nicht bestätigt')+
     (listing.preferredVenue?' · bevorzugt (belegt): '+safe(listing.preferredVenue):' · bevorzugter Platz nicht belegt')+
     ' · Konto: '+safe(account.state||'unbekannt')+
     (item.state==='terminated'?' · KO-Abrechnung: '+safe(settlement.state||'unbekannt'):'')+
     ' · Orderregeln/Stop-Ausführung: nur mit Originalnachweisen prüfbar; keine Handelsfreigabe.';
    execution.append(row);
   }
  }
  const handset=byId('bobHandyReadEvidenceItems');
  if(handset){
   const oldOpen=new Map([...handset.querySelectorAll('details[data-isin]')].map(x=>[x.dataset.isin,x.open]));
   handset.replaceChildren();
   const observed=items.filter(item=>item.handsetObservation&&item.state!=='excluded-factor');
   const intro=document.createElement('p');intro.className='small';
   intro.textContent=observed.length?
    observed.length+' Produktbeobachtungen gespeichert · kein verifizierter Live-Kurs. Werte bleiben vom Emittenten-Nachweis getrennt.':
    'Noch keine passenden Handy-Lesedaten zur aktuellen DEGIRO-Liste nachgewiesen.';
   const reconciliation=r.handsetReconciliation;
   if(good&&reconciliation?.researchOnly===true&&
      ['eligible','readerComplete','readerPartialOrFailed','readerNotObserved','independentComplete','independentOpen']
       .every(k=>Number.isInteger(reconciliation[k])&&reconciliation[k]>=0)){
    intro.textContent='Handy-Einlesung: '+reconciliation.readerComplete+'/'+reconciliation.eligible+
     ' vollständig · '+reconciliation.readerPartialOrFailed+' teilweise/fehlgeschlagen · '+
     reconciliation.readerNotObserved+' noch nicht beobachtet. Unabhängige Produktprüfung: '+
     reconciliation.independentComplete+' vollständig · '+reconciliation.independentOpen+
     ' mit offenen Nachweisen. Gelesene Werte sind keine verifizierten Live-Kurse.';
   }
   handset.append(intro);
   for(const item of observed){
    const read=item.handsetObservation;
    const receipt=read.latestReadReceipt;
    const latestCode=receipt?.code||read.code;
    const row=document.createElement('details');row.dataset.isin=item.isin;row.open=oldOpen.get(item.isin)===true;
    const summary=document.createElement('summary');
    summary.textContent=item.isin+' · '+(item.state==='terminated'?'Beendet · historische Handy-Beobachtung':latestCode==='COMPLETE'?'Angeforderte Felder gelesen':latestCode==='PARTIAL'?'Teilweise gelesen':'Lesung nicht abgeschlossen');
    const broker=item.brokerDisplayQuote;
    const brokerShown=item.state!=='terminated'&&broker?.isin===item.isin&&
     broker.kind==='degiro-display-observation'&&broker.historicalOnly===true&&broker.tradeApproved===false&&broker.current===false;
    if(brokerShown)summary.textContent+=' · DEGIRO-Kursanzeige erfasst';
    row.append(summary);
    const display=document.createElement('p');display.className='small';display.style.whiteSpace='pre-line';
    const vals=read.fields||{};
    const labels={'Tagesänderung (%)':'Tagesänderung (%)','Zuletzt':'Zuletzt','Handelsplatz':'Handelsplatz','Geld':'Geld','Brief':'Brief','Anzeigezeit':'Angezeigte Kurszeit (nicht validiert)','Hebel':'Hebel','KO-Schwelle':'KO-Schwelle','Basispreis':'Basispreis','Bv':'Bezugsverhältnis','Währung':'Währung'};
    const fieldLines=Object.entries(labels).filter(([k])=>typeof vals[k]==='string')
     .map(([k,label])=>label+': '+safe(vals[k]));
    display.textContent=(item.state==='terminated'?'⚠ Produkt vom Emittenten als beendet gemeldet. Nachfolgende alte App-Kurse sind nicht aktuell oder handelbar.\n':'')+
     'Quelle: DEGIRO-Handy · als ungeprüft erfasst: '+(read.observedAt?fmt(read.observedAt):'nicht bestätigt')+
     (receipt?'\nZuletzt empfangenes Leseergebnis: '+safe(receipt.code)+' · '+fmt(receipt.receivedAt)+
      (!receipt.hasObservation&&Object.keys(vals).length?'\nAktualisierung ohne neue Werte. Die folgenden Werte stammen aus einer früheren Lesung.':''):'')+
     '\n'+(fieldLines.length?fieldLines.join('\n'):'Keine verifizierbaren App-Felder gespeichert')+
     (read.quoteQuality?.code==='EXTREME_DISPLAY_SPREAD' &&
      Number.isFinite(read.quoteQuality.percentOfBid)?
      '\n⚠ Auffälliges historisches Geld-/Briefpaar: Abstand '+
      read.quoteQuality.percentOfBid.toFixed(1)+' % des Geldkurses. Keine Kurs-, Hebel- oder KO-Bestätigung; nicht für Handel oder Ranglistenfreigabe.':'')+
     '\nFehlende angeforderte Werte: '+(Array.isArray(read.missingFields)&&read.missingFields.length?read.missingFields.join(', '):'keine')+
     (Array.isArray(read.missingFields)&&read.missingFields.length===1&&read.missingFields[0]==='Hebel'?
      '\nHinweis: DEGIRO-Hebel aus dieser Lesung nicht belegt. Separate Emittenten-Recherche: '+leverageObservationLabel(item,r.status):'')+
     '\nKeine Handelsfreigabe. Erfassungszeit ist keine Kurszeit. Emittenten-/KO-Nachweise bleiben separat.';
    if(brokerShown)display.textContent+='\nDEGIRO-Kursanzeige-Nachweis: Geld '+safe(broker.bid)+' / Brief '+safe(broker.ask)+' '+safe(broker.currency)+
     ' · '+safe(broker.venue)+' · Anzeigezeit '+safe(broker.displayedTime)+
     ' (Minute, Zeitzone nicht bestätigt). Beobachtete Originalanzeige; kein unabhängiger Emittenten- oder Ausführungsnachweis.';
    for(const [key,label] of Object.entries({ko:'KO-Schwelle',strike:'Basispreis',ratio:'Bezugsverhältnis',leverage:'Hebel'})){
     const evidence=item.fieldRecovery?.observations?.[key];
     if(!Number.isFinite(evidence?.value))continue;
     const stamp=evidence.at?'Quellenzeit '+fmt(evidence.at):'Originalzeit offen';
     display.textContent+='\n'+label+' '+evidence.value+' · '+safe(evidence.source||'Produktrecherche')+' · '+stamp+
      (evidence.conditionVerified===true?' · bestätigt':' · Gültigkeit offen');
    }
    const comparison=item.handsetReconciliation;
    if(good&&comparison?.researchOnly===true){
     const names={currency:'Währung',quote:'Geld/Brief',leverage:'Hebel',ko:'KO-Schwelle',
      strike:'Basispreis',ratio:'Bezugsverhältnis'};
     const visible=Array.isArray(comparison.visibleButUnverified)?
      comparison.visibleButUnverified.filter(k=>Object.prototype.hasOwnProperty.call(names,k)).map(k=>names[k]):[];
     if(visible.length)display.textContent+='\nBereits gelesen, unabhängiger Nachweis offen: '+visible.join(', ')+'.';
     if(comparison.displayedTimePresent===true&&comparison.sourceTimeConfirmed===false)
      display.textContent+='\nAnzeigezeit gelesen; unabhängige Quellenuhr weiterhin offen.';
     if(comparison.analysisScope==='future-research-only'){
      display.textContent+='\nBasiswert: '+safe(comparison.observedUnderlying||'Gold-Future')+
       ' · separat erfassen; nicht für Gold-Spot-Rangliste.';
      if(Array.isArray(comparison.openFieldEvidence))
       display.textContent+='\nOffene unabhängige Feldnachweise: '+comparison.openFieldEvidence.length+'.';
     }else if(Array.isArray(comparison.independentEvidenceMissing))
      display.textContent+=comparison.independentEvidenceMissing.length?
       '\nOffene unabhängige Nachweise: '+comparison.independentEvidenceMissing.length+'.':'\nKeine offenen unabhängigen Nachweise im aktuellen Prüfergebnis.';
     const stage=item.sourceStatusEvidence?.sgLastFailureStage;
     const stageLabels={identity:'Produktidentität',properties:'Produkteigenschaften / Basiswert', 'dated-quotes':'datierte Kurse'};
     if(Object.prototype.hasOwnProperty.call(stageLabels,stage))
      display.textContent+='\nSG-Abruf fehlgeschlagen bei: '+stageLabels[stage]+'.';
    }
    row.append(display);handset.append(row);
   }
  }
  // Visible warning even if detail status is hidden by mobile layout.
  const shareHint=byId('bobAuditShareHint');
  if(shareHint)shareHint.textContent=good?
   'Produktprüfung geladen. Ungelöste Befunde bleiben für die automatische KI-Prüfung verfügbar; keine Handelsfreigabe.':
   '⚠️ Produktprüfung nicht aktuell ('+String(r.status||'unavailable').slice(0,40)+'). Historische Haken und Werte sind keine neuen Originalnachweise. Die automatische KI-Prüfung muss diesen veralteten Stand berücksichtigen.';
  if(r.status==='waiting-for-screenshot'){
   status.textContent='Keine aktuelle DEGIRO-Screenshotliste auf dem Hintergrundserver bestätigt.';
  }else if(r.status==='checking-new-list'){
   status.textContent='Neue Liste erkannt · erneute Quellenprüfung läuft. Vorherige Prüfwerte sind ungültig.';
  }else if(r.status==='stale'){
   status.textContent='⚠️ Der Prüfbericht ist veraltet. Keine aktuelle Produktbestätigung.';
  }else if(good){
   status.textContent=items.length+' Nicht-Faktor-Produkte angezeigt · '+incomplete+
    ' mit fehlenden oder veralteten Werten · '+(r.terminated||0)+
    ' beendet · '+factorCount+' Faktorprodukt(e) ausgeschlossen · Hintergrundüberwachung';
  }else{
   status.textContent='Prüfung derzeit nicht erreichbar; aktuelle Produktnachweise fehlen.';
  }
  const coverage=r.listCoverage;
  if(good&&coverage&&coverage.total===rawItems.length){
   status.textContent=coverage.total+' Produkte im Prüfbericht · '+coverage.spotDataComplete+
    ' Spot-Analysedaten vollständig (keine Handelsfreigabe) · '+coverage.swissDots+
    ' Swiss DOTS (getrennte Recherche, kein DEGIRO-Kurs) · '+coverage.future+
    ' Future (separate Recherche, davon '+coverage.futureOpenFields+' mit offenen Feldern) · '+
    coverage.open+' weitere offen · '+coverage.terminated+' beendet · '+coverage.factor+' Faktor ausgeschlossen';
  }
  status.className='small '+(good&&incomplete===0?'ok':'bad');
  updated.textContent='Letzte Hintergrundprüfung (Zürich): '+(r.lastCheckedAt?fmt(r.lastCheckedAt):'noch nicht bestätigt')+
   ' · Listenstand: '+(r.listUploadedAt?fmt(r.listUploadedAt):'nicht bestätigt')+
   (typeof r.marketContext==='string'?' · '+r.marketContext:'');
  const help=good?items.filter(i=>i.needsKiHelp):[];
  window.BobProductAuditHelpCount=good?help.length:null;
  window.BobProblems?.badge?.(window.BobProblemsArchiveCount??null);
  problem.textContent=!good?'Produktüberwachung nicht aktuell · Prüfstatus unbestätigt':(help.length+' Produkte benötigen noch KI-Hilfe · '+incomplete+' insgesamt unvollständig · '+(r.terminated||0)+' beendet (kein Datenfehler)');
  for(const item of items){
   const node=document.createElement('details'),summary=document.createElement('summary');
   node.dataset.isin=item.isin;node.dataset.productIsin=item.isin;node.open=opened.get(item.isin)===true;
   const ended=item.state==='terminated';
   summary.textContent=productCardHeadline(r.status,item);
   // A source-confirmed terminal instrument has no live quote/leverage
   // problem to repair. Only an exact issuer knockout proof merits "ausgenockt";
   // other terminal reasons remain generic. Show one compact line, no X.
   if(ended){
    summary.textContent=productCardHeadline(r.status,item);
    node.append(summary);out.append(node);continue;
   }
   const list=document.createElement('p');list.style.whiteSpace='pre-line';
   list.textContent=(item.messages||[]).join('\n')+'\nPrüfungen in Folge: '+(item.consecutiveChecks||0)+' · Nächster Schritt: '+item.autoRecovery+
        '\nGeldkurszeit: '+(item.quoteSourceAt?fmt(item.quoteSourceAt):'nicht nachgewiesen')+
        '\nAnalyse-Hebel: '+leverageObservationLabel(item,r.status)+
        ' · Hebelzeit: '+leverageTimeLabel(item)+
        // Public portal values without their own original timestamp are
        // useful research references, never current gearing or proof of
        // marketability. They must not clear any audit missing-code.
        (typeof item.fieldRecovery?.observations?.leverage?.value==='number'&&
         Number.isFinite(item.fieldRecovery.observations.leverage.value)&&
         item.fieldRecovery.observations.leverage.value>0&&
         !item.fieldRecovery.observations.leverage.at?
         '\nUndatierter Portal-Hebel (nur Recherche): '+item.fieldRecovery.observations.leverage.value.toFixed(2)+'x · Zeitbezug fehlt, keine Handelsfreigabe.':'')+
        (Number.isFinite(item.leverageReference?.value)&&item.leverageReference.value>0?
         '\nHistorischer Hebel als Recherche-Referenz: '+item.leverageReference.value.toFixed(2)+'x · '+fmt(item.leverageReference.at)+
         ' · '+(item.leverageReference.kind==='historical-issuer-leverage'?'früherer Originalhebel':'historisch berechneter Näherungswert')+
         ' · ausdrücklich nicht aktuell, keine Handelsfreigabe':'')+
        (item.brokerVenueEvidence?'\n✓ DEGIRO-Handelsplatz am Screenshot bestätigt: '+item.brokerVenueEvidence.venue+' · '+item.brokerVenueEvidence.observedMinute.replace('T',' ')+' · gültig bis '+fmt(item.brokerVenueEvidence.validUntil):'')+
        (item.brokerVenueStatus?.state==='historical'?'\nFrüherer DEGIRO-Handelsplatz: '+item.brokerVenueStatus.historicalEvidence.venue+' · '+item.brokerVenueStatus.historicalEvidence.observedMinute.replace('T',' ')+'. Aktueller Nachweis weiterhin offen.':'')+
        (item.venueAction?'\nHandelsplatzprüfung: '+item.issuerVenue+' · '+item.venueAction:'')+
        (item.identityEvidence==='source-matched'?'\n✓ ISIN und Richtung automatisch mit der Produktquelle abgeglichen.':'')+
        (item.dataQuoteSource?'\nKursnachweis: '+item.dataQuoteSource+(item.dataQuoteKind==='market-observation'?' · beobachtetes Geld/Brief, keine DEGIRO-Ausführungszusage':''):'')+
        (item.lastRecoveredAt?'\nAutomatisch wiederhergestellte Nachweise: '+(item.recoveredFields||[]).join(', ')+' · '+fmt(item.lastRecoveredAt):'')+
        '\nKeine automatische DEGIRO-Handelsfreigabe.';
   const learning=item.repairLearning;
   if(learning){
    const notice=document.createElement('p');notice.className='small';
    const states={repairing:'Reparatur läuft',verifying:'Erfolg wird nachgeprüft',ready:'Keine offene Reparaturprüfung',excluded:'Keine automatische Umgehung'};
    notice.textContent='Selbstreparatur: '+(states[learning.status]||'Prüfung offen')+'. '+
     Object.values(learning.incidents||{}).map(x=>x.action+' ('+(x.state==='awaiting-evidence'?'Bestätigung fehlt':x.state==='verifying'?'Nachprüfung läuft':'erneute Prüfung')+')').join(' · ')+
     ' Bestätigte Quellenhilfen: '+Object.entries(learning.sourceSuccesses||{}).map(([source,count])=>source+': '+count).join(' · ');
    node.append(notice);
   }
   const recovery=Array.isArray(item.sourceRecovery)?item.sourceRecovery:[];
   if(recovery.length){
    const notice=document.createElement('p');notice.className='small';
    notice.textContent='Automatische Quellenreparatur: '+recovery.map(event=>
     event.stage+' · '+(event.state==='call-restored'?'Abruf funktioniert wieder; Produktnachweise werden separat geprüft':
      'Zusatzquelle gestört; andere Quellen laufen weiter · erneuter Versuch frühestens in '+event.retryAfterSeconds+' s')).join(' | ');
    node.append(notice);
   }
   const study=r.priceStudy?.[item.isin];
   if(study){
    const evaluation=document.createElement('p');
    evaluation.textContent='Kursvergleich ohne aktiven Trade · '+study.count+' Vergleiche (30 Tage) · letzte Messung: '+(study.lastAt?fmt(study.lastAt):'noch keine')+
      (Number.isFinite(study.rawMae)?' · mittlere Abweichung an '+study.validationCount+' späteren Prüfwerten: '+study.rawMae.toFixed(4)+' → '+study.correctedMae.toFixed(4)+' '+study.currency+
       ' · '+(study.status==='improved'?'Korrektur im Vergleich besser':'Korrektur verworfen'):' · sammelt passende Originalkurse')+
      ' · getrennte Modellabschnitte; reine Auswertung, keine Handelsfreigabe.';
    const correction=study.automaticCorrection;
    if(correction)evaluation.textContent+=' Automatische Modellkorrektur: '+(correction.usable?'aktiv ('+(correction.factor*100).toFixed(3)+' %)':correction.reason)+
      ' · Phase '+correction.phase+(Number.isFinite(correction.latestCorrected)?' · letzte Modellschätzung '+correction.latestRaw.toFixed(4)+' → '+correction.latestCorrected.toFixed(4)+' '+study.currency:'')+(correction.evidence?' · unabhängiger Fehler vorher/nachher '+correction.evidence.rawMaePct.toFixed(4)+' / '+correction.evidence.correctedMaePct.toFixed(4)+' %':'');
    list.append(document.createElement('br'),evaluation);
   }
   node.append(summary,list);
   // Händler-/Handelsplatznachweise sind optional: kein manuelles Pflichtformular.

   const obs=Array.isArray(item.sourceObservations)?item.sourceObservations:[];
   const comparison=document.createElement('div');comparison.className='small';
   const title=document.createElement('b');title.textContent='Quellenvergleich (keine Handelsfreigabe):';
   comparison.append(title);
   if(!obs.length){
    const empty=document.createElement('p');empty.textContent='Noch kein unabhängiger datierter Vergleichskurs verfügbar. Bob erfindet keine Quellzeit.';comparison.append(empty);
   }
   for(const q of obs){
     const p=document.createElement('p');
     p.textContent=(q.current?'Zeitaktuell':'Veraltet')+' · '+q.label+' · '+q.source+
       ' · '+q.bid+' / '+q.ask+' '+q.currency+
       ' · Geld: '+fmt(q.bidAt)+' · Brief: '+fmt(q.askAt)+
       ' · '+q.note;
     comparison.append(p);
   }
   const links=Array.isArray(item.researchLinks)?item.researchLinks:[];
   for(const candidate of links){
     if(candidate.mode!=='manual-only'||!/^https:\/\/(?:www\.)?onvista\.de\//.test(candidate.url))continue;
     const p=document.createElement('p');
     const a=document.createElement('a');a.href=candidate.url;a.target='_blank';a.rel='noopener noreferrer';
     a.textContent=candidate.name+' (manuell öffnen)';
     p.append(a,document.createTextNode(' · '+candidate.note));comparison.append(p);
   }
   node.append(comparison);
   const check=item.marketCrossCheck;
   if(check&&typeof check==='object'){
     const p=document.createElement('p');p.className='small';
     const reasons=Array.isArray(check.reasons)?check.reasons:[];
     const number=x=>typeof x==='number'&&Number.isFinite(x)?x.toLocaleString('de-CH',{maximumFractionDigits:4}):'unbekannt';
     p.textContent='Automatischer Börsen-/SG-Kursvergleich: '+
       (check.checked?'Zeitlicher Abgleich mit separater ISIN und Handelsplatz möglich · Preisabweichung '+
         number(check.deviationPct)+' % · maximaler Zeitversatz '+number(check.timeSkewSeconds)+' s':'noch nicht vollständig belegbar')+
       '. '+reasons.join(' ')+' Kein Zugriff auf DEGIRO-Orderkurse; keine Ausführungszusage.';
     node.append(p);
   }
   if(item.isin==='DE000FG8NHQ3'&&item.issuerVenue==='Swiss DOTS (CHF)'){
     const link=document.createElement('a');
     link.href='https://www.swissquote.com/de-ch/private/trade/products/swiss-dots';
     link.target='_blank';link.rel='noopener noreferrer';
     link.textContent='Swissquote: Handelsplatz und Zugangsweg prüfen';
     node.append(link);
   }
   out.append(node);
  }
  for(const item of help){
   const p=document.createElement('p');
   p.textContent=(item.isin||'Unbekannte ISIN')+' · '+(item.messages||[]).join(' · ')+
       ' · Erste Feststellung: '+fmt(item.firstSeenAt);
   details.append(p);
  }
  if(good&&!help.length){
   const p=document.createElement('p');
   p.textContent=incomplete?'Nachprüfung läuft. Für noch nicht wiederherstellbare Nachweise bleibt die Produktfreigabe gesperrt.':'Keine offenen Produktdaten-Probleme.';
   details.append(p);
  }
 }
 let busy=false;
 async function refresh(){
  if(busy||window.BobSession?.expired?.()||byId('bobProductAuditItems')?.contains(document.activeElement))return;busy=true;
  const ctl=new AbortController(), timer=setTimeout(()=>ctl.abort(),10000);
  try{
   const report=window.BobProductAuditReadPool?.read?
    await window.BobProductAuditReadPool.read():
    await (async()=>{
     const response=await fetch('/api/degiro/audit',{cache:'no-store',credentials:'same-origin',signal:ctl.signal});
     if(!response.ok)throw Error('unavailable');
     return response.json();
    })();
   latestReport=report;
   window.BobProductAuditReport=report;
   // A rendering exception is not an HTTP/report failure. One panel must
   // never erase a valid shared report for all the other product views.
   try{window.BobManualTop3?.refreshHandset?.();}catch(_){console.warn('Bob: Budgetdarstellung fehlgeschlagen');}
   try{window.BobDegiro?.refreshVenueAssessment?.();}catch(_){console.warn('Bob: Handelsplatzdarstellung fehlgeschlagen');}
   try{if(!byId('bobProductAuditItems')?.contains(document.activeElement))render(report);}
   catch(_){console.warn('Bob: Produktbericht-Darstellung fehlgeschlagen');}
  }catch(_){
   latestReport=null;
   if(!window.BobProductAuditReadPool?.read)window.BobProductAuditReport=null;
   try{render({status:'unavailable',items:[]});}catch(_){console.warn('Bob: Produktbericht-Fehlerdarstellung fehlgeschlagen');}
   try{window.BobManualTop3?.refreshHandset?.();}catch(_){console.warn('Bob: Budgetdarstellung fehlgeschlagen');}
  }
  finally{clearTimeout(timer);busy=false;}
 }
 function init(){mount();
  byId('bobAuditShareChatGPT')?.addEventListener('click',shareMobileAudit);
  byId('bobAuditCopyText')?.addEventListener('click',copyMobileAudit);
  byId('bobAuditNativeShare')?.addEventListener('click',sharePreparedAudit);
  refresh();setInterval(()=>{if(document.visibilityState!=='hidden')refresh();},30000);
  document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')refresh();});}
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
})();
</script>'''
