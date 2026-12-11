// Existing research observer only. No Worker, cron or new bucket.
// Default mode compacts at most one finished UTC day (Swiss day for all session slots).
export default async (options = {}) => {
  const mode = options.mode ?? 'compact';
  const hot = 'research/aurum-observed-pilot-1/';
  const supplement = 'research/aurum-replay-recovery-1/';
  const cold = 'research/aurum-daily-v1/';
  const root = '/accounts/' + accountId + '/r2/buckets/bob-private-archive/objects';
  const dayMs = 86400000, hourMs = 3600000;
  const maxEntry = 524288, maxPlain = 20 * 1024 * 1024, maxPack = 3 * 1024 * 1024;
  const encoder = new TextEncoder(), decoder = new TextDecoder('utf-8', {fatal:true});
  const sha = async bytes => Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), n => n.toString(16).padStart(2,'0')).join('');
  function requireThat(ok, reason) { if (!ok) throw Error(reason); }
  const dayOf = ms => new Date(ms).toISOString().slice(0,10);
  const request = (method, path, extra = {}) => cloudflare.request({method, path, ...extra});
  let calls = 0;
  async function io(method, key, extra) {
    requireThat(++calls <= 260, 'operation_budget');
    return request(method, root + (key ? '/' + key : ''), extra);
  }
  async function list(prefix, limit, complete=true) {
    const r = await io('GET', '', {query:{prefix, per_page:limit}});
    requireThat(r.success && Array.isArray(r.result) && (!complete || !r.result_info?.is_truncated), 'inventory_incomplete');
    return {items:r.result, more:!!r.result_info?.is_truncated};
  }
  function identity(key) {
    const m = key.startsWith(hot) && /^(\d{9})-([0-9a-f]{64})\.json\.gz$/.exec(key.slice(hot.length));
    if (m) return {kind:'hour', hash:m[2], slot:(999999999-Number(m[1]))*hourMs};
    const s = key.startsWith(supplement) && /^([0-9a-f]{64})\/([0-9a-f]{64})\.json\.gz$/.exec(key.slice(supplement.length));
    requireThat(s, 'unexpected_source_key');
    return {kind:'supplement', parent:s[1], hash:s[2]};
  }
  function meta(o) {
    requireThat(o.storage_class==='Standard' && typeof o.etag==='string' && o.etag.length>0 &&
      Number.isSafeInteger(o.size) && o.size>0 && o.size<=maxEntry && Number.isFinite(Date.parse(o.last_modified)), 'source_metadata');
    return {key:o.key, size:o.size, etag:o.etag, last_modified:o.last_modified, storage_class:o.storage_class,
      http_metadata:o.http_metadata??{}, custom_metadata:o.custom_metadata??{}};
  }
  async function gzip(bytes, decompress, limit) {
    const transform=decompress ? new DecompressionStream('gzip') : new CompressionStream('gzip');
    const reader=new Blob([bytes]).stream().pipeThrough(transform).getReader();
    let size=0; const chunks=[];
    for (;;) {
      const {value,done}=await reader.read();
      if(done) break;
      size+=value.length;
      if(size>limit){await reader.cancel();throw Error('size_budget')}
      chunks.push(value);
    }
    return new Uint8Array(await new Blob(chunks).arrayBuffer());
  }
  async function reserve() {
    const today=dayOf(Date.now()), from=today.slice(0,7)+'-01';
    const q=await request('POST','/graphql',{body:{query:'query($id:String!, $from:Date!, $to:Date!){viewer{accounts(filter:{accountTag:$id}){ops:r2OperationsAdaptiveGroups(limit:100,filter:{date_geq:$from,date_leq:$to}){dimensions{actionType} sum{requests}} storage:r2StorageAdaptiveGroups(limit:10,filter:{date:$to}){dimensions{bucketName} max{payloadSize metadataSize}}}}}',variables:{id:accountId,from,to:today}}});
    const a=q.data?.viewer?.accounts;
    requireThat(!q.errors && a?.length===1 && a[0].ops.length>0 && a[0].ops.length<100 &&
      a[0].storage.length===1 && a[0].storage[0].dimensions.bucketName==='bob-private-archive','quota_unknown');
    const ops=a[0].ops.reduce((n,x)=>n+x.sum.requests,0), b=a[0].storage[0].max;
    requireThat(Number.isSafeInteger(ops) && ops>0 && ops+260<700000 && Number.isSafeInteger(b.payloadSize+b.metadataSize) &&
      b.payloadSize>0 && b.payloadSize+b.metadataSize+maxPack<7000000000,'quota');
  }
  function validateDay(day) {
    requireThat(typeof day==='string' && /^\d{4}-\d{2}-\d{2}$/.test(day) && dayOf(Date.parse(day+'T00:00:00Z'))===day,'invalid_day');
  }
  async function inventory() {
    const {items,more}=await list(hot,128,false);
    const seen=new Set();
    for(const o of items) {
      const {slot}=identity(o.key);
      requireThat(!seen.has(slot),'ambiguous_hour');
      seen.add(slot);
    }
    const days=items.map(o=>dayOf(identity(o.key).slot));
    // First three objects are part of the normal restore path.
    const boundary=days[2], today=dayOf(Date.now());
    const eligible=[...new Set(days)].filter(d=>boundary && d<boundary && d<today &&
      !(more && d===days.at(-1))).sort();
    return {items,eligible,today};
  }
  async function sources(inv,day) {
    const originals=inv.items.filter(o=>dayOf(identity(o.key).slot)===day);
    requireThat(originals.length>0 && originals.length<=24,'no_complete_day');
    const members=[];
    for(const o of originals) {
      members.push(meta(o));
      const {items}=await list(supplement+identity(o.key).hash+'/',2);
      requireThat(items.length<=1,'ambiguous_supplement');
      for(const s of items) members.push(meta(s));
    }
    return members.sort((a,b)=>a.key<b.key?-1:1);
  }
  function validateMember(entry,plain,day) {
    const id=identity(entry.key), r=JSON.parse(plain);
    requireThat(r.model==='aurum-observed-pilot-1' && r.realOrders===false && r.productionEligible===false &&
      r.action==='WAIT' && Number.isSafeInteger(r.slot) && dayOf(r.slot)===day,'wrong_member');
    if(id.kind==='hour') requireThat(r.slot===id.slot && Number.isSafeInteger(r.issuedAt) && r.issuedAt>=r.slot &&
      r.issuedAt<r.slot+hourMs && Date.parse(entry.last_modified)>=r.issuedAt-2000,'invalid_hour');
    else requireThat(r.kind==='late_replay_1' && r.parent===id.parent,'invalid_parent');
    return r;
  }
  async function makePack(day,members) {
    const lines=[],entries=[];let expanded=0;
    for(const m of members) {
      const raw=await io('GET',m.key);
      requireThat(raw instanceof Uint8Array && raw.length===m.size && await sha(raw)===identity(m.key).hash,'source_digest');
      const unzipped=await gzip(raw,true,maxEntry),line=decoder.decode(unzipped);
      requireThat(!line.includes('\n'),'source_line_format');
      validateMember(m,line,day);
      expanded+=unzipped.length+1;
      requireThat(expanded<maxPlain,'day_size_budget');
      lines.push(line);entries.push({...m,plainSha:await sha(unzipped)});
    }
    const header={format:'aurum-day-1',day,entries};
    const raw=encoder.encode([JSON.stringify(header),...lines].join('\n'));
    requireThat(raw.length<=maxPlain,'day_size_budget');
    return gzip(raw,false,maxPack);
  }
  async function unpack(bytes,day,key,exactGzip=true) {
    requireThat(bytes instanceof Uint8Array && bytes.length>0 && bytes.length<=maxPack &&
      key===cold+day+'/'+await sha(bytes)+'.jsonl.gz','archive_digest');
    const [line,...lines]=decoder.decode(await gzip(bytes,true,maxPlain)).split('\n');
    const header=JSON.parse(line);
    requireThat(header.format==='aurum-day-1' && header.day===day && Array.isArray(header.entries) &&
      header.entries.length===lines.length && lines.length>0 && lines.length<=48,'archive_manifest');
    const members=new Map(),hours=[],parents=[];
    for(const [i,m] of header.entries.entries()) {
      meta(m);
      requireThat(!members.has(m.key),'duplicate_member');
      const id=identity(m.key), plain=encoder.encode(lines[i]);
      requireThat(plain.length<=maxEntry && await sha(plain)===m.plainSha,'plain_digest');
      const r=validateMember(m,lines[i],day);
      const original=exactGzip?await gzip(plain,false,maxEntry):null;
      if(exactGzip)requireThat(original.length===m.size && await sha(original)===id.hash,'original_gzip_restore');
      members.set(m.key,{m,original,payload:exactGzip?undefined:plain});
      if(id.kind==='hour')hours.push({slot:r.slot,hash:id.hash,prior:r.prior});
      else parents.push([r.slot,id.parent]);
    }
    hours.sort((a,b)=>a.slot-b.slot);
    requireThat(hours.length && hours.every((x,i)=>!i || (x.slot>hours[i-1].slot && x.prior===hours[i-1].hash)) &&
      parents.every(([slot,hash])=>hours.some(h=>h.slot===slot && h.hash===hash)) &&
      new Set(parents.map(p=>p[1])).size===parents.length,'archive_chain');
    return members;
  }
  async function findPack(day,exactGzip=true) {
    const {items}=await list(cold+day+'/',2);
    requireThat(items.length<=1,'ambiguous_archive');
    if(!items.length)return null;
    const o=items[0];
    requireThat(o.storage_class==='Standard'&&o.size>0&&o.size<=maxPack,'archive_size');
    const bytes=await io('GET',o.key);
    requireThat(bytes.length===o.size,'archive_size_mismatch');
    return {key:o.key,bytes,members:await unpack(bytes,day,o.key,exactGzip)};
  }
  function matches(live,members) {
    const canonical=x=>x&&typeof x==='object'&&!Array.isArray(x)?
      Object.fromEntries(Object.keys(x).sort().map(k=>[k,canonical(x[k])])):x;
    return live.every(item=>{
      const saved=members.get(item.key);
      return saved && JSON.stringify(canonical(item))===JSON.stringify(canonical(meta(saved.m)));
    });
  }
  async function checkSourceBytes(items,members) {
    for(const item of items) {
      const raw=await io('GET',item.key),copy=members.get(item.key).original;
      requireThat(raw instanceof Uint8Array && raw.length===copy.length && raw.every((v,i)=>v===copy[i]),'readback_differs_from_original');
    }
  }
  async function compact(day,inv,preview) {
    let live=await sources(inv,day);
    let pack=await findPack(day);
    if(!pack){
      const bytes=await makePack(day,live),key=cold+day+'/'+await sha(bytes)+'.jsonl.gz';
      const members=await unpack(bytes,day,key);
      const old=live.reduce((s,o)=>s+o.size,0);
      const info={day,objects:members.size,originalBytes:old,packBytes:bytes.length,savingBytes:old-bytes.length};
      if(preview || old<=bytes.length)return {...info,status:preview?'preview_verified':'keep_individual'};
      requireThat(day<inv.today && inv.eligible.includes(day),'protected_day');
      await io('PUT',key,{body:bytes,contentType:'application/octet-stream'});
      pack=await findPack(day);
      requireThat(pack?.key===key,'archive_readback');
    }
    const originalBytes=[...pack.members.values()].reduce((n,e)=>n+e.m.size,0);
    const info={day,objects:pack.members.size,originalBytes,packBytes:pack.bytes.length,savingBytes:originalBytes-pack.bytes.length,archive:pack.key};
    if(preview)return {...info,status:'archive_verified'};
    // A resumed run accepts only surviving originals whose exact metadata and
    // bytes match the fully restored durable archive.
    inv=await inventory();
    requireThat(inv.eligible.includes(day),'protected_day');
    live=await sources(inv,day);
    requireThat(matches(live,pack.members),'inventory_changed');
    await checkSourceBytes(live,pack.members);
    // Keep parents until all supplements are gone. A partial run stays discoverable.
    const supplements=live.filter(o=>o.key.startsWith(supplement));
    for(const o of supplements)await io('DELETE',o.key);
    for(const o of supplements){
      const {items}=await list(supplement+identity(o.key).parent+'/',2);
      requireThat(!items.length,'supplement_cleanup_incomplete');
    }
    for(const o of live.filter(o=>o.key.startsWith(hot)))await io('DELETE',o.key);
    const remaining=await inventory();
    requireThat(!remaining.items.some(o=>dayOf(identity(o.key).slot)===day),'cleanup_incomplete');
    return {...info,status:'archived',removed:live.length};
  }
  requireThat(['compact','preview','read','read_payload','verify'].includes(mode),'unknown_mode');
  if(options.day!==undefined)validateDay(options.day);
  if(mode==='read'||mode==='verify'||mode==='read_payload'){
    validateDay(options.day);
    const pack=await findPack(options.day,mode!=='read_payload');
    requireThat(pack,'archive_absent');
    if(mode==='verify')return {status:'verified',day:options.day,objects:pack.members.size,bytes:pack.bytes.length};
    const member=pack.members.get(options.key);
    requireThat(member,'member_absent');
    return {metadata:member.m,representation:mode==='read_payload'?'original_json_utf8':'original_gzip',bytes:mode==='read_payload'?member.payload:member.original};
  }
  await reserve();
  const inv=await inventory();
  if(mode==='preview')return compact(options.day??inv.today,inv,true);
  const days=options.day?[options.day]:inv.eligible;
  let lastResult;
  for(const day of days.slice(0,2)){
    if(!inv.eligible.includes(day))return {status:'no_eligible_day',day,hotCount:inv.items.length};
    const result=await compact(day,inv,false);
    if(result.status!=='keep_individual')return result;
    lastResult=result;
  }
  return lastResult??{status:'no_eligible_day',hotCount:inv.items.length};
};
