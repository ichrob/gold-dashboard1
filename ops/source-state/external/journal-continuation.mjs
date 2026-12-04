// Immutable independent operations, repair and status receipt chains in staging.
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {importSlice,validateTables} from './native-import.mjs';
import {ensureProjection,historyPacket,dictionaryPacket,repairMembers} from './journal-source-projection.mjs';
import {prepare} from './journal-delta.mjs';

const root='c7df9479d74515ece22627afff50414238fde88d15922002fd475ba763e0bf25';
const initial={operations:7152,repairs:1,status:1,history:1,dictionary:1};
const digest=value=>createHash('sha256').update(value).digest('hex');
const hex=value=>typeof value==='string' && /^[a-f0-9]{64}$/.test(value);
const check=(value,msg)=>{if(!value) throw new Error(msg);};
const templates={operations:'journal-operations-window.sql',history:'journal-operations-window.sql',dictionary:'journal-dictionary-snapshot.sql',repairs:'journal-repairs-window.sql',status:'journal-status-snapshot.sql'};
const receipts='bob_next_journal_slices_v1';
const revisions='bob_next_journal_status_snapshots_v1';

export async function sourceQuery(stream,first,last) {
  check(Object.hasOwn(initial,stream) && Number.isSafeInteger(first) && Number.isSafeInteger(last) &&
    first>=initial[stream] && last>=first && last-first<452 && (!['status','dictionary'].includes(stream)||first===last) && (stream!=='history'||last<=7151) &&
    (stream!=='repairs'||last-first<256),'Invalid stream interval');
  const sql=await readFile(new URL('./'+templates[stream],import.meta.url),'utf8');
  return sql.replaceAll('{first}',String(first)).replaceAll('{last}',String(last));
}

export async function prepareWindow(desc,raw) {
  const {stream,first,last,previous,sqlSha256,sourceSha256,sourceBytes,sourceVersion}=desc;
  const sql=await sourceQuery(stream,first,last);
  check(hex(previous) && digest(sql)===sqlSha256 && hex(sourceSha256) &&
    Number.isSafeInteger(sourceBytes) && sourceBytes>0 && sourceBytes<=8*1024*1024 &&
    sourceBytes===raw.length && digest(raw)===sourceSha256 &&
    typeof sourceVersion==='string' && /^[A-Za-z0-9_-]{1,256}$/.test(sourceVersion) && sourceVersion!=='null',
    'Independent source or version receipt mismatch');
  const rows=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(raw));
  check(Array.isArray(rows),'Source shape mismatch');
  const allowed={operations:[0,1,2,3],history:[0,1,2,3],repairs:[4],status:[5],dictionary:[2]}[stream];
  check(rows.every(r=>r && allowed.includes(r.t)),'Mixed journal streams');
  const eventStream=stream==='operations'||stream==='history';
  const primary=eventStream?rows.filter(r=>r.t===0):rows;
  if (stream==='status'||stream==='dictionary') {
    check(rows.length<=256 && rows.every(r=>r.n===null),'Incomplete status snapshot');
  } else if(stream==='history') {
    check(primary.every((r,i)=>Number.isSafeInteger(r.n) && r.n>=first && r.n<=last && (!i||r.n>primary[i-1].n)),'Invalid source ordinals');
  } else {
    check(primary.length===last-first+1 && primary.every((r,i)=>r.n===first+i),'Missing source ordinals');
  }
  let result;
  if(stream==='dictionary') {
    result=prepare([],1,0);
    const tables=Object.fromEntries(Object.keys(result.receipt.counts).map(k=>[k,[]]));
    tables.bob_health_flags_v2=rows.map(r=>[r.a,r.b,r.c,r.d]);
    validateTables(tables);
    const bytes=Buffer.from(JSON.stringify(tables));
    result.packages=[{bytes,sha256:digest(bytes)}];
    result.receipt.counts.bob_health_flags_v2=rows.length;
  } else result=eventStream?prepare(rows,first,last,stream==='history'):prepare(rows,1,0);
  const ordinals=new Map(primary.map(r=>[r.a,r.n]));
  const packets=result.packages.map(({bytes,sha256})=>{
    const tables=JSON.parse(bytes);
    const targetRows=eventStream?tables.bob_operations_v1:tables.bob_repairs_v1;
    const ordinalIds=targetRows.map(row=>[ordinals.get(row[0]),row[0]]);
    return {sha256,ordinalCount:ordinalIds.length,ordinalIdSha256:digest(JSON.stringify(ordinalIds))};
  });
  const manifest={version:2,account:result.receipt.account,database:result.receipt.database,
    stream,first,last,previous,sqlSha256,sourceSha256,sourceBytes,sourceVersion,
    counts:result.receipt.counts,packets};
  return {manifest,sha256:digest(JSON.stringify(manifest)),packages:result.packages,ordinals};
}

