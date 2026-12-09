// External-only, private research source contract for the official public
// XSTU MiFIR delayed pre-trade files. This never supplies Classic live input,
// actual broker fills, a calibrated AURUM action, or a holdout sample.
import {createHash} from 'node:crypto';
import {createGunzip} from 'node:zlib';
import {Readable} from 'node:stream';

const MAX_COMPRESSED=4*1024*1024, MAX_UNCOMPRESSED=32*1024*1024, MAX_ROWS=200000;
const INDEX='https://www.boerse-stuttgart.de/de-de/fuer-geschaeftspartner/reports/mifir-ii-delayed-data/xstu-pre-trade/';
const HEX=/^[a-f0-9]{64}$/;
const clock=/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z$/;
const isinPattern=/^[A-Z]{2}[A-Z0-9]{9}[0-9]$/;
const common=['Type','VenueOfPublication','Isin','Bid','BidSize','Ask','AskSize','PriceCurrency','InstrumentStatus'];
const keys=(row,expected)=>row && typeof row==='object' && !Array.isArray(row) &&
  Object.keys(row).length===expected.length && expected.every(k=>Object.hasOwn(row,k));
const positive=n=>typeof n==='number'&&Number.isFinite(n)&&n>0;
const sha=b=>createHash('sha256').update(b).digest('hex');
const millis=s=>typeof s==='string'&&clock.test(s)?Date.parse(s):NaN;

function validIsin(value) {
  if(typeof value!=='string'||!isinPattern.test(value))return false;
  const digits=Array.from(value,c=>/[A-Z]/.test(c)?String(c.charCodeAt(0)-55):c).join('');
  let sum=0,twice=false;
  for(let i=digits.length-1;i>=0;i--,twice=!twice){
    const n=Number(digits[i])*(twice?2:1);sum+=n>9?n-9:n;
  }
  return sum%10===0;
}

function sourceMinute(filename) {
  const m=/^XSTU-pretrade-(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)\.json\.gz$/.exec(filename);
  if(!m)throw Error('unexpected delayed file identity');
  const iso=m[1]+'-'+m[2]+'-'+m[3]+'T'+m[4]+':'+m[5]+':00.000Z';
  const at=Date.parse(iso);
  if(!Number.isSafeInteger(at)||new Date(at).toISOString()!==iso)throw Error('invalid file minute');
  return at;
}

// Stream bounded rows from a JSON array. Row delimiters are parsed rather
// than assumed to be line breaks. No second inflated archive is stored.
async function scanRows(bytes,consume) {
  let state='start',row='',depth=0,inString=false,escaped=false,total=0,count=0;
  const decoder=new TextDecoder('utf-8',{fatal:true});
  const consumeText=text=>{
    for(const c of text) {
      if(depth) {
        row+=c;
        if(row.length>4096)throw Error('delayed row size');
        if(inString) {
          if(escaped)escaped=false;
          else if(c==='\\')escaped=true;
          else if(c==='"')inString=false;
        } else if(c==='"')inString=true;
        else if(c==='{'||c==='[')depth++;
        else if(c==='}'||c===']') {
          depth--;
          if(depth===0) {
            if(++count>MAX_ROWS)throw Error('delayed row count');
            consume(JSON.parse(row),row);
            row=''; state='after';
          }
        }
        continue;
      }
      if(/\s/.test(c))continue;
      if(state==='start'&&c==='['){state='first';continue;}
      if((state==='first'||state==='value')&&c==='{'){row='{';depth=1;continue;}
      if((state==='first'||state==='after')&&c===']'){state='end';continue;}
      if(state==='after'&&c===','){state='value';continue;}
      throw Error('malformed delayed array');
    }
  };
  for await(const chunk of Readable.from([bytes]).pipe(createGunzip())) {
    total+=chunk.length;
    if(total>MAX_UNCOMPRESSED)throw Error('delayed uncompressed size');
    consumeText(decoder.decode(chunk,{stream:true}));
  }
  consumeText(decoder.decode());
  if(state!=='end'||depth)throw Error('incomplete delayed array');
  return {count,uncompressedBytes:total};
}

/** A schema/gap and observed-spread receipt only. Download time is separate
 * from the exchange transaction time; the original delayed price is never
 * interpreted as available at the earlier decision. Raw data stays private.
 */
