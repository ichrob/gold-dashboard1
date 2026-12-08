/* Offline-only ALFRED DGS10 Initial Release reader for AURUM research.
 * It never downloads data and never turns a dated vintage into a receipt time. */
import {createHash} from 'node:crypto';
import {inflateRawSync} from 'node:zlib';

const VERSION='aurum-alfred-dgs10-v1';
const SOURCE_URL='https://alfred.stlouisfed.org/series/downloaddata?seid=DGS10';
const HELP_URL='https://alfred.stlouisfed.org/help/downloaddata';
const RIGHTS_URL='https://www.federalreserve.gov/disclaimer.htm';
const FRED_TERMS_URL='https://fred.stlouisfed.org/legal/';
const RIGHTS_STATE='blocked_for_software_ml_ai_without_independently_verified_written_permission';
const MAX_ARCHIVE=16*1024*1024,MAX_TEXT=4*1024*1024,MAX_ROWS=100_000,MAX_ENTRIES=8;
const SHA=/^[0-9a-f]{64}$/;
const DATE=/^(\d{4})-(\d{2})-(\d{2})$/;

function sha256(value){return createHash('sha256').update(value).digest('hex');}
function wait(reason){return {version:VERSION,status:'WAIT',action:'WAIT',productionEligible:false,holdoutPermitted:false,reason};}
function crc32(buffer){
  let crc=0xffffffff;
  for(const byte of buffer){crc^=byte;for(let i=0;i<8;i++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);}
  return (crc^0xffffffff)>>>0;
}
function safeDate(text){
  const m=DATE.exec(text);if(!m)throw Error('invalid date');
  const ms=Date.UTC(+m[1],+m[2]-1,+m[3]);
  if(new Date(ms).toISOString().slice(0,10)!==text)throw Error('invalid date');
  return ms;
}
function acceptedManifest(m,archive){
  if(!m||m.version!==VERSION||m.sourceUrl!==SOURCE_URL||m.helpUrl!==HELP_URL||
    m.originalSeriesRightsEvidenceUrl!==RIGHTS_URL||m.fredTermsUrl!==FRED_TERMS_URL||
    m.seriesId!=='DGS10'||m.exportMode!=='initial_release_only'||
    m.independentAcceptanceVerified!==true||m.rightsVerified!==true||m.freeAcquisitionVerified!==true||
    m.newAccountUsed!==false||m.apiKeyUsed!==false||m.renderUsed!==false||m.d1Used!==false||
    !SHA.test(m.archiveSha256||'')||m.archiveSha256!==sha256(archive)||
    !['\t',','].includes(m.delimiter)||
    JSON.stringify(m.header)!==JSON.stringify(['observation_date','DGS10','realtime_start_date'])||
    m.developmentEnd!=='2024-12-31'||m.holdoutStart!=='2025-01-01')throw Error('unaccepted acquisition manifest');
  // FRED/ALFRED terms independently govern the export even where the original
  // Board series is public domain. A software/model pipeline therefore needs
  // explicit written permission unless this is a synthetic parser fixture.
  if(m.syntheticFixture===true){
    if(m.archiveSource!=='SYNTHETIC_TEST'||m.specificWrittenPermissionVerified!==false)
      throw Error('invalid synthetic fixture declaration');
  }else{
    // A manifest assertion or a hex digest is not evidence that the Bank granted
    // an exception to the current FRED/ALFRED software/ML/AI prohibition.  No
    // trusted permission signer is configured, so actual ALFRED content must
    // remain unusable even if an input claims that permission exists.
    throw Error('independently verifiable ALFRED written permission absent');
  }
}
function endRecord(buffer){
  const floor=Math.max(0,buffer.length-65_557);
  for(let i=buffer.length-22;i>=floor;i--)if(buffer.readUInt32LE(i)===0x06054b50)return i;
  throw Error('zip end record absent');
}
function archiveText(buffer){
  if(!Buffer.isBuffer(buffer)||buffer.length<22||buffer.length>MAX_ARCHIVE)throw Error('archive budget');
  const end=endRecord(buffer),disk=buffer.readUInt16LE(end+4),centralDisk=buffer.readUInt16LE(end+6);
  const onDisk=buffer.readUInt16LE(end+8),entries=buffer.readUInt16LE(end+10);
  const centralSize=buffer.readUInt32LE(end+12),centralAt=buffer.readUInt32LE(end+16);
  const comment=buffer.readUInt16LE(end+20);
  if(disk||centralDisk||entries!==onDisk||entries<1||entries>MAX_ENTRIES||
    end+22+comment!==buffer.length||centralAt+centralSize!==end)throw Error('unsupported zip layout');
  let p=centralAt,candidate=null;
  for(let i=0;i<entries;i++){
    if(p+46>end||buffer.readUInt32LE(p)!==0x02014b50)throw Error('bad central record');
    const flags=buffer.readUInt16LE(p+8),method=buffer.readUInt16LE(p+10),crc=buffer.readUInt32LE(p+16);
    const compressed=buffer.readUInt32LE(p+20),size=buffer.readUInt32LE(p+24);
    const nameLen=buffer.readUInt16LE(p+28),extra=buffer.readUInt16LE(p+30),note=buffer.readUInt16LE(p+32);
    const localAt=buffer.readUInt32LE(p+42),external=buffer.readUInt32LE(p+38);
    if(flags&1||![0,8].includes(method)||size>MAX_TEXT||compressed>MAX_ARCHIVE||
      (compressed&&size/compressed>250)||((external>>>16)&0xf000)===0xa000)throw Error('unsafe zip member');
    if(p+46+nameLen+extra+note>end)throw Error('truncated central record');
    const name=buffer.subarray(p+46,p+46+nameLen).toString('utf8');
    if(!name||name.includes('\\')||name.startsWith('/')||name.split('/').some(x=>x==='..'))throw Error('unsafe member name');
    const base=name.split('/').at(-1).toLowerCase();
    if((base.endsWith('.txt')||base.endsWith('.csv'))&&!base.startsWith('readme')){
      if(candidate)throw Error('ambiguous data member');
      candidate={name,flags,method,crc,compressed,size,localAt};
    }
    p+=46+nameLen+extra+note;
  }
  if(p!==end||!candidate)throw Error('data member absent');
  const c=candidate,o=c.localAt;
  if(o+30>centralAt||buffer.readUInt32LE(o)!==0x04034b50)throw Error('bad local record');
  const flags=buffer.readUInt16LE(o+6),method=buffer.readUInt16LE(o+8),nameLen=buffer.readUInt16LE(o+26),extra=buffer.readUInt16LE(o+28);
  const name=buffer.subarray(o+30,o+30+nameLen).toString('utf8'),start=o+30+nameLen+extra,finish=start+c.compressed;
  if(flags!==c.flags||method!==c.method||name!==c.name||finish>centralAt)throw Error('central/local mismatch');
  const packed=buffer.subarray(start,finish),plain=method===0?Buffer.from(packed):inflateRawSync(packed,{maxOutputLength:MAX_TEXT});
  if(plain.length!==c.size||crc32(plain)!==c.crc||plain.includes(0))throw Error('member integrity mismatch');
  return plain.toString('utf8');
}
function parseRows(text,m){
  if(text.charCodeAt(0)===0xfeff)text=text.slice(1);
  const lines=text.split(/\r?\n/);while(lines.at(-1)==='')lines.pop();
  if(lines.length<2||lines.length-1>MAX_ROWS||lines.some(x=>Buffer.byteLength(x)>512))throw Error('text row budget');
  if(JSON.stringify(lines[0].split(m.delimiter))!==JSON.stringify(m.header))throw Error('schema mismatch');
  const development=[],seen=new Set();let missing=0,sealed=0,last=-1;
  const holdout=safeDate(m.holdoutStart),developmentEnd=safeDate(m.developmentEnd);
  for(let i=1;i<lines.length;i++){
    const cells=lines[i].split(m.delimiter);if(cells.length!==3)throw Error('column mismatch');
    const observationDate=cells[0],observed=safeDate(observationDate);
    if(observed<=last||seen.has(observationDate))throw Error('non-chronological or duplicate observation');
    seen.add(observationDate);last=observed;
    const vintageDate=cells[2],vintage=safeDate(vintageDate);if(vintage<observed)throw Error('vintage predates observation');
    if(observed>=holdout){sealed++;continue;} // held-out values are deliberately never parsed or returned
    if(observed>developmentEnd)throw Error('development boundary mismatch');
    const valueText=cells[1].trim(),earliestUsableAt=vintage+2*86_400_000;
    if(valueText===''||valueText==='.'||valueText==='ND'){
      missing++;development.push({observationDate,value:null,vintageDate,earliestUsableAt,status:'missing_no_forward_fill'});continue;
    }
    if(!/^(?:\d|[12]\d|30)(?:\.\d+)?$/.test(valueText))throw Error('invalid DGS10 value');
    development.push({observationDate,value:Number(valueText),vintageDate,earliestUsableAt,
      status:'dated_macro_context_only',availableAtKind:'conservative_date_bound_not_receipt_time'});
  }
  return {development,missing,sealed,total:lines.length-1};
}
function readAlfredDgs10InitialRelease(archive,manifest){
  try{
    acceptedManifest(manifest,archive);
    const rows=parseRows(archiveText(archive),manifest);
    return {version:VERSION,status:manifest.syntheticFixture?'accepted_synthetic_parser_fixture_only':'accepted_dated_macro_context_research_only',action:'WAIT',productionEligible:false,
      holdoutPermitted:false,sourceUrl:SOURCE_URL,archiveSha256:manifest.archiveSha256,
      rightsBasis:manifest.syntheticFixture?'SYNTHETIC_TEST_ONLY':'SPECIFIC_WRITTEN_ALFRED_PERMISSION_SHA_PINNED',
      availabilityMeaning:'realtime_start_date plus conservative two-UTC-day bound; never an observed receipt minute',...rows};
  }catch(e){return wait('alfred_dgs10_original_not_accepted');}
}

export {VERSION,SOURCE_URL,HELP_URL,RIGHTS_URL,FRED_TERMS_URL,RIGHTS_STATE,crc32,readAlfredDgs10InitialRelease};
