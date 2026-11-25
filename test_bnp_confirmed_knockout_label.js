// Minimal regression of Bob's real audit-panel headline, not a duplicated formatter.
// The test intentionally exercises the embedded JS function in the Python UI source.
'use strict';
const fs = require('node:fs');
const assert = require('node:assert/strict');
const source = fs.readFileSync('degiro_product_audit_panel.py', 'utf8');
const match = source.match(/function productCardHeadline\(reportStatus,item\)\{([\s\S]*?)\n \}/);
assert.ok(match, 'actual Bob audit-panel headline function must exist');
const headline = new Function('reportStatus', 'item', match[1]);
const isin = 'DE000PJ74D83';
assert.equal(headline('ok', {isin,state:'terminated',
  sourceStatusEvidence:{issuerTerminal:true,terminalKind:'knocked_out'}}),
  isin+' – ausgenockt');
assert.equal(headline('stale', {isin,state:'terminated',
  sourceStatusEvidence:{issuerTerminal:true,terminalKind:'knocked_out'}}),
  isin+' – ausgenockt');
assert.equal(headline('ok', {isin,state:'terminated',
  sourceStatusEvidence:{issuerTerminal:true,terminalKind:null}}),
  isin+' · Produkt beendet');
assert.equal(headline('ok', {isin,state:'incomplete',missing:['quote']}),
  '⚠ '+isin+' · Fehlende Nachweise: 1');
console.log('BNP exact knockout UI label: passed');
