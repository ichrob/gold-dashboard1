// Private ledger for the eight new paper accounts in one SQLite Durable Object.
import {initializeClassicWarning,captureClassicWarning,commitClassicWarning} from './cloudflare-warning-review.mjs';
const classicCampaign = 'classic-cloudflare-20261209';
const openingCapital = Object.freeze({
  trend800nov: 800, normal1000nov: 1000, ema3000nov: 3000, noema5000nov: 5000,
  trend1000dec: 1000, normal1000dec: 1000, early1000dec: 1000, early5m1000nov: 1000,
});
export const classicProfiles = Object.freeze(Object.keys(openingCapital));

// Use a dedicated object named for classicCampaign. Call on the first admitted
// market slot, with the study deadlines supplied by the original profile policies.
export function openClassicCampaign(storage, campaign, startAt, endsAt) {
  if (campaign !== classicCampaign || !Number.isSafeInteger(startAt) || startAt <= 0) {
    throw Error('invalid new campaign');
  }
  return storage.transactionSync(() => {
    const sql = storage.sql;
    const tables = sql.exec("SELECT name FROM sqlite_schema WHERE type='table'").toArray();
    if (tables.some(t => t.name === 'classic_campaign')) {
      const opened = sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
      if (opened.campaign !== campaign) throw Error('different campaign');
      return {status: 'already-open', startAt: opened.start_at};
    }
    if (tables.some(t => !t.name.startsWith('_cf_') && !t.name.startsWith('sqlite_'))) {
      throw Error('new campaign requires an empty ledger');
    }
    sql.exec('CREATE TABLE classic_campaign(id INTEGER PRIMARY KEY CHECK(id=1), campaign TEXT NOT NULL, start_at INTEGER NOT NULL)');
    sql.exec('CREATE TABLE receipts(slot INTEGER PRIMARY KEY, input_sha TEXT NOT NULL, result TEXT NOT NULL)');
    // The provider invokes the same minute more than once on retry. Its two
    // possible observation slots must not become two financial commits.
    sql.exec('CREATE TABLE classic_schedule_receipts(scheduled_at INTEGER PRIMARY KEY, slot INTEGER NOT NULL UNIQUE REFERENCES receipts(slot))');
    initializeClassicWarning(sql);
    for (const profile of classicProfiles) {
      const endAt = endsAt?.[profile];
      if (!Number.isSafeInteger(endAt) || endAt <= startAt) throw Error('invalid study deadline');
      const table = 'bob_paper_' + profile;
      sql.exec('CREATE TABLE ' + table + '_control(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)');
      sql.exec('CREATE TABLE ' + table + '_cases(id TEXT PRIMARY KEY, day TEXT, started_at REAL, closed_at REAL, payload TEXT NOT NULL)');
      // The eight profiles each own at most one open position. This partial index
      // also keeps the preflight lookup independent of closed case history.
      sql.exec('CREATE UNIQUE INDEX classic_open_' + profile + ' ON ' + table + '_cases ((1)) WHERE closed_at IS NULL');
      sql.exec('CREATE TABLE ' + table + '_days(day TEXT PRIMARY KEY, payload TEXT NOT NULL)');
      const capital = openingCapital[profile];
      const control = {
        version: 'paper-four-v1', portfolio: profile, campaign, startAt, endAt,
        enabled: true, status: 'scheduled', currency: 'EUR', initialCapital: capital,
        cash: capital, equity: capital, dayOpeningEquity: capital, dayProfit: 0,
        totalProfit: 0, realizedProfit: 0, costsDebitedEur: 0, activeCase: null,
      };
      sql.exec('INSERT INTO ' + table + '_control VALUES(1,?)', JSON.stringify(control));
    }
    sql.exec('INSERT INTO classic_campaign VALUES(1,?,?)', campaign, startAt);
    return {status: 'opened', startAt};
  });
}

