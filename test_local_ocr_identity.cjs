'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const {canonicalLocalOcrIdentity:canonical,localOcrImage,appImage}=require('./handset_list_parse');
const ctx={window:{}};vm.runInNewContext(fs.readFileSync('degiro_assistant.js','utf8'),ctx);
const b=ctx.window.BobDegiro;
const id='DE000SQ02JQ6',raw='DEOOOSQO2JQ6',other='DE000FG8NHQ3';
const row=`SG Gold Turbo Unlimited Mini Call BAR 2166 BP 2126.05 Bv 10 | ${raw} Societe Generale OTC EUR`;
assert.equal(canonical(raw),id);assert.equal(canonical(raw.toLowerCase()),id);
assert.equal(canonical(other),other);
assert.equal(canonical('DEOOOSQO2JQ5'),null);
assert.equal(canonical('DEOOOPU8APE4'),null,'Do not introduce context-specific reviewed aliases into this path');
const local={expectedIsins:[id],passes:[[row],[row]]};
assert.deepEqual(localOcrImage(local),[row,row],'Original optical spelling must survive');
assert.equal(appImage({before:[row],after:[row]}),null,'Accessibility text remains exact');
for(const wrong of [row.replace(raw,other),row.replace(raw,'DEOOOSQO2JQ5'),row.replace(raw,raw+' '+id),row.replace('BP 2126.05','BP 21O6.05')]){
 assert.equal(localOcrImage({expectedIsins:[id],passes:[[wrong],[wrong]]}),null);
}
for(let n=1;n<=100;n++){
 const stem='DE000ZZ'+String(n).padStart(4,'0');
 const valid=Array.from({length:10},(_,i)=>stem+i).find(b.validIsin);
 assert.equal(canonical(valid),valid);
 for(const prefix of ['DEOOO','DEQO0','DE000']){
  const optical=prefix+valid.slice(5).replace(/0/g,'O').replace(/1/g,'I');
  const expected=b.validIsin(optical)&&optical.startsWith('DE000')?optical:valid;
  assert.equal(canonical(optical),expected);
  assert.equal(canonical(optical),b.normalizeOcrIsin(optical).isin,'Same restricted server glyph rule');
 }
}
console.log('Local OCR raw-evidence preservation, checksum, wrong-ID rejection, numeric isolation and 300 server-parity cases passed.');

// Optical label recovery is confined to SG titles and preserves raw evidence.
const {normalizeLocalOcrLabels:labels,parse}=require('./handset_list_parse');
const optical=row.replace('Bv 10','By 10');
assert.deepEqual(localOcrImage({expectedIsins:[id],passes:[[optical],[optical]]}),[optical,optical]);
assert.equal(appImage({before:[optical],after:[optical]}),null);
assert.equal(labels(optical),row);
for(const token of ['By 1O','By I0','By 10O','By -10','Buy 10']) {
 const bad=row.replace('Bv 10',token);
 assert.equal(labels(bad),bad,'Never repair numeric glyphs or guessed label words');
 assert.equal(localOcrImage({expectedIsins:[id],passes:[[bad],[bad]]}),null);
}
assert.equal(labels('BNP'+optical.slice(2)),'BNP'+optical.slice(2));
assert.equal(labels(row+' By 10'),row+' By 10','Never edit a footer');
assert.equal(localOcrImage({expectedIsins:[id],passes:[[optical.replace('By 10','By 10 Bv 100')],[optical]]}),null);
console.log('Scoped local By/Bv label recovery passed; raw text, numbers and accessibility remain unchanged.');

const unreadable=row.replace(raw,other).replace('BP 2126.05','BP 21O6.05');
const both={expectedIsins:[id,other],passes:[[row,unreadable],[row,unreadable]]};
assert.deepEqual(localOcrImage(both),[row,row]);
const plain=row.replace(raw,id);
assert.deepEqual(appImage({before:[plain,unreadable],after:[plain,unreadable]}),[plain,plain]);
assert.equal(localOcrImage({...both,passes:[[row,unreadable],[row,unreadable+' Portfolio']]}),null);

