// Second local technical check of the *unsigned* receipt: a distinct PDF
// layout extraction and JS normalization. No network, model or holdout access.
import assert from 'node:assert/strict';
import {readFileSync, lstatSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import path from 'node:path';

const [directory,receiptPath] = process.argv.slice(2);
if (!directory || !receiptPath || process.env.RENDER || process.env.RENDER_SERVICE_ID)
  throw Error('local external-only verification requires archive and receipt paths');
const days=['2024-01-31','2024-03-20','2024-05-01','2024-06-12',
  '2024-07-31','2024-09-18','2024-11-07','2024-12-18'];
const sha=x=>createHash('sha256').update(x).digest('hex');
const safeRead=(name,bound)=>{
  const s=lstatSync(name);
  if(!s.isFile()||s.size<1||s.size>bound)throw Error('unexpected local artifact');
  const b=readFileSync(name);
  if(b.byteLength!==s.size)throw Error('artifact size changed');
  return b;
};
const unpack=JSON.parse(safeRead(receiptPath,65536));
const payload=unpack.payload;
const canonical=x=>{
  if(x===null||typeof x==='boolean'||typeof x==='string')return JSON.stringify(x);
  if(typeof x==='number'&&Number.isSafeInteger(x))return String(x);
  if(Array.isArray(x))return '['+x.map(canonical).join(',')+']';
  if(x&&Object.getPrototypeOf(x)===Object.prototype)
    return '{'+Object.keys(x).sort().map(k=>JSON.stringify(k)+':'+canonical(x[k])).join(',')+'}';
  throw Error('noncanonical receipt value');
};
assert.equal(sha(canonical(payload)),unpack.payloadSha);
assert.equal(unpack.signature,null);
assert.equal(payload.action,'WAIT');
for(const flag of ['independentAccepted','historicalReceiptVerified','holdoutOpened','productionEligible','realOrders'])
  assert.equal(payload[flag],false);
assert.deepEqual(payload.entries.map(x=>x.day),days);
const n=s=>s.normalize('NFKC').replace(/[’‘]/g,"'").replace(/[“”]/g,'"')
  .replace(/[‐‑–−]/g,'-').replace(/\s+/gu,' ').trim();
let bytes=0,count=0;
for(const item of payload.entries){
  const name=path.join(directory,item.day+'.pdf');
  const p=safeRead(name,2_000_000),html=safeRead(path.join(directory,item.day+'.visible.txt'),65536);
  assert.equal(sha(p),item.pdfSha);assert.equal(sha(html),item.visibleTextSha);
  assert.equal(p.byteLength,item.pdfBytes);bytes+=p.byteLength;
  const extract=page=>execFileSync('pdftotext',['-layout','-f',String(page),'-l',String(page),name,'-'],
    {encoding:'utf8',timeout:8000,maxBuffer:65536});
  const a=extract(1),b=extract(2),h=html.toString('utf8');
  const start=a.indexOf('Recent indicators'),more=a.indexOf('(more)');
  const footer=b.search(/^\s*-0-\s*$/m),hs=h.indexOf('Recent indicators'),he=h.indexOf('For media inquiries');
  assert.ok(start>=0&&more>start&&footer>=0&&hs>=0&&he>hs);
  const body=n(a.slice(start,more)+' '+b.slice(0,footer).replace(/^\s*-2-\s*/,''));
  const visible=n(h.slice(hs,he));
  assert.equal(body,visible);
  assert.equal(sha(body),item.statementBodySha);
  assert.equal(Buffer.byteLength(body),item.statementBodyBytes);
  count++;
}
assert.equal(count,8);assert.equal(bytes,payload.totalPdfBytes);
console.log(JSON.stringify({matchedStatements:count,pdfBytes:bytes,receiptSha:unpack.payloadSha,
  independentWitness:false,holdoutOpened:false,productionEligible:false}));