function verifyCampaignIdentity(control, profile, opening) {
  if (control?.portfolio !== profile || control.campaign !== opening.campaign ||
      control.startAt !== opening.start_at || control.currency !== 'EUR' ||
      control.initialCapital !== openingCapital[profile]) throw Error('classic campaign identity mismatch');
}

function verifyScheduledSlot(scheduledTime, slot) {
  if (!Number.isSafeInteger(scheduledTime) || scheduledTime <= 0 || scheduledTime % 60000 !== 0 ||
      ![scheduledTime / 30000, scheduledTime / 30000 + 1].includes(slot))
    throw Error('invalid scheduler slot');
}

function scheduledReceipt(sql, scheduledTime) {
  const row = sql.exec('SELECT s.slot,r.result FROM classic_schedule_receipts s LEFT JOIN receipts r ON r.slot=s.slot WHERE s.scheduled_at=?',scheduledTime).toArray()[0];
  if (!row) return null;
  verifyScheduledSlot(scheduledTime,row.slot);
  if (typeof row.result !== 'string') throw Error('missing financial receipt');
  return {status:'duplicate',slot:row.slot,accounts:JSON.parse(row.result)};
}

export function readClassicScheduledReceipt(storage, scheduledTime) {
  verifyScheduledSlot(scheduledTime,scheduledTime/30000);
  return storage.transactionSync(() => scheduledReceipt(storage.sql,scheduledTime));
}

// Verify the persisted case identity before exporting any trade or model snapshot.
// The row and JSON payload must describe the same open position and campaign.
function checkedOpenCase(row, profile, campaign) {
  const payload = JSON.parse(row.payload);
  if (typeof row.id !== 'string' || !row.id ||
      typeof row.day !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(row.day) ||
      !payload || typeof payload !== 'object' || Array.isArray(payload) ||
      payload.id !== row.id || payload.day !== row.day ||
      payload.profile !== profile || payload.campaign !== campaign) {
    throw Error('open case identity mismatch');
  }
  return payload;
}

