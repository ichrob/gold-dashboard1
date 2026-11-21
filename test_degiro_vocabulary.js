'use strict';
const assert=require('node:assert/strict');
const vm=require('node:vm'),fs=require('node:fs');
const context={window:{}};
vm.runInNewContext(fs.readFileSync('degiro_assistant.js','utf8'),context);
const b=context.window.BobDegiro;

const source=[
  'SG Gold Future Turbo BEST Open-End Put Barriere 3883.48 Basispreis 3883.48 Bezugsverhältnis 10 LV 9.99 | DE000FH0S6S7\nSociete Generale OTC EUR',
  'BNP GOLD Unlimited Long Stop-Loss-Level 3692.9491 Strike 3692.9491 Ratio 10 | DE000PJ74D83\nBNP OTC EUR',
];
const sg=b.parseDegiroListRow(source[0]),bnp=b.parseDegiroListRow(source[1]);
assert.equal(sg.isin,'DE000FH0S6S7');
assert.equal(sg.direction,'SHORT');
assert.equal(sg.ko,3883.48);
assert.equal(sg.listRow.strike,3883.48);
assert.equal(sg.listRow.ratioDivisor,10);
assert.equal(sg.listRow.ratio,0.1);
assert.equal(sg.leverage,9.99);
assert.equal(sg.listRow.complete,true);
assert.equal(sg.listRow.isExecutableQuote,false);
assert.equal(sg.price,'');
assert.equal(bnp.isin,'DE000PJ74D83');
assert.equal(bnp.direction,'LONG');
assert.equal(bnp.ko,3692.9491);
assert.equal(bnp.listRow.strike,3692.9491);
assert.equal(bnp.listRow.ratioDivisor,10);
assert.equal(bnp.listRow.ratio,0.1);
assert.equal(bnp.listRow.complete,true);
assert.equal(bnp.leverage,'');
assert.equal(bnp.price,'');
assert.equal(bnp.listRow.isExecutableQuote,false);

// The same exact issue/product identifiers remain strict; aliases must
// not repair a different or invalid ISIN, infer prices, or promote a factor.
const sgWrongRatio=source[0].replace('Bezugsverhältnis 10','R 10');
assert.equal(b.parseDegiroListRow(sgWrongRatio).listRow.complete,false);
const bnpWrongRatio=source[1].replace('Ratio 10','Bv 10');
assert.equal(b.parseDegiroListRow(bnpWrongRatio).listRow.complete,false);
const sgConflict=source[0].replace('Barriere 3883.48','BAR 3883.48 KO-Schwelle 3884.48');
assert.equal(b.parseDegiroListRow(sgConflict).listRow.complete,false);
assert.equal(b.parseDegiroListRow(source[0].replace('LV 9.99','R 10')).leverage,'');
assert.equal(b.parseDegiroListRow('WKN FH0S6S7 SG Gold Turbo'),null);

const factor='BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1 | DE000PK778A1\nBNP OTC EUR';
const factorParsed=b.parseDegiroListRow(factor);
assert.equal(factorParsed.listRow.complete,false);
assert.equal(b.agreedExcludedDegiroFactorRow([factor,factor]).listRow.excluded,true);
assert.equal(b.agreedDegiroListRow([factor,factor]),null);
console.log('DEGIRO issuer-scoped vocabulary and numeric roles passed');
