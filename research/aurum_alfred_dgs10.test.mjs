import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {deflateRawSync} from 'node:zlib';
import {VERSION,SOURCE_URL,HELP_URL,RIGHTS_URL,FRED_TERMS_URL,RIGHTS_STATE,crc32,readAlfredDgs10InitialRelease} from './aurum_alfred_dgs10.mjs';

let n=0;const check=(v,m)=>{assert.ok(v,m);n++;};
const sha=b=>createHash('sha256').update(b).digest('hex');
function zip(entries,{deflate=false,flags=0}={}){
  const locals=[],centrals=[];let offset=0;
  for(const entry of entries){
    const name=Buffer.from(entry.name),plain=Buffer.from(entry.text),packed=deflate?deflateRawSync(plain):plain;
    const method=deflate?8:0,crc=crc32(plain),local=Buffer.alloc(30);
    local.writeUInt32LE(0x04034b50);local.writeUInt16LE(20,4);local.writeUInt16LE(flags,6);local.writeUInt16LE(method,8);
    local.writeUInt32LE(crc,14);local.writeUInt32LE(packed.length,18);local.writeUInt32LE(plain.length,22);local.writeUInt16LE(name.length,26);
    locals.push(local,name,packed);
    const central=Buffer.alloc(46);central.writeUInt32LE(0x02014b50);central.writeUInt16LE(20,4);central.writeUInt16LE(20,6);
    central.writeUInt16LE(flags,8);central.writeUInt16LE(method,10);central.writeUInt32LE(crc,16);central.writeUInt32LE(packed.length,20);
    central.writeUInt32LE(plain.length,24);central.writeUInt16LE(name.length,28);central.writeUInt32LE(offset,42);
    centrals.push(central,name);offset+=local.length+name.length+packed.length;
  }
  const centralAt=offset,centralBytes=Buffer.concat(centrals),end=Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50);end.writeUInt16LE(entries.length,8);end.writeUInt16LE(entries.length,10);
  end.writeUInt32LE(centralBytes.length,12);end.writeUInt32LE(centralAt,16);
  return Buffer.concat([...locals,centralBytes,end]);
}
const text=['observation_date\tDGS10\trealtime_start_date','2024-01-02\t4.33\t2024-01-03',
  '2024-01-03\tND\t2024-01-04','2024-01-04\t4.29\t2024-01-05','2025-01-02\t99.99\t2025-01-03',''].join('\n');
const archive=zip([{name:'README.txt',text:'synthetic test fixture only'},{name:'DGS10.txt',text}],{deflate:true});
const manifest={version:VERSION,sourceUrl:SOURCE_URL,helpUrl:HELP_URL,originalSeriesRightsEvidenceUrl:RIGHTS_URL,
  fredTermsUrl:FRED_TERMS_URL,seriesId:'DGS10',syntheticFixture:true,archiveSource:'SYNTHETIC_TEST',specificWrittenPermissionVerified:false,
  exportMode:'initial_release_only',independentAcceptanceVerified:true,rightsVerified:true,freeAcquisitionVerified:true,
  newAccountUsed:false,apiKeyUsed:false,renderUsed:false,d1Used:false,archiveSha256:sha(archive),delimiter:'\t',
  header:['observation_date','DGS10','realtime_start_date'],developmentEnd:'2024-12-31',holdoutStart:'2025-01-01'};
const result=readAlfredDgs10InitialRelease(archive,manifest);
check(result.status==='accepted_synthetic_parser_fixture_only'&&result.rightsBasis==='SYNTHETIC_TEST_ONLY','accepted synthetic contract');
check(result.action==='WAIT'&&!result.productionEligible&&!result.holdoutPermitted,'always research WAIT');
check(result.total===4&&result.development.length===3&&result.missing===1&&result.sealed===1,'row accounting');
check(result.development[0].value===4.33&&result.development[2].value===4.29,'development values');
check(result.development[1].value===null&&result.development[1].status==='missing_no_forward_fill','missing not filled');
check(result.development.every(x=>x.observationDate<'2025-01-01'),'holdout value not exposed');
check(!JSON.stringify(result).includes('99.99'),'sealed numeric value absent');
check(result.development[0].earliestUsableAt===Date.UTC(2024,0,5),'two-day conservative availability');
check(result.development[0].availableAtKind==='conservative_date_bound_not_receipt_time','not receipt minute');
check(result.availabilityMeaning.includes('never an observed receipt minute'),'explicit limitation');
check(RIGHTS_STATE==='blocked_for_software_ml_ai_without_independently_verified_written_permission','current terms gate explicit');
check(JSON.stringify(readAlfredDgs10InitialRelease(archive,manifest))===JSON.stringify(result),'deterministic');