// applyProfile executes the local model writes synchronously via sql.exec.
// A model must use this transaction-bound handle for *every* financial write.
export function commitClassicSlot(storage, event, applyProfile, checkFreshness) {
  const {slot,inputSha,previousSlot} = event;
  if (!Number.isSafeInteger(slot) || slot < 0 || typeof inputSha !== 'string' ||
      !/^[a-f0-9]{64}$/.test(inputSha) ||
      !(previousSlot === null || (Number.isSafeInteger(previousSlot) && previousSlot >= 0))) {
    throw Error('invalid classic slot');
  }
  const scheduledTime=event.scheduledTime;
  if (scheduledTime!==undefined) verifyScheduledSlot(scheduledTime,slot);
  return storage.transactionSync(() => {
    const sql = storage.sql;
    const opening = sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
    if (event.campaign !== classicCampaign || opening.campaign !== event.campaign ||
        slot < Math.floor(opening.start_at / 30000)) throw Error('wrong campaign or pre-opening slot');
    if(scheduledTime!==undefined){
      const original=scheduledReceipt(sql,scheduledTime);
      if(original)return original;
    }
    const prior = sql.exec('SELECT input_sha,result FROM receipts WHERE slot=?',slot).toArray()[0];
    if (prior) {
      if (scheduledTime!==undefined) throw Error('unbound scheduler receipt');
      if (prior.input_sha !== inputSha) throw Error('conflicting slot');
      return {status:'duplicate',accounts:JSON.parse(prior.result)};
    }
    const latest = sql.exec('SELECT MAX(slot) AS slot FROM receipts').one().slot;
    if (latest !== previousSlot || (latest !== null && slot <= latest)) throw Error('stale predecessor');
    // The original caller reads the same controls to calculate inputs and
    // passes the corresponding previousSlot. Never manufacture opening balances.
    let active = true;
    const exec = (statement,...params) => {
      if (!active) throw Error('classic transaction ended');
      return sql.exec(statement,...params);
    };
    try {
      const accounts = {};
      for (const profile of classicProfiles) {
        const query = 'SELECT payload FROM bob_paper_' + profile + '_control WHERE id=1';
        const before = JSON.parse(exec(query).one().payload);
        verifyCampaignIdentity(before,profile,opening);
        // Undefined is the only supported return; in particular an async model
        // cannot commit work past the transaction boundary.
        if (applyProfile(exec,profile,before) !== undefined) throw Error('synchronous model required');
        const after = JSON.parse(exec(query).one().payload);
        verifyCampaignIdentity(after,profile,opening);
        let missingBid = after.equity === null && after.valuationKnown === false &&
          after.quoteStatus === 'missing-or-stale' && Number.isSafeInteger(after.openUnits) && after.openUnits > 0 &&
          typeof after.activeCase === 'string' && after.activeCase.length > 0 &&
          Number.isSafeInteger(after.quoteMissingChecks) && after.quoteMissingChecks > 0 &&
          after.totalProfit === null && after.dayProfit === null;
        if(missingBid){
          const held=exec('SELECT payload FROM bob_paper_'+profile+'_cases WHERE id=? AND closed_at IS NULL',after.activeCase).toArray()[0];
          const item=held && JSON.parse(held.payload);
          missingBid=!!item && item.id===after.activeCase && item.profile===profile && item.campaign===classicCampaign &&
            (item.remainingUnits??0)+(item.pendingUnits??0)===after.openUnits;
        }
        if (!Number.isFinite(after.cash) ||
            !((Number.isFinite(after.equity) && after.valuationKnown !== false) || missingBid) || !Number.isFinite(after.costsDebitedEur ?? 0)) {
          throw Error('invalid model control');
        }
        accounts[profile] = {cash:after.cash,equity:after.equity,costs:after.costsDebitedEur ?? 0,
          active:after.activeCase ?? null};
      }
      if (checkFreshness() !== true) throw Error('expired before commit');
      exec('INSERT INTO receipts(slot,input_sha,result) VALUES(?,?,?)',slot,inputSha,JSON.stringify(accounts));
      if(scheduledTime!==undefined){
        exec('INSERT INTO classic_schedule_receipts(scheduled_at,slot) VALUES(?,?)',scheduledTime,slot);
        return {status:'booked',slot,accounts};
      }
      return {status:'booked',accounts};
    } finally {
      active = false;
    }
  });
}

