'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const list=require('./handset_list_parse.js');
const ctx={window:{}};
vm.runInNewContext(fs.readFileSync('degiro_assistant.js','utf8'),ctx);
const b=ctx.window.BobDegiro;

// Text transcribed from the TWO owner-supplied 21 Nov 2026 DEGIRO images.
// These tests exercise grammar on transcribed rows, not optical success from
// the screenshots or any live trade/source freshness. 5 top + 5 lower rows.
const top=[
 'SG Gold Turbo BEST Open-End Put BAR 3903.18 BP 3903.18 Bv 10 | DE000FB084D1\nSociete Generale OTC EUR',
 'BNP GOLD (COMEX) DEC. 26 Faktor 15 Long R 1 | DE000PU0D101\nBNP OTC EUR',
 'BNP GOLD Unlimited Long SL 3692.9491 STR 3692.9491 R 10 | DE000PJ74D83\nBNP OTC EUR',
 'SG Gold Future Turbo BEST Open-End Put BAR 3883.48 BP 3883.48 Bv 10 | DE000FH0S6S7\nSociete Generale OTC EUR',
 'BNP GOLD (COMEX) DEC. 26 Constant Leverage short R 1 | DE000PK778A1\nBNP OTC EUR'
];
const lower=[
 'SG Gold Turbo BEST Open-End Put BAR 3777.18 BP 3777.18 Bv 10 | DE000FB1FU59\nSociete Generale OTC EUR',
 'SG Gold Turbo BEST Open-End Call BAR 3512.05 BP 3512.05 Bv 10 | DE000SX7PE74\nSociete Generale OTC EUR',
 'BNP GOLD Unlimited Long SL 3717.4396 STR 3717.4396 R 10 | DE000PJ77NE7\nBNP OTC EUR',
 'SG Gold Knock-Out Warrant Call BAR 3400 BP 3400 Bv 10 18/12/2026 | DE000FG0SGZ2\nSociete Generale OTC CHF',
 'SG Gold Turbo BEST Open-End Call BAR 3200.45 BP 3200.45 Bv 10 | DE000SJ4GZ72\nSociete Generale OTC EUR'
];
const all=[...top,...lower];
const ids=all.map(text=>(text.match(/\bDE[A-Z0-9]{10}\b/)||[])[0]);
assert.equal(all.length,10);
assert.equal(new Set(ids).size,10);
assert(ids.every(b.validIsin),'every transcribed screenshot identity has valid check digit');
const faktorIsins=['DE000PU0D101','DE000PK778A1'];
for(const id of faktorIsins){
 const text=all.find(s=>s.includes(id));
 const row=b.parseDegiroListRow(text);
 assert.equal(row.isin,id);
 assert.equal(row.listRow.complete,false,'factor never gets KO grammar');
 const excluded=b.agreedExcludedDegiroFactorRow([text,text]);
 assert.equal(excluded?.listRow?.excluded,true);
 assert.equal(excluded?.listRow?.complete,false);
 assert.equal(excluded?.listRow?.isExecutableQuote,false);
 assert.equal(b.agreedDegiroListRow([text,text]),null,'factor cannot enter KO consensus');
 assert.equal(b.evaluateProduct({isin:id,name:row.name}).ok,false);
}
for(const text of all.filter(s=>!faktorIsins.some(id=>s.includes(id)))){
 assert.equal(b.parseDegiroListRow(text)?.listRow?.complete,true,'KO original must retain complete fields: '+text);
}
for(const rows of [top,lower]){
 const semantic=list.appImage({before:rows,after:[...rows]});
 assert(semantic && semantic.length===2,'all five app-text rows, including factors, stay exportable');
 assert.equal(semantic[0],rows.join('\n'),'app row transcripts remain unchanged');
}
const originalImages=[
 [top.join('\n'),top.join('\n')],
 [lower.join('\n'),lower.join('\n')]
];
const result=list.parse(originalImages,'2026-11-21T16:52:00Z');
assert.equal(result.items.length,10,'all ORIGINAL products must be recorded, no synthetic replacement');
assert.deepEqual(result.items.map(r=>r.isin),ids);
const factors=result.items.filter(r=>r.listRow.excluded===true);
const kos=result.items.filter(r=>r.listRow.complete===true);
assert.equal(factors.length,2,'factor and constant leverage are both excluded');
assert.equal(kos.length,8,'two exclusions leave eight, not nine KO products');
assert.deepEqual(factors.map(r=>r.isin),faktorIsins);
assert.equal(result.evidence.products.length,10,'10-row source evidence preserved');
assert.equal(result.evidence.products.every(p=>p.price===null),true,'list screenshots are not executable quotes');
const constant=top[4];
const fused=constant.replace('Constant Leverage short','ConstantLeverageshort');
assert.equal(list.normalizeLayout(fused),constant,
 'OCR-only label normalization restores factor identity without changing terms');
assert.equal(b.agreedExcludedDegiroFactorRow(
 [list.normalizeLayout(fused),list.normalizeLayout(fused)])?.listRow.excluded,true);
assert.equal(b.agreedExcludedDegiroFactorRow([constant,constant.replace('EUR','CHF')]),null,
 'cross-pass venue/currency mismatch must remain unconfirmed');
assert.equal(b.agreedExcludedDegiroFactorRow([constant,constant.replace('short','Long')]),null,
 'cross-pass direction mismatch must remain unconfirmed');
const fakeKo=constant.replace('short R 1','short BAR 3700 BP 3700 R 1');
assert.equal(b.parseDegiroListRow(fakeKo).listRow.complete,false,
 'Constant Leverage must never be rescued into KO by injected terms');
assert.equal(b.agreedDegiroListRow([fakeKo,fakeKo]),null);
assert.throws(()=>list.parse([originalImages[0]],'2026-11-21T16:52:00Z'),
 /Ten complete distinct rows required/, 'partial original list must not be marked successful');
console.log('Nov 21 screenshot-text regression: 10 original rows, 2 excluded factors, 8 KO candidates, strict server gate');
