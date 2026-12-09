import assert from 'node:assert/strict';
import test from 'node:test';
import {gzipSync} from 'node:zlib';
import {createHash} from 'node:crypto';
import {analyzeMifirDelayedFile} from './aurum_mifir_delayed_spread.mjs';

const filename='XSTU-pretrade-20261209T1846.json.gz';
const sourceIndex='https://www.boerse-stuttgart.de/de-de/fuer-geschaeftspartner/reports/mifir-ii-delayed-data/xstu-pre-trade/';
const retrievedAt=Date.parse('2026-12-09T19:02:00Z');
const one='DE000TEST009',two='DE000TEST017';
const row=(isin=one,time='2026-12-09T18:46:20.123456Z')=>({
  Type:'pre-trade',VenueOfPublication:'XSTU',Isin:isin,FirmAttrib:0,
  Bid:9.9,BidSize:100,Ask:10,AskSize:100,TransactionTime:time,PriceCurrency:'EUR',InstrumentStatus:' '
});
const pack=(data,extra={})=>{
  const compressed=gzipSync(typeof data==='string'?data:JSON.stringify(data));
  return {compressed,filename,compressedSha256:createHash('sha256').update(compressed).digest('hex'),
    sourceIndex,retrievedAt,listedIsins:[one],...extra};
};
test('delayed original pair is research only and kept at the original clock',async()=>{
  const r=await analyzeMifirDelayedFile(pack([row(two),row()]));
  assert.equal(r.status,'delayed_spread_candidates');
  assert.equal(r.matchedListedCount,1);
  assert.equal(r.archiveRows,2);
  assert.equal(r.spreadCandidates[0].originalAt,'2026-12-09T18:46:20.123456Z');
  assert.equal(r.spreadCandidates[0].receivedAt,retrievedAt);
  assert.equal(r.action,'WAIT');
  for(const k of ['productionEligible','realOrders','fullProductCostsVerified','liveQuoteVerified','sourceRightsVerified','holdoutEligible'])assert.equal(r[k],false);
});
test('zero matching ISIN is a real coverage failure, not a fabricated zero spread',async()=>{
  const r=await analyzeMifirDelayedFile(pack([row(two)]));
  assert.equal(r.status,'no_matching_product_observations');
  assert.equal(r.matchedRows,0);
  assert.deepEqual(r.spreadCandidates,[]);
});
test('exact alternate timestamp schema and microsecond ordering',async()=>{
  const earlier=row(),later=row(one,'2026-12-09T18:46:20.123457Z');
  later.TransactionTimestamp=later.TransactionTime;delete later.TransactionTime;delete later.FirmAttrib;
  later.Bid=9.8;
  const r=await analyzeMifirDelayedFile(pack([later,earlier]));
  assert.equal(r.alternateTimestampRows,1);
  assert.equal(r.spreadCandidates[0].bid,9.8);
});
test('same original time with conflicting row values is not silently resolved',async()=>{
  const r=await analyzeMifirDelayedFile(pack([row(),{...row(),Bid:9.8}]));
  assert.equal(r.ambiguousListedCount,1);
  assert.deepEqual(r.spreadCandidates,[]);
});
test('expired identity, future timestamps, unpaired quotes and corrupt source fail closed',async()=>{
  for(const p of [
    pack([row()],{compressedSha256:'0'.repeat(64)}),
    pack([row()],{sourceIndex:'https://invalid.example'}),
    pack([row()],{filename:'XSTU-pretrade-20261209T1847.json.gz'}),
    pack([row()],{retrievedAt:Date.parse('2026-12-09T19:01:00Z')}),
    pack([{...row(),VenueOfPublication:'OTC'}]),
    pack('[{} ,]'),pack('['+JSON.stringify(row())+',]'),
  ])await assert.rejects(analyzeMifirDelayedFile(p));
  const r=await analyzeMifirDelayedFile(pack([{...row(),Ask:0,AskSize:0}]));
  assert.deepEqual(r.spreadCandidates,[]);
});