// Snapshot the predecessor and its open cases together before any asynchronous I/O.
// Only the model's trade object goes to the existing private evaluator binding.
// commitClassicSlot rechecks previousSlot after the provider and model work.
export function classicMarketInputVersion(value) {
  return typeof value==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
}
export function classicMarketInputHeaders(version) {
  if(!classicMarketInputVersion(version))throw Error('classic market compute version unavailable');
  return {'Content-Type':'application/json','X-Bob-Classic-Input-Version':version};
}
export function verifyClassicMarketCompute(response,version) {
  if(!response.ok||!classicMarketInputVersion(version)||
     response.headers.get('X-Bob-Classic-Input-Version')!==version||
     response.headers.get('X-Bob-Classic-Market-Compute')!=='sqlite-do-v1')
    throw Error('classic market compute unavailable');
  return {version,kind:'sqlite-do-v1'};
}
export async function prepareClassicInput(storage, campaign, candleAnalysis, inputVersion, beforeInput=undefined) {
  if (campaign !== classicCampaign) throw Error('wrong campaign');
  const headers=classicMarketInputHeaders(inputVersion);
  const {previousSlot,trades,heldIsins} = storage.transactionSync(() => {
    const sql = storage.sql;
    const opening = sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
    if (opening.campaign !== campaign) throw Error('wrong campaign');
    const previousSlot = sql.exec('SELECT MAX(slot) AS slot FROM receipts').one().slot;
    const trades = {},heldIsins=[];
    for (const profile of classicProfiles) {
      const base = 'bob_paper_'+profile;
      const ctl = JSON.parse(sql.exec('SELECT payload FROM '+base+'_control WHERE id=1').one().payload);
      verifyCampaignIdentity(ctl,profile,opening);
      const rows = sql.exec('SELECT id,day,payload FROM '+base+'_cases WHERE closed_at IS NULL LIMIT 2').toArray();
      if (rows.length > 1 ||
          (rows.length === 0 ? ctl.activeCase !== null : ctl.activeCase !== rows[0].id)) {
        throw Error('open case mismatch');
      }
      if (rows.length) {
        const held=checkedOpenCase(rows[0],profile,campaign);
        const trade = held?.engine?.trade;
        if (!trade || typeof trade !== 'object' || Array.isArray(trade) || !Object.keys(trade).length)
          throw Error('invalid open trade');
        trades[profile] = trade;
        heldIsins.push(held.product?.isin);
      }
    }
    return {previousSlot,trades,heldIsins};
  });
  const body = JSON.stringify(trades);
  if (new TextEncoder().encode(body).length > 65536) throw Error('oversized trades');
  const productInput=beforeInput===undefined?undefined:await beforeInput(heldIsins);
  const response = await candleAnalysis.fetch('https://analysis.internal/classic-input',{
    method:'POST',headers,body,redirect:'manual'});
  const marketComputeEvidence=verifyClassicMarketCompute(response,inputVersion);
  const raw = await response.arrayBuffer();
  if (raw.byteLength < 2 || raw.byteLength > 1048576) throw Error('classic input size');
  let input;
  try { input=JSON.parse(new TextDecoder().decode(raw)); }
  catch { throw Error('classic input invalid'); }
  const observed = input?.monitoring;
  if (input?.scope !== 'external-paper-comparison-v1' || input.classicInputStatus !== 'policy-confirmed' ||
      !input.classicMarket || !observed || Array.isArray(observed) || typeof observed !== 'object' ||
      Object.keys(observed).length !== Object.keys(trades).length ||
      Object.keys(trades).some(p=>!Object.hasOwn(observed,p) || !observed[p])) throw Error('classic input mismatch');
  return {previousSlot,input:{...input,marketComputeEvidence},productInput};
}

// All methods in this module are internal. The caller retains the original snapshot
// while the private model computes a plan. Never accept a client-supplied snapshot.
const zurichDay = new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Zurich',year:'numeric',month:'2-digit',day:'2-digit'});
function readClassicModelState(storage,event,now) {
  if (!Number.isSafeInteger(now) || event.slot !== Math.floor(now/30000) || event.campaign !== classicCampaign ||
      !/^[a-f0-9]{64}$/.test(event.inputSha)) throw Error('invalid slot identity');
  const day = zurichDay.format(now);
  return storage.transactionSync(()=>{
    const sql=storage.sql;
    const opening=sql.exec('SELECT campaign,start_at FROM classic_campaign WHERE id=1').one();
    if(opening.campaign!==event.campaign || now<opening.start_at)throw Error('wrong model campaign');
    if(event.scheduledTime!==undefined){
      verifyScheduledSlot(event.scheduledTime,event.slot);
      const original=scheduledReceipt(sql,event.scheduledTime);
      if(original)return {duplicate:original};
    }
    const prior=sql.exec('SELECT input_sha,result FROM receipts WHERE slot=?',event.slot).toArray()[0];
    if(prior){
      if(event.scheduledTime!==undefined)throw Error('unbound scheduler receipt');
      if(prior.input_sha!==event.inputSha)throw Error('conflicting slot');
      return {duplicate:{status:'duplicate',accounts:JSON.parse(prior.result)}};
    }
    const previousSlot=sql.exec('SELECT MAX(slot) AS n FROM receipts').one().n;
    if (previousSlot!==event.previousSlot ||
        (previousSlot!==null && previousSlot>=event.slot)) throw Error('stale model snapshot');
    const accounts={};
    for(const p of classicProfiles){
      const base='bob_paper_'+p;
      const ctl=JSON.parse(sql.exec('SELECT payload FROM '+base+'_control WHERE id=1').one().payload);
      verifyCampaignIdentity(ctl,p,opening);
      const open=sql.exec('SELECT id,day,started_at,payload FROM '+base+'_cases WHERE closed_at IS NULL LIMIT 2').toArray();
      if(open.length>1 || (open[0]?.id??null)!==ctl.activeCase) throw Error('open case mismatch');
      const row=open[0]?{...open[0],payload:checkedOpenCase(open[0],p,opening.campaign)}:null;
      const days={};
      for(const d of new Set(row?[day,row.day]:[day])){
        const match=sql.exec('SELECT payload FROM '+base+'_days WHERE day=?',d).toArray()[0];
        days[d]=match?JSON.parse(match.payload):null;
      }
      accounts[p]={control:ctl,case:row,days};
    }
    return {campaign:opening.campaign,startAt:opening.start_at,previousSlot,slot:event.slot,inputSha:event.inputSha,accounts,
      ...(event.scheduledTime===undefined?{}:{scheduledTime:event.scheduledTime})};
  });
}