const stored=zip([{name:'DGS10.csv',text:text.replaceAll('\t',',')}]);
const comma={...manifest,archiveSha256:sha(stored),delimiter:','};
check(readAlfredDgs10InitialRelease(stored,comma).development.length===3,'stored comma form');
const rejects=[
  [archive,{...manifest,sourceUrl:'https://example.invalid'}],
  [archive,{...manifest,helpUrl:'https://example.invalid'}],[archive,{...manifest,originalSeriesRightsEvidenceUrl:'https://example.invalid'}],
  [archive,{...manifest,fredTermsUrl:'https://example.invalid'}],[archive,{...manifest,syntheticFixture:false}],
  [archive,{...manifest,archiveSource:'ALFRED'}],[archive,{...manifest,specificWrittenPermissionVerified:true}],
  [archive,{...manifest,exportMode:'all_observations'}],[archive,{...manifest,independentAcceptanceVerified:false}],
  [archive,{...manifest,rightsVerified:false}],[archive,{...manifest,freeAcquisitionVerified:false}],
  [archive,{...manifest,newAccountUsed:true}],[archive,{...manifest,apiKeyUsed:true}],[archive,{...manifest,renderUsed:true}],
  [archive,{...manifest,d1Used:true}],[archive,{...manifest,developmentEnd:'2025-12-31'}],
  [archive,{...manifest,holdoutStart:'2026-01-01'}],[archive,{...manifest,header:['date','value','vintage']}],
  [zip([{name:'DGS10.txt',text:text.replace('observation_date','date')}]),{...manifest}],
  [zip([{name:'DGS10.txt',text:text.replace('2024-01-03\tND','2024-01-02\tND')}]),{...manifest}],
  [zip([{name:'DGS10.txt',text:text.replace('2024-01-05','2024-01-03')}]),{...manifest}],
  [zip([{name:'DGS10.txt',text:text.replace('4.33','31.0')}]),{...manifest}],
  [zip([{name:'../DGS10.txt',text}]),{...manifest}],[zip([{name:'a.txt',text},{name:'b.csv',text}]),{...manifest}],
  [zip([{name:'DGS10.txt',text}],{flags:1}),{...manifest}]
];
check(readAlfredDgs10InitialRelease(archive,{...manifest,archiveSha256:'0'.repeat(64)}).status==='WAIT','digest mismatch rejected');
const assertedPermission={...manifest,syntheticFixture:false,archiveSource:'ALFRED_DOWNLOAD_FORM',
  specificWrittenPermissionVerified:true,specificWrittenPermissionSha256:'a'.repeat(64),
  approvedUseCase:'AURUM_NONCOMMERCIAL_RESEARCH_SOFTWARE'};
check(readAlfredDgs10InitialRelease(archive,assertedPermission).status==='WAIT','unverified permission assertion cannot unlock actual ALFRED data');
for(const [i,[bad,base]] of rejects.entries()){const m={...base,archiveSha256:sha(bad)};check(readAlfredDgs10InitialRelease(bad,m).status==='WAIT','invalid input rejected '+i);}
const corrupt=zip([{name:'DGS10.txt',text}]);corrupt[30+Buffer.byteLength('DGS10.txt')+2]^=1;
check(readAlfredDgs10InitialRelease(corrupt,{...manifest,archiveSha256:sha(corrupt)}).status==='WAIT','corrupt member rejected');
check(readAlfredDgs10InitialRelease(Buffer.alloc(0),{...manifest,archiveSha256:sha(Buffer.alloc(0))}).status==='WAIT','empty rejected');
check(readAlfredDgs10InitialRelease(archive,null).status==='WAIT','manifest required');
console.log('AURUM ALFRED DGS10 assertions passed: '+n);
