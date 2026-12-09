// Bounded original CSV reader for the existing, separately witnessed
// Treasury source contract. The output is deliberately unsigned and cannot
// grant historical vintage, holdout, calibration or production eligibility.
import {createHash} from 'node:crypto';
import {canonical,ARCHIVE_URL,LANDING_URL,LICENSE_METADATA_URL,LICENSE_ID,HOLDOUT_CUTOFF}
  from './aurum_treasury_yield_source_contract.mjs';

const HEADER='Date,1 Mo,2 Mo,3 Mo,4 Mo,6 Mo,1 Yr,2 Yr,3 Yr,5 Yr,7 Yr,10 Yr,20 Yr,30 Yr';
const HEX=/^[0-9a-f]{64}$/;
const MAX_BYTES=1024*1024, MAX_ROWS=10000;
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');

function dayOf(text){
  const m=/^(\d{1,2})\/(\d{1,2})\/(\d{2})$/.exec(text);
  if(!m)throw Error('unexpected original CSV date');
  const yy=Number(m[3]);
  // No ambiguous century and no inspection of any reserved 2025+ rows.
  if(yy>24&&yy<90)throw Error('outside development archive');
  const day=(yy>=90?1900+yy:2000+yy)+'-'+m[1].padStart(2,'0')+'-'+m[2].padStart(2,'0');
  const ms=Date.parse(day+'T00:00:00.000Z');
  if(!Number.isSafeInteger(ms)||new Date(ms).toISOString().slice(0,10)!==day||
     day<'1990-01-01'||day>=HOLDOUT_CUTOFF||
     [0,6].includes(new Date(ms).getUTCDay()))throw Error('invalid original archive day');
  return day;
}
function basisPoints(s){
  if(!/^\d+(?:\.\d{1,2})?$/.test(s))throw Error('missing or malformed 10Y development value');
  const [whole,fraction='']=s.split('.');
  const bp=Number(whole)*100+Number(fraction.padEnd(2,'0'));
  if(!Number.isSafeInteger(bp)||bp<1||bp>2000)throw Error('invalid 10Y development value');
  return bp;
}

/** A receipt fragment only, for independent verification/signature by the
 * existing source owner. The receipt clock is local download observation,
 * explicitly not the historical release or first-seen clock.
 */
export function projectTreasuryArchive({bytes,sourceUrl,expectedSha256,retrievedLocalAt}, now=Date.now()){
  if(process.env.RENDER||process.env.RENDER_SERVICE_ID)throw Error('external-only research');
  if(!(bytes instanceof Uint8Array)||bytes.byteLength<1||bytes.byteLength>MAX_BYTES||
     sourceUrl!==ARCHIVE_URL||!HEX.test(expectedSha256)||hash(bytes)!==expectedSha256||
     !Number.isSafeInteger(now)||!Number.isSafeInteger(retrievedLocalAt)||
     retrievedLocalAt<=0||retrievedLocalAt>now)throw Error('unverified treasury archive');
  const lines=new TextDecoder('utf-8',{fatal:true}).decode(bytes).split(/\r?\n/);
  if(lines.at(-1)==='')lines.pop();
  if(lines.shift()!==HEADER||lines.length<1||lines.length>MAX_ROWS)throw Error('archive CSV schema/size');
  let prior='9999-99-99', first, last, missing10Y=0;
  const rows=[];
  for(const line of lines){
    const cells=line.split(',');
    if(cells.length!==14)throw Error('archive row columns');
    const day=dayOf(cells[0]);
    if(day>=prior)throw Error('duplicate or unsorted original archive day');
    if(!last)last=day;first=day;prior=day;
    if(cells.slice(1).some(v=>v!==''&&!/^-?\d+(?:\.\d{1,2})?$/.test(v)))
      throw Error('invalid original CSV number');
    if(cells[11]==='')missing10Y++;
    if(day.startsWith('2024-'))rows.push({day,tenYearBasisPoints:basisPoints(cells[11])});
  }
  rows.reverse();
  if(first!=='1990-01-02'||last!=='2024-12-31'||rows.length<2||rows.length>366||
     rows[0].day!=='2024-01-02'||rows.at(-1).day!=='2024-12-31')
    throw Error('incomplete expected archive boundaries');
  return {
    status:'UNSIGNED_CURRENT_ARCHIVE_CANDIDATE',action:'WAIT',realOrders:false,
    sourceUrl:ARCHIVE_URL,landingUrl:LANDING_URL,licenseMetadataUrl:LICENSE_METADATA_URL,licenseId:LICENSE_ID,
    contentSha:expectedSha256,contentBytes:bytes.byteLength,retrievedLocalAt,
    archiveRows:lines.length,firstArchiveDay:first,lastArchiveDay:last,missing10Y,
    developmentRows:rows.length,firstDevelopmentDay:rows[0].day,lastDevelopmentDay:rows.at(-1).day,
    rowProjectionSha:hash(Buffer.from(canonical(rows),'utf8')),rows,
    independentWitnessAccepted:false,sourceRightsAccepted:false,independentCalendarVerified:false,
    historicalVintageVerified:false,availability:'receipt_time_only_no_retroactive_as_of_claim',
    intradayFactor:false,holdoutOpened:false,calibrationEligible:false,productionEligible:false
  };
}