export async function verifyClassicObservation(sample,selections,quotes) {
  if(!sample || typeof sample!=='object' || Array.isArray(sample) ||
     sample.classicInputStatus!=='policy-confirmed' ||
     !sample.spots || !sample.classicPolicy || !sample.classicMarket ||
     !sample.monitoring || Array.isArray(sample.monitoring) || typeof sample.monitoring!=='object' ||
     !selections || Array.isArray(selections) || typeof selections!=='object' ||
     Object.keys(selections).length!==classicProfiles.length ||
     classicProfiles.some(p=>!Object.hasOwn(selections,p)) ||
     !quotes || Array.isArray(quotes) || typeof quotes!=='object') throw Error('unverified model input');
  const now=sample.now, spotAt=Date.parse(sample.spots.spot_price_as_of);
  const expiresAt=Math.min(spotAt+60001,sample.classicPolicy.expiresAt,(Math.floor(now/60000)+1)*60000);
  if (!Number.isSafeInteger(now) || !Number.isSafeInteger(spotAt) || !Number.isSafeInteger(expiresAt) ||
      sample.spots.is_genuine_xauusd_spot!==true || !Number.isFinite(sample.spots.xaus) ||
      sample.classicPolicy.version!=='entry-filter-v2-guarded:baseline' ||
      sample.classicPolicy.sourceDigest!=='2337776158b70c355fe7093c750988eb34f7f8d0c0a80a92b980254993fc341b' ||
      !Number.isSafeInteger(sample.classicPolicy.issuedAt) || sample.classicPolicy.issuedAt>now ||
      now<spotAt || now>=expiresAt)
    throw Error('expired model input');
  // Market analysis and product selection consume the complete verified windows.
  // In run_once only paper_stop_study.setup reads candles: the last 20 closed
  // five-minute observations. Keep all six original revision IDs and last clocks.
  const windows={}, steps={'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'4h':240};
  for(const [tf,n] of Object.entries(steps)){
    const rows=sample.barRows[tf], meta=sample.revisions[tf],step=n*60000;
    if(!Array.isArray(rows) || rows.length<200 || rows.length>240 || !Number.isSafeInteger(meta?.revision) ||
       meta.revision<1 || !/^[a-f0-9]{64}$/.test(meta.digest))throw Error('unverified candle revision');
    const last=JSON.parse(rows.at(-1)).openTime;
    if(last!==(Math.floor(now/step)-1)*step)throw Error('stale candle revision');
    windows[tf]={...meta,last,count:rows.length};
  }
  const compact={now,spots:sample.spots,classicPolicy:sample.classicPolicy,classicInputStatus:sample.classicInputStatus,
    classicMarket:sample.classicMarket,monitoring:sample.monitoring,windows,stopBars:sample.barRows['5m'].slice(-20)};
  if(sample.issuerFx!=null)compact.issuerFx=sample.issuerFx;
  if(sample.productInputEvidence!=null)compact.productInputEvidence=sample.productInputEvidence;
  if(sample.marketComputeEvidence!=null){
    const evidence=sample.marketComputeEvidence;
    if(!classicMarketInputVersion(evidence.version)||evidence.kind!=='sqlite-do-v1')
      throw Error('unverified market compute receipt');
    compact.marketComputeEvidence={version:evidence.version,kind:evidence.kind};
  }
  const observationJson=JSON.stringify({sample:compact,selections,quotes});
  const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(observationJson));
  const inputSha=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
  return {observationJson,inputSha,now,expiresAt};
}

