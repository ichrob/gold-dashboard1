'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const ctx={window:{}};
vm.runInNewContext(fs.readFileSync('degiro_assistant.js','utf8'),ctx);
const b=ctx.window.BobDegiro;
const make=(head,isin,venue="Societe Generale OTC EUR")=>
 head+" | "+isin+"\n"+venue+" K V";
const sg='DE000SX7PE74';
const bnp='DE000PJ74D83';
assert(b.validIsin(sg));
assert(b.validIsin(bnp));

// Same original exact ISIN and contract terms, alternate display labels.
const sgOriginal=make('SG Gold Turbo BEST Open-End Call BAR 3512.05 BP 3512.05 Bv 10 LV 8.71',sg);
const sgAlias=make('SG Gold Turbo BEST Open-End Call Barriere 3512.05 Basispreis 3512.05 Bezugsverhältnis 10 Hebel 8.71',sg);
for(const source of [sgOriginal,sgAlias]){
 const r=b.parseDegiroListRow(source);
 assert.equal(r.isin,sg);
 assert.equal(r.listRow.issuer,'SG');
 assert.equal(r.listRow.complete,true);
 assert.equal(r.listRow.ko,3512.05);
 assert.equal(r.listRow.strike,3512.05);
 assert.equal(r.listRow.ratioDivisor,10);
 assert.equal(r.listRow.ratio,0.1);
 assert.equal(r.listRow.leverage,8.71);
 assert.equal(r.price,'','K/V action buttons are not quote values');
 assert.equal(r.listRow.isExecutableQuote,false);
}

const bnpOriginal=make('BNP GOLD Unlimited Long SL 3692.9491 STR 3692.9491 R 10',bnp,'BNP OTC EUR');
const bnpAlias=make('BNP GOLD Unlimited Long Stop-Loss Level 3692.9491 Strike 3692.9491 Ratio 10',bnp,'BNP OTC EUR');
for(const source of [bnpOriginal,bnpAlias]){
 const r=b.parseDegiroListRow(source);
 assert.equal(r.isin,bnp);
 assert.equal(r.listRow.issuer,'BNP');
 assert.equal(r.listRow.complete,true);
 assert.equal(r.listRow.ko,3692.9491);
 assert.equal(r.listRow.strike,3692.9491);
 assert.equal(r.listRow.ratioDivisor,10);
 assert.equal(r.listRow.leverage,null,'R 10 is ratio, NEVER LV 10');
 assert.equal(r.listRow.isExecutableQuote,false);
}

const factor=make('BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1',
 'DE000PK778A1','BNP OTC EUR');
const excluded=b.agreedExcludedDegiroFactorRow([factor,factor]);
assert(excluded?.listRow?.excluded===true);
assert.equal(excluded.listRow.complete,false);
assert.equal(b.agreedDegiroListRow([factor,factor]),null);

// Fail closed when source has ambiguous or malformed fields.
for(const source of [
 sgOriginal.replace('BAR 3512.05','BAR 3512.05 BAR 3520'),
 sgAlias.replace('Basispreis 3512.05','Basispreis 3512.O5'),
 sgAlias.replace('Bezugsverhältnis 10','Bezugsverhältnis 0'),
 bnpOriginal.replace('SL 3692.9491','SL 3692.9491 SL 3800')
]){
 assert.equal(b.parseDegiroListRow(source).listRow.complete,false);
}
console.log('DEGIRO scoped synonyms, ISINs, ratio, factor, no order prices: OK');
