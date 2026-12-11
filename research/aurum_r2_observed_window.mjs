/* Read-only bridge to the existing native-candle R2 observation chain.
 * No network, D1 access, archive write, signer, forecast or order.
 * A stored first_seen clock proves when the collector stored a revision,
 * NOT the provider's publication time or an independently accepted Spot source.
 */
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import {MIN,validateSession} from './aurum_shadow.mjs';
const VERSION='aurum-r2-observed-window-v1';
const SOURCE='biquote · XAU/USD Broker/MT5';
const SHA=/^[a-f0-9]{64}$/;
const SERIES=/^(biquote|xaus)\/(1m|5m|15m|30m|1h|4h)$/;
const STEPS={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
const MAX_BYTES=524288,MAX_PAGES=12,ROWS=128;
const hash=bytes=>createHash('sha256').update(bytes).digest('hex');
const clock=v=>Number.isSafeInteger(v)&&v>0;
const record=o=>o&&typeof o==='object'&&!Array.isArray(o);
const exact=(o,keys)=>record(o)&&Object.keys(o).length===keys.length&&keys.every(k=>Object.hasOwn(o,k));
const eq=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const sameCursor=(a,b)=>Array.isArray(a)&&Array.isArray(b)&&eq(a,b);
function follows(a,b){
  for(let i=0;i<4;i++)if(a[i]!==b[i])return a[i]>b[i];
  return false;
}
const rowCursor=r=>[r.d1_first_seen_ms,r.source_key,r.open_time,r.digest];
function cursor(c,start){
  return Array.isArray(c)&&c.length===4&&clock(c[0])&&c[0]>=start&&(
    c[0]===start&&c[1]===''&&c[2]===0&&c[3]===''||
    SERIES.test(c[1])&&clock(c[2])&&SHA.test(c[3]));
}
function validateHead(head){
  if(!exact(head,['version','start','tip','after'])||head.version!==1||!clock(head.start)||
     !SHA.test(head.tip)||!cursor(head.after,head.start)||!head.after[1])
    throw Error('invalid_archive_head');
}
function validatePage(raw,id,expected,start){
  if(!(raw instanceof Uint8Array)||!raw.byteLength||raw.byteLength>MAX_BYTES||!SHA.test(id))
    throw Error('invalid_archive_bytes');
  const bytes=gunzipSync(raw,{maxOutputLength:MAX_BYTES});
  if(!bytes.byteLength||hash(bytes)!==id)throw Error('archive_page_digest_mismatch');
  const page=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
  if(!exact(page,['version','provenance','start','previous','after','rows'])||
     page.version!==1||page.provenance!=='d1-first-seen'||page.start!==start||
     !cursor(page.after,start)||(page.previous===null?page.after[1]!=='':
       !SHA.test(page.previous)||!page.after[1])||
     !Array.isArray(page.rows)||!page.rows.length||page.rows.length>ROWS)
    throw Error('invalid_archive_page');
  let prior=page.after;
  const picked=[];
  for(const r of page.rows){
    if(!exact(r,['source_key','open_time','digest','payload','d1_first_seen_ms'])||
       typeof r.payload!=='string'||!r.payload.length||!cursor(rowCursor(r),start)||
       !follows(rowCursor(r),prior)||hash(r.payload)!==r.digest)
      throw Error('archive_row_proof_invalid');
    const tf=r.source_key.split('/')[1],bar=JSON.parse(r.payload);
    if(r.open_time% (STEPS[tf]*MIN)||r.d1_first_seen_ms<r.open_time+STEPS[tf]*MIN||
       bar.openTime!==r.open_time)throw Error('archive_row_clock_invalid');
    if(r.source_key==='biquote/1m')picked.push({row:r,bar,page:id});
    prior=rowCursor(r);
  }
  if(!sameCursor(prior,expected))throw Error('archive_chain_cursor_mismatch');
  return {page,picked};
}
function usable(v){
  const {row:r,bar:b}=v;
  return b.instrument==='XAU/USD'&&b.source===SOURCE&&b.isOpen===false&&
    b.providerIsOpen===false&&b.estimated!==true&&
    [b.open,b.high,b.low,b.close].every(x=>typeof x==='number'&&Number.isFinite(x)&&x>0)&&
    b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close)&&
    r.d1_first_seen_ms<=r.open_time+2*MIN;
}
const blocked=(reason,details={})=>({version:VERSION,status:'blocked',reason,action:'WAIT',
  productionEligible:false,liveForecastVerified:false,sourceRightsVerified:false,
  spotSourceVerified:false,bars:null,...details});

