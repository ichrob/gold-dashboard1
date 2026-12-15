"use strict";
const fs=require('node:fs'), vm=require('node:vm'), assert=require('node:assert/strict');
const panel=fs.readFileSync('degiro_product_audit_panel.py','utf8');
const start=panel.indexOf("  const handset=byId('bobHandyReadEvidenceItems');");
const end=panel.indexOf('  // Visible warning',start);
assert(start>0&&end>start);
function element(){return {children:[],dataset:{},style:{},textContent:'',
 append(...nodes){this.children.push(...nodes);},replaceChildren(){this.children=[];},querySelectorAll(){return [];}};}
function render(receipt,reconciliation,comparison,status='ok',stage=null,brokerDisplayQuote=null){
 const root=element();
 const context={byId:()=>root,document:{createElement:element},safe:String,fmt:String,
  leverageObservationLabel:()=>'',good:status==='ok',r:{status,handsetReconciliation:reconciliation},items:[{isin:'DE000FD0S0G4',state:'incomplete',brokerDisplayQuote,handsetReconciliation:comparison,sourceStatusEvidence:{sgLastFailureStage:stage},
   handsetObservation:{code:'COMPLETE',observedAt:'2026-10-28T10:59:00Z',fields:{Geld:'13,06',Brief:'13,07'},missingFields:[],latestReadReceipt:receipt}}]};
 vm.runInNewContext(panel.slice(start,end),context);
 const row=root.children[1];return [root.children[0].textContent,...row.children.map(x=>x.textContent)].join('\n');
}
const failure=render({code:'READ_TIMEOUT',receivedAt:'2026-10-28T11:01:00Z',hasObservation:false});
assert(failure.includes('Lesung nicht abgeschlossen'));
assert(failure.includes('Aktualisierung ohne neue Werte'));
assert(failure.includes('früheren Lesung'));
assert(failure.includes('Geld: 13,06'));
assert(failure.includes('2026-10-28T10:59:00Z'));
assert(!failure.includes('Angeforderte Felder gelesen'));
const success=render({code:'COMPLETE',receivedAt:'2026-10-28T11:01:00Z',hasObservation:true});
assert(success.includes('Angeforderte Felder gelesen'));
assert(!success.includes('Aktualisierung ohne neue Werte'));
assert(render(undefined).includes('Angeforderte Felder gelesen'));
console.log('Failed refresh stays visible alongside retained historical handset values.');

const reconciliation={researchOnly:true,eligible:8,readerComplete:8,readerPartialOrFailed:0,readerNotObserved:0,independentComplete:4,independentOpen:4};
const comparison={researchOnly:true,visibleButUnverified:['quote','leverage','ko'],displayedTimePresent:true,sourceTimeConfirmed:false,independentEvidenceMissing:['quote','quote-time','leverage','ko']};
const receipt={code:'COMPLETE',receivedAt:'2026-10-28T11:01:00Z',hasObservation:true};
const report=render(receipt,reconciliation,comparison);
assert(report.includes('Handy-Einlesung: 8/8 vollständig'));
assert(report.includes('Unabhängige Produktprüfung: 4 vollständig · 4 mit offenen Nachweisen'));
assert(report.includes('Bereits gelesen, unabhängiger Nachweis offen: Geld/Brief, Hebel, KO-Schwelle'));
assert(report.includes('unabhängige Quellenuhr weiterhin offen'));
assert(report.includes('Offene unabhängige Nachweise: 4'));
assert(!render(receipt,reconciliation,comparison,'stale').includes('Handy-Einlesung: 8/8 vollständig'));
assert(!render(receipt,reconciliation,comparison,'stale').includes('Offene unabhängige Nachweise: 4'));

const future={...comparison,analysisScope:'future-research-only',observedUnderlying:'Gold Future Dec 2026',scopeExclusions:['future','underlying'],openFieldEvidence:['quote','quote-time']};
const futureReport=render(receipt,reconciliation,future,'ok','properties');
assert(futureReport.includes('Gold Future Dec 2026 · separat erfassen; nicht für Gold-Spot-Rangliste.'));
assert(futureReport.includes('Offene unabhängige Feldnachweise: 2'));
assert(futureReport.includes('SG-Abruf fehlgeschlagen bei: Produkteigenschaften / Basiswert'));
assert(!render(receipt,reconciliation,future,'stale','properties').includes('SG-Abruf fehlgeschlagen bei:'));
const displayProof={isin:'DE000FD0S0G4',kind:'degiro-display-observation',historicalOnly:true,
 tradeApproved:false,current:false,bid:13.06,ask:13.07,currency:'EUR',venue:'Example OTC',displayedTime:'28/10/2026 11:59'};
const withProof=render(receipt,reconciliation,comparison,'ok',null,displayProof);
assert(withProof.includes('DEGIRO-Kursanzeige-Nachweis: Geld 13.06 / Brief 13.07 EUR'));
assert(withProof.includes('kein unabhängiger Emittenten- oder Ausführungsnachweis'));
assert(withProof.includes('Offene unabhängige Nachweise: 4'));
assert(!render(receipt,reconciliation,comparison,'ok',null,{...displayProof,tradeApproved:true}).includes('DEGIRO-Kursanzeige-Nachweis:'));
