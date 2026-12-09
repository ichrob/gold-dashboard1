// Synthetic original-source envelopes. No network or private product data.
import assert from 'node:assert/strict';
import test from 'node:test';
import {createHash} from 'node:crypto';
import {readClassicProductInput,composeClassicPacket} from './classic-input-bridge.mjs';
const version='11111111-1111-4111-8111-111111111111';
const minute=Date.parse('2026-12-09T10:00:00Z');
const now=minute+20000;
const isin='DE000TEST009';
const profiles=['trend800nov','normal1000nov','ema3000nov','noema5000nov',
  'trend1000dec','normal1000dec','early1000dec','early5m1000nov'];
const hash=s=>createHash('sha256').update(s).digest('hex');
const quote=()=>({isin,productVerified:true,metadata:{status:1},source:'Synthetic source',
  priceKind:'issuer-chart',quoteAt:new Date(now-5000).toISOString()});
function input() {
  const listJson=JSON.stringify({listOrigin:'degiro-screenshot',listUploadedAt:new Date(minute-3600000).toISOString(),
    products:[{isin,isinConfirmed:true}]});
  return {scope:'classic-original-product-source-v1',scheduledTime:minute,capturedAt:now-1000,
    listJson,listSha256:hash(listJson),quotes:{[isin]:quote()}};
}
function env(payload,actual=version) {
  return {CLASSIC_PRODUCTS_VERSION:version,CLASSIC_PRODUCTS_TOKEN:'x'.repeat(32),
    CLASSIC_PRODUCTS:{async fetch(url,opts){
      assert.equal(url,'https://classic-products.internal/v1/observation');
      assert.equal(opts.redirect,'manual');
      assert.equal(opts.headers.Authorization,'Bearer '+'x'.repeat(32));
      assert.equal(opts.headers['X-Bob-Classic-Products-Version'],version);
      return Response.json(payload,{headers:{'X-Bob-Classic-Products-Version':actual}});
    }}};
}
const read=(packet,held=[],actual=version)=>readClassicProductInput(env(packet,actual),minute,held,()=>now);

test('verified list hash, original observation time and exact quote identity are retained',async()=>{
  const raw=input(), accepted=await read(raw);
  assert.deepEqual(accepted.quotes,raw.quotes);
  assert.equal(accepted.evidence.listSha256,raw.listSha256);
  assert.equal(accepted.evidence.capturedAt,raw.capturedAt);
  assert.equal(accepted.quotes[isin].quoteAt,raw.quotes[isin].quoteAt);
  assert.notEqual(accepted.quotes[isin].quoteAt,new Date(accepted.evidence.capturedAt).toISOString());
  assert.deepEqual(accepted,await read(raw,[isin,isin]));
});

test('missing binding, invalid source revision, altered list and wrong time never fall back',async()=>{
  await assert.rejects(readClassicProductInput({},minute,[],()=>now),/source unavailable/);
  await assert.rejects(read(input(),[],'22222222-2222-4222-8222-222222222222'),/source unavailable/);
  for(const altered of [
    {capturedAt:minute-1}, {capturedAt:now+1},{scheduledTime:minute-60000},
    {listSha256:'0'.repeat(64)}, {scope:'cached-chart'}
  ])await assert.rejects(read({...input(),...altered}),/provenance/);
  for(const list of [
    {listOrigin:'unknown'}, {listUploadedAt:new Date(now+1000).toISOString()},
    {products:[{isin:'INVALID'}]}, {products:[{isin},{isin}]},
    {listCorrection:{at:new Date(now+1000).toISOString(),previousVersion:'a'.repeat(64)}}
  ]){
    const raw=input(), listJson=JSON.stringify({...JSON.parse(raw.listJson),...list});
    await assert.rejects(read({...raw,listJson,listSha256:hash(listJson)}),/identity|correction provenance/);
  }
});