async function claim(client,window) {
  const {manifest:m,sha256}=window;
  const tx=await client.transaction('write');
  try {
    await tx.execute('CREATE TABLE IF NOT EXISTS '+receipts+' (digest TEXT PRIMARY KEY,stream TEXT NOT NULL,first_ord INTEGER NOT NULL,last_ord INTEGER NOT NULL,previous TEXT NOT NULL,manifest TEXT NOT NULL,verification TEXT,complete INTEGER NOT NULL CHECK(complete IN (0,1)),UNIQUE(stream,first_ord),UNIQUE(stream,previous))');
    const found=(await tx.execute({sql:'SELECT manifest FROM '+receipts+' WHERE digest=?',args:[sha256]})).rows;
    if (found.length) {
      check(found[0].manifest===JSON.stringify(m),'Existing target receipt conflict');
    } else {
      const head=(await tx.execute({sql:'SELECT digest,last_ord,complete FROM '+receipts+' WHERE stream=? ORDER BY first_ord DESC LIMIT 1',args:[m.stream]})).rows[0];
      check(head ? head.complete===1 && m.previous===head.digest && m.first===head.last_ord+1 :
        m.first===initial[m.stream] && m.previous===root,'Unverified predecessor or noncontiguous interval');
      await tx.execute({sql:'INSERT INTO '+receipts+' VALUES(?,?,?,?,?,?,NULL,0)',
        args:[sha256,m.stream,m.first,m.last,m.previous,JSON.stringify(m)]});
    }
    await tx.commit();
  } catch (error) {
    if (!tx.closed) await tx.rollback();
    throw error;
  } finally {tx.close();}
}

async function archiveStatus(client,sha,rows) {
  const tx=await client.transaction('write');
  try {
    await tx.execute('CREATE TABLE IF NOT EXISTS '+revisions+' (snapshot TEXT NOT NULL REFERENCES '+receipts+'(digest),name TEXT NOT NULL,key TEXT NOT NULL,at REAL NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(snapshot,name,key))');
    const args=rows.map(([name,key,at,payload])=>[sha,name,key,at.toPrecision(17),payload]);
    const inserts=args.map(a=>({sql:'INSERT INTO '+revisions+' VALUES(?,?,?,CAST(? AS REAL),?) ON CONFLICT(snapshot,name,key) DO NOTHING',args:a}));
    const changed=inserts.length?(await tx.batch(inserts)).reduce((n,r)=>n+r.rowsAffected,0):0;
    const stored=(await tx.execute({sql:"SELECT name,key,printf('%!.26g',at) clock,payload FROM "+revisions+' WHERE snapshot=? ORDER BY name,key',args:[sha]})).rows;
    check(stored.length===rows.length && stored.every((r,i)=>r.name===rows[i][0]&&r.key===rows[i][1]&&
      Object.is(Number(r.clock),rows[i][2])&&r.payload===rows[i][3]),'Status version readback conflict');
    await tx.commit();
    return changed;
  } catch (error) {
    if (!tx.closed) await tx.rollback();
    throw error;
  } finally {tx.close();}
}

export async function applyWindow(client,window) {
  await claim(client,window);
  if (['history','dictionary','repairs'].includes(window.manifest.stream)) await ensureProjection(client);
  const results=[];
  for (const [i,p] of window.packages.entries()) {
    const stream=window.manifest.stream;
    async function write() {
      if(stream==='status')return archiveStatus(client,window.sha256,JSON.parse(p.bytes).bob_status_views_v1);
      if(stream==='history')return historyPacket(client,window,p);
      if(stream==='dictionary')return dictionaryPacket(client,window.sha256,JSON.parse(p.bytes).bob_health_flags_v2);
      const {inserted}=await importSlice(client,p.bytes,p.sha256);
      if(stream==='repairs')await repairMembers(client,window,JSON.parse(p.bytes).bob_repairs_v1);
      return inserted;
    }
    const inserted=await write();
    check(await write()===0,'Nonidentical target retry');
    results.push({package:i+1,sha256:p.sha256,inserted,retryInserted:0});
  }
  if (window.manifest.stream==='status' && !window.packages.length) {
    check(await archiveStatus(client,window.sha256,[])===0,'Nonempty target snapshot');
  }
  const done=await client.execute({sql:'UPDATE '+receipts+' SET complete=1,verification=? WHERE digest=? AND complete=0',args:[JSON.stringify(results),window.sha256]});
  if (!done.rowsAffected) {
    const row=(await client.execute({sql:'SELECT complete,verification FROM '+receipts+' WHERE digest=?',args:[window.sha256]})).rows[0];
    check(row?.complete===1 && Array.isArray(JSON.parse(row.verification)),'Target receipt not confirmed');
  }
  return results;
}