export async function captureClassicModelState(storage,previousSlot,sample,selections,quotes,earlyWarningReview=false,scheduledTime=undefined) {
  if(typeof earlyWarningReview!=='boolean')throw Error('invalid research opt-in');
  const verified=await verifyClassicObservation(sample,selections,quotes);
  const {observationJson,inputSha,now,expiresAt}=verified;
  const snapshot=readClassicModelState(storage,{campaign:classicCampaign,previousSlot,slot:Math.floor(now/30000),inputSha,scheduledTime},now);
  if(snapshot.duplicate)return snapshot;
  const captured={snapshot,observationJson,now,expiresAt};
  if(earlyWarningReview)snapshot.earlyWarningReview=captureClassicWarning(storage,captured);
  return captured;
}

export function commitClassicModelPlan(storage,captured,plan,clock=Date.now) {
  const {snapshot,now,expiresAt}=captured;
  // The private original planner revalidates the pairs actually used by open
  // or newly entered cases. Spot freshness alone cannot cover a product pair
  // that was already close to its 90-second limit when planning began.
  const quoteExpiresAt=plan.quoteExpiresAt;
  if(quoteExpiresAt!==null && (!Number.isSafeInteger(quoteExpiresAt) ||
      quoteExpiresAt<=now || quoteExpiresAt>now+90001))throw Error('invalid model quote deadline');
  const commitExpiresAt=quoteExpiresAt===null?expiresAt:Math.min(expiresAt,quoteExpiresAt);
  const checkFreshness=()=>{const t=clock();return Number.isSafeInteger(t) && now<=t && t<commitExpiresAt;};
  for(const k of ['campaign','slot','previousSlot','inputSha']){
    if(snapshot[k]!==plan[k]) throw Error('wrong model plan');
  }
  if(!plan.accounts || Object.keys(plan.accounts).length!==classicProfiles.length ||
      classicProfiles.some(p=>!Object.hasOwn(plan.accounts,p))) throw Error('incomplete model plan');
  return commitClassicSlot(storage,snapshot,(exec,p,ctl)=>{
    const before=snapshot.accounts[p], out=plan.accounts[p], base='bob_paper_'+p;
    if(JSON.stringify(ctl)!==JSON.stringify(before.control) || out.control.endAt!==ctl.endAt || out.control.checkedAt!==now) throw Error('changed model control');
    const row=out.case, old=before.case;
    if(old && !row) throw Error('lost case');
    if(row){
      if(typeof row.id!=='string' || !row.id || row.payload.id!==row.id || row.payload.profile!==p ||
         row.payload.campaign!==classicCampaign || row.payload.day!==row.day ||
         !Number.isFinite(row.started_at) || (row.closed_at!==null && (!Number.isFinite(row.closed_at) || row.closed_at<row.started_at)) ||
         !Object.hasOwn(before.days,row.day) || (!old && (row.closed_at!==null || row.started_at!==now/1000)) || (old && (row.id!==old.id || row.day!==old.day || row.started_at!==old.started_at)))
        throw Error('wrong case identity');
      // Match run_once: a closed signal with outstanding units is still an
      // open ledger row. Settlement can use a later observed bid.
      const finished=row.payload.status!=='open' && !row.payload.pendingUnits;
      const settledMs=row.payload.settledAt || row.payload.closedAt;
      if(!['open','closed','inconclusive'].includes(row.payload.status) ||
         finished!==(row.closed_at!==null) ||
         (finished && (!Number.isSafeInteger(settledMs) || settledMs>now || row.closed_at!==settledMs/1000)))
        throw Error('inconsistent case settlement');
      if(old){
        if((row.closed_at!==null || JSON.stringify(old.payload)!==JSON.stringify(row.payload)) && exec('UPDATE '+base+'_cases SET payload=?, closed_at=? WHERE id=? AND closed_at IS NULL RETURNING id',
          JSON.stringify(row.payload),row.closed_at,row.id).toArray().length!==1) throw Error('stale case');
      }else{
        // An archived ID conflict rolls the entire slot back, including other profiles.
        exec('INSERT INTO '+base+'_cases(id,day,started_at,closed_at,payload) VALUES(?,?,?,?,?)',
          row.id,row.day,row.started_at,row.closed_at,JSON.stringify(row.payload));
      }
    }
    if((row && row.closed_at===null?row.id:null)!==out.control.activeCase) throw Error('position identity');
    for(const [d,v] of Object.entries(out.days)){
      if(!Object.hasOwn(before.days,d) || !v || typeof v!=='object' || Array.isArray(v)) throw Error('unexpected model day');
      exec('INSERT INTO '+base+'_days(day,payload) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET payload=excluded.payload',
        d,JSON.stringify(v));
    }
    if(JSON.stringify(ctl)!==JSON.stringify(out.control))
      exec('UPDATE '+base+'_control SET payload=? WHERE id=1',JSON.stringify(out.control));
  },checkFreshness);
}