test('incomplete quote coverage, wrong identity or supplied paper-approval are rejected',async()=>{
  for(const quotes of [{}, {[isin]:{...quote(),isin:'other'}}, {[isin]:{...quote(),paperQuoteAccepted:true}},
    {[isin]:{...quote(),paperSelectionOnly:true}}, {[isin]:quote(),extra:{}}]){
    await assert.rejects(read({...input(),quotes}),/coverage/);
  }
  const other='DE000TEST017'; // checksum-valid synthetic holding, never a real position
  await assert.rejects(read(input(),[other]),/coverage|source unavailable/);
});

test('market-only input requires original source and exact eight-profile selection',async()=>{
  const market={now,classicMarket:{direction:'NEUTRAL'},monitoring:{},
    spots:{xaus:4000},barRows:{'5m':[JSON.stringify({open:4000,close:4000})]}};
  const source=await read(input());
  const projected={markets:Object.fromEntries(profiles.map(p=>[p,market.classicMarket])),
    quotes:source.quotes,observedQuoteIsins:[],entryQuoteIsins:[]};
  const select=packet=>Object.fromEntries(Object.keys(packet.markets).map(p=>[p,{choices:[],reasons:['wait']}]));
  await assert.rejects(composeClassicPacket(market,source,profiles,async()=>projected,select,select,true),/original executable issuer venue quote unavailable/);
  await assert.rejects(composeClassicPacket(market,source,profiles,async()=>({...projected,markets:{}}),select,select,false),/projection/);
  await assert.rejects(composeClassicPacket(market,source,profiles,async()=>projected,()=>({}),select,false),/selection incomplete/);
  await assert.rejects(composeClassicPacket({...market,now:source.evidence.capturedAt-1},source,profiles,
    async()=>projected,select,select,false),/expired/);
  const existing=await composeClassicPacket(market,source,profiles,async()=>projected,select,select,false);
  assert.deepEqual(Object.keys(existing.selections),profiles);
  assert.deepEqual(existing.quotes,source.quotes);
  assert.deepEqual(existing.productInputEvidence,{...source.evidence,entryQuoteIsins:[]});
  assert.equal(existing.quotes[isin].paperQuoteAccepted,undefined);
});

test('entry restriction precedes ranking and filters both candidate arrays',async()=>{
  const other='DE000TEST017';
  const raw=input(),list=JSON.parse(raw.listJson);
  list.products.push({isin:other,isinConfirmed:true});
  const listJson=JSON.stringify(list);
  const source=await read({...raw,listJson,listSha256:hash(listJson),
    quotes:{[isin]:quote(),[other]:{...quote(),isin:other}}});
  const market={now,classicMarket:{direction:'LONG'},monitoring:{},
    spots:{xaus:4000},barRows:{'5m':[JSON.stringify({open:4000,close:4000})]}};
  const projection={markets:Object.fromEntries(profiles.map(p=>[p,market.classicMarket])),
    quotes:source.quotes,observedQuoteIsins:[isin,other],entryQuoteIsins:[other]};
  const select=packet=>{
    assert.deepEqual(packet.products.map(p=>p.isin),[other]);
    return Object.fromEntries(Object.keys(packet.markets).map(p=>[p,{
      choices:[{isin},{isin:other,paperOnly:true},{isin:other,estimated:true}],
      researchCandidates:[{isin},{isin:other}]
    }]));
  };
  const result=await composeClassicPacket(market,source,profiles,async()=>projection,select,select,true);
  for(const s of Object.values(result.selections)){
    assert.deepEqual(s.choices,[{isin:other,paperOnly:true}]);
    assert.deepEqual(s.researchCandidates,[{isin:other}]);
  }
  assert.deepEqual(result.productInputEvidence.entryQuoteIsins,[other]);
  assert.deepEqual(result.quotes,source.quotes);
  await assert.rejects(composeClassicPacket(market,source,profiles,
    async()=>({...projection,entryQuoteIsins:[other,other]}),select,select,true),/projection/);
  await assert.rejects(composeClassicPacket(market,source,profiles,
    async()=>({...projection,observedQuoteIsins:[isin]}),select,select,true),/projection/);
});
