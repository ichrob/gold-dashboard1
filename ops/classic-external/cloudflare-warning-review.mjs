// Optional research state inside the Classic candidate's existing SQLite DO.
// This module creates no Worker, namespace, binding, scheduler or provider call.
export const warningReviewVersion='early-warning-external-review-v1';
const arms=['early0','early30','early60','early120','trend_filter','confirmed'];
const horizons=['1','5','15','30','60'];
const maxCases=4096,maxActive=4,maxPayload=65536,maxReceipts=131072;
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
const bytes=value=>new TextEncoder().encode(JSON.stringify(value)).length;
const outcomes=new Set(['observed','simultaneous-main','duplicate-warning','capacity-deferred','session-horizon-too-short','started']);

export function initializeClassicWarning(sql) {
  // Called only while atomically creating a NEW campaign. No ALTER/migration.
  sql.exec('CREATE TABLE classic_warning_cases(id TEXT PRIMARY KEY, active INTEGER NOT NULL CHECK(active IN (0,1)), payload TEXT NOT NULL)');
  sql.exec('CREATE INDEX classic_warning_active ON classic_warning_cases(id) WHERE active=1');
  sql.exec("CREATE TABLE classic_warning_receipts(slot INTEGER PRIMARY KEY, ordinal INTEGER NOT NULL UNIQUE, input_sha TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('committed','failed')), outcome TEXT NOT NULL, observed_at INTEGER NOT NULL)");
}

function latest(sql) {
  return sql.exec('SELECT slot,ordinal FROM classic_warning_receipts ORDER BY slot DESC LIMIT 1').toArray()[0];
}

function candidateId(market) {
  const w=market?.earlyWarning;
  return w?.version==='early-warning-v2' && Number.isSafeInteger(w.signalBarAt) &&
    w.signalBarAt>=0 && ['LONG','SHORT'].includes(w.direction)
    ?`${warningReviewVersion}:${w.signalBarAt}:${w.direction}`:null;
}

function checkedCase(value) {
  if(!value || value.version!==warningReviewVersion || !['open','complete'].includes(value.status) ||
    !Number.isSafeInteger(value.barAt) || !['LONG','SHORT'].includes(value.direction) ||
    value.id!==`${warningReviewVersion}:${value.barAt}:${value.direction}` ||
    value.realOrders!==false || value.liveRulesChanged!==false ||
    !value.arms || Object.keys(value.arms).length!==arms.length || arms.some(a=>!Object.hasOwn(value.arms,a)) ||
    bytes(value)>maxPayload)throw Error('invalid research case');
  for(const key of ['startedAt','startedObservedAt','lastSourceAt','deadlineAt']) {
    if(!Number.isSafeInteger(value[key]) || value[key]<0)throw Error('invalid research clock');
  }
  if(value.startedAt>value.startedObservedAt || value.lastSourceAt<value.startedAt ||
     value.deadlineAt<=value.startedObservedAt)throw Error('inconsistent research clock');
  return value;
}

export function captureClassicWarning(storage,captured) {
  try {
    const market=JSON.parse(captured.observationJson).sample.classicMarket;
    return storage.transactionSync(()=>{
      const sql=storage.sql;
      const last=latest(sql);
      const rows=sql.exec('SELECT id,payload FROM classic_warning_cases WHERE active=1 ORDER BY id LIMIT 5').toArray();
      const count=sql.exec('SELECT count(*) AS n FROM classic_warning_cases').one().n;
      if(rows.length>maxActive || count>maxCases || (last?.ordinal??0)>=maxReceipts)
        throw Error('research capacity');
      const cases=rows.map(row=>{
        const value=checkedCase(JSON.parse(row.payload));
        if(value.id!==row.id || value.status!=='open')throw Error('research identity');
        return value;
      });
      const candidate=candidateId(market);
      const occupied=candidate && !rows.some(r=>r.id===candidate) &&
        sql.exec('SELECT 1 FROM classic_warning_cases WHERE id=?',candidate).toArray().length?candidate:null;
      const result={version:warningReviewVersion,previousSlot:last?.slot??null,count,cases,occupied};
      if(bytes(result)>262144)throw Error('research snapshot limit');
      return result;
    });
  } catch (_) {
    // The optional research read must not prevent the account transaction.
    return {unavailable:true};
  }
}

function verifyTransition(before,after,sample) {
  checkedCase(after);
  const now=sample.now,spotAt=Date.parse(sample.spots.spot_price_as_of);
  if(after.lastSourceAt>spotAt)throw Error('research source changed');
  if(before) {
    for(const key of ['id','version','direction','barAt','startedAt','startedObservedAt','day','deadlineAt'])
      if(before[key]!==after[key])throw Error('research origin changed');
    if(before.lastSourceAt>after.lastSourceAt)throw Error('research clock regressed');
  } else if(after.id!==candidateId(sample.classicMarket) || after.startedAt!==spotAt ||
      after.startedObservedAt!==now)throw Error('research entry not original');
  for(const name of arms) {
    const old=before?.arms[name],arm=after.arms[name];
    if(!['waiting','observing','complete','inconclusive','no-entry'].includes(arm.status))throw Error('research arm state');
    if(old && ['complete','inconclusive','no-entry'].includes(old.status) && !same(old,arm))
      throw Error('terminal research arm changed');
    if(old?.entryAt!==undefined) {
      for(const key of ['entryAt','decisionAt','entrySpot'])if(old[key]!==arm[key])throw Error('research entry changed');
    } else if(arm.entryAt!==undefined &&
      (arm.entryAt!==spotAt || arm.decisionAt!==now || arm.entrySpot!==sample.spots.xaus))
      throw Error('research entry source mismatch');
    const previous=old?.horizons??{},current=arm.horizons??{};
    for(const key of Object.keys(previous))if(!same(previous[key],current[key]))throw Error('research horizon rewritten');
    for(const [key,h] of Object.entries(current)) {
      if(!horizons.includes(key) || !['observed','inconclusive'].includes(h.status))throw Error('invalid research horizon');
      if(Object.hasOwn(previous,key) || h.status==='inconclusive')continue;
      if(h.dueAt!==arm.entryAt+Number(key)*60000 || h.sourceAt!==spotAt || h.observedAt!==now ||
        spotAt<h.dueAt || spotAt-h.dueAt>45000 || !Number.isFinite(h.spotReturnPct) ||
        typeof h.directionHit!=='boolean')throw Error('research horizon clock mismatch');
      const p=h.product;
      if(!p || !['unpriced','observed-issuer-model'].includes(p.status))throw Error('invalid research product result');
      if(p.status==='observed-issuer-model' &&
        (p.actualNetVerified!==false || p.brokerExecutionVerified!==false || !Number.isFinite(p.netEur) ||
         !Number.isSafeInteger(p.exitBidAt) || p.exitBidAt<h.dueAt || p.exitBidAt<=p.entryAskAt || p.exitBidAt>now))
        throw Error('research product clock or scope');
    }
  }
}

