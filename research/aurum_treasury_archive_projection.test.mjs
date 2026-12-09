import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash} from 'node:crypto';
import {projectTreasuryArchive} from './aurum_treasury_archive_projection.mjs';
import {ARCHIVE_URL,canonical} from './aurum_treasury_yield_source_contract.mjs';
const header='Date,1 Mo,2 Mo,3 Mo,4 Mo,6 Mo,1 Yr,2 Yr,3 Yr,5 Yr,7 Yr,10 Yr,20 Yr,30 Yr';
const row=(day,n)=>[day,'4.2','4.1','4.1','4.1','4.1','4.0','4','4','4','4',n,'4.65','4.25'].join(',');
const data=[row('12/31/24','4.58'),row('12/30/24','4.6'),row('1/2/24','3.95'),row('1/2/90','7.94')];
const sha=b=>createHash('sha256').update(b).digest('hex');
const at=Date.parse('2026-12-09T19:50:00Z');
function run(lines=data,changes={}){
  const bytes=Buffer.from([header,...lines].join('\r\n')+'\r\n');
  return projectTreasuryArchive({bytes,sourceUrl:ARCHIVE_URL,expectedSha256:sha(bytes),retrievedLocalAt:at,...changes},at+5000);
}
test('only the 2024 development rows, unsigned and not a historical vintage',()=>{
  const result=run();
  assert.equal(result.archiveRows,4);
  assert.deepEqual(result.rows,[{day:'2024-01-02',tenYearBasisPoints:395},
    {day:'2024-12-30',tenYearBasisPoints:460},{day:'2024-12-31',tenYearBasisPoints:458}]);
  assert.equal(result.rowProjectionSha,sha(canonical(result.rows)));
  assert.equal(result.status,'UNSIGNED_CURRENT_ARCHIVE_CANDIDATE');
  for(const k of ['independentWitnessAccepted','independentCalendarVerified','sourceRightsAccepted',
    'historicalVintageVerified','intradayFactor','holdoutOpened','calibrationEligible','productionEligible','realOrders'])
    assert.equal(result[k],false,k);
  assert.equal(result.action,'WAIT');
});
test('reserve, invalid dates, repeated dates and order are rejected',()=>{
  for(const d of ['01/02/25','1/2/26','1/2/89','2/30/24','12/29/24','1/2/24'])
    assert.throws(()=>run([data[0],row(d,'4.5'),...data.slice(1)]));
  assert.throws(()=>run([...data].reverse()));
});
test('missing ten-year value on development day never forward-filled',()=>{
  assert.throws(()=>run([data[0],row('12/30/24',''),...data.slice(2)]));
  const originalGap=run([...data.slice(0,-1),row('1/3/90',''),data.at(-1)]);
  assert.equal(originalGap.missing10Y,1);
  assert.equal(originalGap.developmentRows,3);
  assert.throws(()=>run([data[0],row('12/30/24','4.555'),...data.slice(2)]));
});
test('no altered source, digest, future receipt, partial CSV or oversized raw file',()=>{
  for(const mutation of [{sourceUrl:'https://example.invalid/data.csv'}, {expectedSha256:'0'.repeat(64)}, {retrievedLocalAt:at+9000}])
    assert.throws(()=>run(data,mutation));
  assert.throws(()=>run(data.slice(0,-1)));
  assert.throws(()=>run([data[0],data[1].slice(0,-6),...data.slice(2)]));
  const bytes=Buffer.alloc(1024*1024+1,32);
  assert.throws(()=>run(data,{bytes,expectedSha256:sha(bytes)}));
});