// A planned entry may hit an already archived ID. Preserve the original SQL
// ON CONFLICT branch without ever sending historical balances or case payloads.
export function resolveArchivedClassicIds(storage,captured,plan) {
  const snap=captured.snapshot;
  for(const k of ['campaign','slot','previousSlot','inputSha'])if(snap[k]!==plan[k])throw Error('wrong model plan');
  return storage.transactionSync(()=>{
    const sql=storage.sql;
    if(sql.exec('SELECT MAX(slot) AS n FROM receipts').one().n!==snap.previousSlot)throw Error('stale model snapshot');
    const accounts={...snap.accounts};
    let found=false;
    for(const p of classicProfiles){
      const before=accounts[p],candidate=plan.accounts[p].case;
      if(before.case || !candidate)continue;
      if(!/^[a-f0-9]{64}$/.test(candidate.id))throw Error('wrong case identity');
      const existing=sql.exec('SELECT closed_at FROM bob_paper_'+p+'_cases WHERE id=?',candidate.id).toArray()[0];
      if(existing){
        if(existing.closed_at===null || before.occupied)throw Error('inconsistent case identity');
        found=true; accounts[p]={...before,occupied:candidate.id};
      }
    }
    return found?{...captured,snapshot:{...snap,accounts}}:null;
  });
}

// Private orchestration after the verified observation and selector are complete.
// No provider retry or market refresh is performed for a duplicate archive key.
export async function bookClassicObservation(storage,previousSlot,sample,selections,quotes,planModel,clock=Date.now,earlyWarningReview=false,scheduledTime=undefined) {
  let captured=await captureClassicModelState(storage,previousSlot,sample,selections,quotes,earlyWarningReview,scheduledTime);
  if(captured.duplicate)return captured.duplicate;
  const request=async c=>{
    const t=clock();
    if(!Number.isSafeInteger(t) || t<c.now || t>=c.expiresAt)throw Error('expired model input');
    return planModel(c.snapshot,c.observationJson);
  };
  let plan=await request(captured);
  // Another invocation may have finished during the model service await.
  if(scheduledTime!==undefined){
    const original=readClassicScheduledReceipt(storage,scheduledTime);
    if(original)return original;
  }
  const corrected=resolveArchivedClassicIds(storage,captured,plan);
  if(corrected){captured=corrected;plan=await request(captured);}
  const result=commitClassicModelPlan(storage,captured,plan,clock);
  if(earlyWarningReview && result.status==='booked')
    result.earlyWarningReview=commitClassicWarning(storage,captured,plan.earlyWarningReview,clock);
  return result;
}