/** Offline bounded reconstruction at a fixed historical decision cutoff.
 * loadPage is the caller's read-only adapter for a SHA-named gzip R2 object.
 * Caller must authenticate the external head and confirm source rights.
 * No derived row, forecast, or independent witness is invented.
 */
export async function inspectObservedWindow({head,loadPage,asOf,window=61,maxPages=MAX_PAGES}){
  if(!clock(asOf)||!Number.isSafeInteger(window)||window<61||window>120||
     !Number.isSafeInteger(maxPages)||maxPages<1||maxPages>MAX_PAGES||
     typeof loadPage!=='function')return blocked('invalid_window_budget');
  try{
    validateHead(head);
    const last=Math.floor(asOf/MIN)*MIN-2*MIN,first=last-(window-1)*MIN;
    if(first<0||first+MIN<head.start)return blocked('archive_starts_after_required_window');
    const firstByTime=new Map(),ambiguousFirst=new Set(),pageDigests=[],seenPages=new Set();
    let id=head.tip,expected=head.after,rows=0,beforeWindow=false;
    while(id&&pageDigests.length<maxPages){
      if(seenPages.has(id))throw Error('archive_cycle');
      const {page,picked}=validatePage(await loadPage(id),id,expected,head.start);
      pageDigests.push(id);seenPages.add(id);rows+=page.rows.length;
      for(const v of picked){
        const r=v.row,t=r.open_time;
        if(t<first||t>last||r.d1_first_seen_ms>asOf)continue;
        const prev=firstByTime.get(t);
        // Pages are traversed newest-first. A tie between later revisions is not a tie at the earliest clock.
        if(!prev||r.d1_first_seen_ms<prev.row.d1_first_seen_ms){firstByTime.set(t,v);ambiguousFirst.delete(t);}
        else if(r.d1_first_seen_ms===prev.row.d1_first_seen_ms&&r.digest!==prev.row.digest)
          ambiguousFirst.add(t);
      }
      expected=page.after;id=page.previous;
      // An earlier receipt cannot precede the opening bar's close. Include
      // every timestamp tie, rather than assuming a page boundary is complete.
      if(expected[0]<first+MIN||id===null){beforeWindow=true;break;}
    }
    if(!beforeWindow)return blocked('archive_window_budget_exhausted',{pages:pageDigests.length,rows});
    const bars=[],originalProofs=[];
    for(let t=first;t<=last;t+=MIN){
      if(ambiguousFirst.has(t))throw Error('ambiguous_first_observation');
      const v=firstByTime.get(t);
      if(!v||!usable(v))return blocked('missing_or_late_original_minute',{pages:pageDigests.length,rows,
        availableMinutes:bars.length});
      const {row:r,bar:b}=v;
      bars.push({instrument:b.instrument,source:b.source,openTime:t,availableAt:r.d1_first_seen_ms,
        open:b.open,high:b.high,low:b.low,close:b.close,isOpen:false});
      originalProofs.push({openTime:t,availableAt:r.d1_first_seen_ms,originalSha:r.digest,pageSha:v.page});
    }
    validateSession(bars,SOURCE);
    return {version:VERSION,status:'observed_window_candidate',action:'WAIT',productionEligible:false,
      liveForecastVerified:false,sourceRightsVerified:false,spotSourceVerified:false,readOnly:true,
      source:SOURCE,asOf,firstOpen:first,lastOpen:last,minutes:bars.length,
      pages:pageDigests.length,rows,archiveHeadSha:head.tip,archiveHeadSeenAt:head.after[0],
      pageDigests,proofDigest:hash(JSON.stringify(originalProofs)),bars,originalProofs};
  }catch(error){
    // No raw market data or access details in a failed source receipt.
    const allowed=['invalid_archive_head','invalid_archive_bytes','archive_page_digest_mismatch',
      'invalid_archive_page','archive_row_proof_invalid','archive_row_clock_invalid',
      'archive_chain_cursor_mismatch','archive_cycle','ambiguous_first_observation'];
    return blocked(allowed.includes(error?.message)?error.message:'archive_read_or_window_invalid');
  }
}