function record(storage,captured,plan,clock,failed=false) {
  const {snapshot,now,expiresAt}=captured;
  return storage.transactionSync(()=>{
    const sql=storage.sql,slot=snapshot.slot,inputSha=snapshot.inputSha;
    const prior=sql.exec('SELECT input_sha,state,outcome,observed_at FROM classic_warning_receipts WHERE slot=?',slot).toArray()[0];
    if(prior) {
      if(prior.input_sha!==inputSha)throw Error('research receipt conflict');
      return {slot,inputSha,state:prior.state,outcome:prior.outcome,observedAt:prior.observed_at,persisted:true};
    }
    const booked=sql.exec('SELECT input_sha FROM receipts WHERE slot=?',slot).toArray()[0];
    if(booked?.input_sha!==inputSha || sql.exec('SELECT MAX(slot) AS n FROM receipts').one().n!==slot)
      throw Error('research requires the committed financial slot');
    const last=latest(sql),ordinal=(last?.ordinal??0)+1;
    if((last && last.slot>=slot) || ordinal>maxReceipts)throw Error('research receipt order or capacity');
    let state='failed',outcome='research-commit-rejected',until=null;
    if(!failed) {
      const before=snapshot.earlyWarningReview;
      if(!before || before.unavailable || plan?.version!==warningReviewVersion || plan.state!=='committed' ||
         !outcomes.has(plan.outcome) || plan.previousSlot!==before.previousSlot ||
         (last?.slot??null)!==before.previousSlot || typeof plan.newCase!=='boolean' ||
         plan.count!==before.count+Number(plan.newCase) || plan.count>maxCases ||
         !Array.isArray(plan.cases) || plan.cases.length>maxActive+1)throw Error('invalid research plan');
      const deadline=plan.quoteExpiresAt;
      if(deadline!==null && (!Number.isSafeInteger(deadline) || deadline<=now || deadline>now+90001))
        throw Error('invalid research quote deadline');
      until=deadline===null?expiresAt:Math.min(expiresAt,deadline);
      const fresh=()=>{const t=clock();return Number.isSafeInteger(t) && now<=t && t<until;};
      if(!fresh())throw Error('expired research input');
      const sample=JSON.parse(captured.observationJson).sample;
      const old=new Map(before.cases.map(c=>[c.id,c]));
      const current=sql.exec('SELECT id,payload FROM classic_warning_cases WHERE active=1 ORDER BY id LIMIT 5').toArray();
      if(current.length!==old.size || current.some(r=>!same(JSON.parse(r.payload),old.get(r.id))))
        throw Error('research predecessor changed');
      let added=0;const seen=new Set();
      for(const item of plan.cases) {
        if(seen.has(item.id))throw Error('duplicate research change');
        seen.add(item.id);
        const existing=old.get(item.id);
        verifyTransition(existing,item,sample);
        if(existing) {
          if(sql.exec('UPDATE classic_warning_cases SET active=?,payload=? WHERE id=? AND active=1 RETURNING id',
            Number(item.status==='open'),JSON.stringify(item),item.id).toArray().length!==1)throw Error('stale research case');
        } else {
          if(before.occupied===item.id || ++added>1)throw Error('archived research collision');
          sql.exec('INSERT INTO classic_warning_cases VALUES(?,?,?)',item.id,Number(item.status==='open'),JSON.stringify(item));
        }
      }
      const active=sql.exec('SELECT id FROM classic_warning_cases WHERE active=1 LIMIT 5').toArray().length;
      if(added!==Number(plan.newCase) || active!==plan.active || active>maxActive || !fresh())
        throw Error('research transition count or expiry');
      state='committed';outcome=plan.outcome;
    }
    const at=clock();
    if(!Number.isSafeInteger(at) || at<now || (state==='committed' && at>=until))throw Error('invalid research receipt clock');
    sql.exec('INSERT INTO classic_warning_receipts VALUES(?,?,?,?,?,?)',slot,ordinal,inputSha,state,outcome,at);
    return {slot,inputSha,state,outcome,observedAt:at,persisted:true};
  });
}

export function commitClassicWarning(storage,captured,plan,clock) {
  try {return record(storage,captured,plan,clock);}
  catch (_) {
    // Roll back research only, then append an honest failure. Never retry or
    // rewrite the eight-account financial commit, even if storage is unavailable.
    try {return record(storage,captured,null,clock,true);}
    catch (_) {return {state:'failed',outcome:'research-commit-rejected',persisted:false};}
  }
}