export async function analyzeMifirDelayedFile({compressed,filename,compressedSha256,
  retrievedAt,sourceIndex,listedIsins}) {
  if(process.env.RENDER||process.env.RENDER_SERVICE_ID)throw Error('external-only research');
  if(!(compressed instanceof Uint8Array)||compressed.byteLength<2||compressed.byteLength>MAX_COMPRESSED||
     typeof compressedSha256!=='string'||!HEX.test(compressedSha256)||sha(compressed)!==compressedSha256||
     sourceIndex!==INDEX||!Number.isSafeInteger(retrievedAt)||
     !Array.isArray(listedIsins)||listedIsins.length<1||listedIsins.length>12||
     listedIsins.some(i=>!validIsin(i))||new Set(listedIsins).size!==listedIsins.length)
    throw Error('unverified delayed source');
  const minute=sourceMinute(filename);
  if(retrievedAt<minute+900000)throw Error('delayed source observed too early');
  const wanted=new Set(listedIsins),matched=new Set(),latest=new Map(),conflicts=new Set();
  let matches=0,positivePairs=0,matchedPairs=0,originalTimestampRows=0,alternateTimestampRows=0;
  const {count,uncompressedBytes}=await scanRows(compressed,(row,raw)=>{
    const a=keys(row,[...common,'FirmAttrib','TransactionTime']);
    const b=keys(row,[...common,'TransactionTimestamp']);
    const stamp=a?row.TransactionTime:b?row.TransactionTimestamp:null;
    const at=millis(stamp);
    if(!(a||b)||row.Type!=='pre-trade'||row.VenueOfPublication!=='XSTU'||
      typeof row.Isin!=='string'||!isinPattern.test(row.Isin)||
      !(at>=minute&&at<minute+60000)||retrievedAt-at<900000||
      typeof row.PriceCurrency!=='string'||typeof row.InstrumentStatus!=='string'||
      !['Bid','Ask','BidSize','AskSize'].every(k=>typeof row[k]==='number'&&Number.isFinite(row[k])))
      throw Error('unverified original delayed row');
    if(a)originalTimestampRows++;else alternateTimestampRows++;
    const pair=positive(row.Bid)&&positive(row.Ask)&&row.Ask>=row.Bid&&positive(row.BidSize)&&positive(row.AskSize);
    if(pair)positivePairs++;
    if(!wanted.has(row.Isin))return;
    matches++;matched.add(row.Isin);
    if(!pair||row.PriceCurrency!=='EUR')return;
    matchedPairs++;
    // Keep the last original microsecond pair, never combine different rows.
    // ISO UTC strings have consistent actual times; compare fractional part
    // after padding to nanoseconds (millisecond Date.parse would lose order).
    const order=stamp.replace(/(?:\.(\d+))?Z$/,(_,f='')=>'.'+f.padEnd(9,'0')+'Z');
    const receipt={isin:row.Isin,bid:row.Bid,ask:row.Ask,
      observedSpreadBps:10000*(row.Ask-row.Bid)/((row.Ask+row.Bid)/2),
      originalAt:stamp,receivedAt:retrievedAt,originalRowSha256:sha(raw),
      currency:'EUR',mic:'XSTU',source:'XSTU MiFIR delayed pre-trade',
      marketStatusVerified:false,executableQuoteVerified:false,privateResearchOnly:true};
    const previous=latest.get(row.Isin);
    if(previous&&previous.order===order&&previous.receipt.originalRowSha256!==receipt.originalRowSha256) {
      conflicts.add(row.Isin);latest.delete(row.Isin);return;
    }
    if(!conflicts.has(row.Isin)&&(!previous||order>previous.order))latest.set(row.Isin,{order,receipt});
  });
  return {status:latest.size?'delayed_spread_candidates':matches?'no_qualified_eur_pair':'no_matching_product_observations',
    action:'WAIT',sourceIndex:INDEX,filename,compressedSha256,retrievedAt,originalMinute:minute,
    archiveRows:count,uncompressedBytes,originalTimestampRows,alternateTimestampRows,
    positivePairs,listedCount:listedIsins.length,matchedListedCount:matched.size,matchedRows:matches,
    matchedPositiveEurRows:matchedPairs,ambiguousListedCount:conflicts.size,
    spreadCandidates:[...latest.values()].map(x=>x.receipt),
    privateResearchOnly:true,sourceRightsVerified:false,fullProductCostsVerified:false,
    liveQuoteVerified:false,holdoutEligible:false,productionEligible:false,realOrders:false};
}