const {productCoverage}=require('./handset_list_parse');
const evidence=productCoverage([{localOcr:both},{appText:{before:[plain],after:[plain]}}]);
assert.deepEqual(evidence.products,[{isin:id,images:[1,2],complete:true},{isin:other,images:[1],complete:false,unverifiedFields:['strike']}]);
assert.deepEqual(productCoverage([{duplicate:true,localOcr:both}]).products,[]);

const ids=Array.from({length:10},(_,i)=>{
 const stem='DE000ZX'+String(i).padStart(4,'0');
 return Array.from({length:10},(_,d)=>stem+d).find(b.validIsin);
});
const readRows=ids.map((isin,i)=>plain.replace(id,isin).replace('Bv 10',i===2?'Bv ?':'Bv 10'));
const attachment={appText:{before:readRows,after:readRows}};
const paired=appImage(attachment.appText);
const captureAt='2026-11-22T19:22:00Z';
assert.throws(()=>parse([paired],captureAt,[true],[],[attachment],{}));
const excluded=parse([paired],captureAt,[true],[],[attachment],{[ids[2]]:{reason:'knocked_out',date:'2026-11-19',source:'fixture'}});
assert.deepEqual(excluded.items.map(p=>p.isin),ids);
assert.equal(excluded.items[2].listRow.excluded,true);
assert.equal(excluded.items[2].listRow.complete,false);
assert.equal(excluded.evidence.products[2].listVenueEvidence,null);

// Coverage diagnostics cannot turn disagreement into a missing ratio or a vote.
for (const [from,to,reason] of [['2166','2167','ko-conflict'],['Bv 10','Bv 100','ratio-conflict'],
                                ['EUR','CHF','currency-conflict'],['2126.05','2126.15','strike-conflict']]) {
 const change={expectedIsins:[id],passes:[[row],[row.replace(from,to)]]};
 const report=productCoverage([{localOcr:change}]).products[0];
 assert.equal(report.complete,false);
 assert.deepEqual(report.unverifiedFields,[reason]);
 assert.equal(JSON.stringify(report).includes('2166'),false);
}
const unmatched={appText:{before:[plain],after:[plain+' ']}};
assert.deepEqual(productCoverage([unmatched]).products[0].unverifiedFields,['row-format']);

// No detail observation can create a product absent from the original pair.
{
 const expectedIsins=ids.slice(0,4);
 const first=expectedIsins.map(x=>plain.replace(id,x));
 const second=first.slice();second[2]=second[2].replace('2166','2168');
 const localOcr={expectedIsins,passes:[first,second]};
 const rest=ids.slice(4).map(x=>plain.replace(id,x));
 const appText={before:rest,after:rest};
 const observed='2026-11-22T19:30Z',batch='a'.repeat(32);
 const digest=require('node:crypto').createHash('sha256').update(JSON.stringify(
   [batch,observed,ids[2],'SG','LONG','EUR',2166,2126.05,10])).digest('hex');
 const review={batch,observed,digest};
 const run=(proof,at=captureAt,exclusions={})=>parse([localOcrImage(localOcr),appImage(appText)],at,
   [false,true],[true,false],[{localOcr},{appText}],exclusions,[],proof);
 assert.throws(()=>run(null));
 for(const change of [{batch:'b'.repeat(32)},{digest:'0'.repeat(64)},{observed:'2026-11-22T19:21Z'}])
  assert.throws(()=>run({...review,...change}));
 assert.throws(()=>run(review,'2026-11-21T19:22:00Z'));
 const good=run(review);
 assert.equal(good.items.length,10);
 assert.equal(good.items[2].listRow.ownerTermsAt,observed);
 assert.equal(good.items[2].listRow.crossChecked,false);
 assert.equal(good.evidence.products[2].ko,2166);
 assert.equal(good.evidence.products[2].quote,null);
 assert.equal(good.evidence.products[2].listVenueEvidence,null);
 assert.equal(good.evidence.listUploadedAt,captureAt);
 assert.equal(run(review,captureAt,{[ids[2]]:{reason:'knocked_out'}}).items[2].listRow.excluded,true);
 second[2]=second[2].replace('2126.05','2127.05');
 assert.throws(()=>run(review));
}
