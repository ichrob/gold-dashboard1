import postgres from 'postgres';
import { WorkflowEntrypoint } from 'cloudflare:workers';

const campaign = 'better-v1-20261019';
const encoder = new TextEncoder();

function iso(epoch) {
  if (!Number.isSafeInteger(epoch) || epoch <= 0) throw new Error('Missing source timestamp');
  return new Date(epoch).toISOString();
}

async function revision(text) {
  const bytes = await crypto.subtle.digest('SHA-256', encoder.encode(text));
  return Array.from(new Uint8Array(bytes), b => b.toString(16).padStart(2, '0')).join('');
}

async function readSources(catalog) {
  const { results: days } = await catalog.prepare(
    'SELECT day,reported_at,observed,valid,expected FROM bob_research_coverage_daily_v1 WHERE campaign=? ORDER BY day DESC LIMIT 20'
  ).bind(campaign).all();
  const entries = [];
  for (const day of days) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day.day) ||
        ![day.observed, day.valid, day.expected].every(n => Number.isSafeInteger(n) && n >= 0) ||
        day.valid > day.observed) throw new Error('Invalid research coverage');
    const raw = JSON.stringify({ campaign, ...day });
    entries.push({ kind:'research', key:campaign+'/'+day.day,
      rev:await revision(raw), at:iso(day.reported_at), raw });
  }

  const paper = await catalog.prepare(
    "SELECT json_extract(payload,'$.independentIntradayPaper') AS snapshot FROM bob_simulation_status_v1 WHERE id=1"
  ).first();
  if (paper?.snapshot) {
    if (encoder.encode(paper.snapshot).byteLength > 240000) throw new Error('Paper snapshot exceeds storage bound');
    const payload = JSON.parse(paper.snapshot);
    if (payload.status === 'observed' && payload.readOnly === true && payload.realOrders === false &&
        Array.isArray(payload.accounts) && payload.accounts.length > 0 &&
        payload.accounts.length === payload.accountCount) {
      entries.push({ kind:'simulation', key:'independentIntradayPaper',
        rev:await revision(paper.snapshot), at:iso(payload.checkedAt), raw:paper.snapshot });
    }
  }
  // The independent paper study above and Bob's Classic account controls have different owners.
  // Preserve the control's own observation time, even when its enclosing report is republished.
  const classic = await catalog.prepare(`
    SELECT json_extract(a.value,'$.profile') AS profile, json_extract(a.value,'$.status') AS status,
           json_extract(a.value,'$.checkedAt') AS checkedAt
    FROM bob_simulation_status_v1 AS s,json_each(s.payload,'$.accounts') AS a
    WHERE s.id=1 AND json_extract(s.payload,'$.scope')='live-controls-and-current-day-case-sample'
      AND json_extract(a.value,'$.profile') IN ('trend800nov','normal1000nov','ema3000nov',
          'noema5000nov','trend1000dec','normal1000dec','early1000dec','early5m1000nov')
    ORDER BY profile`).all();
  const profiles = new Set();
  for (const control of classic.results) {
    if (profiles.has(control.profile) || !Number.isFinite(control.checkedAt) ||
        typeof control.status !== 'string' || !control.status.length) {
      throw new Error('Invalid Classic control observation');
    }
    profiles.add(control.profile);
    const raw = JSON.stringify({ source: 'classic-account-control', ...control });
    entries.push({ kind:'simulation', key:'classic-control/'+control.profile,
      rev:await revision(raw), at:iso(Math.floor(control.checkedAt)), raw });
  }
  return entries;
}

async function writeVerified(tx, entry) {
  const inserted = await tx`INSERT INTO bob_evidence.results
    (kind,source_key,source_revision,observed_at,payload)
    VALUES (${entry.kind},${entry.key},${entry.rev},${entry.at},${entry.raw}::text::jsonb)
    ON CONFLICT (kind,source_key,source_revision) DO NOTHING RETURNING source_revision`;
  const [check] = await tx`SELECT observed_at=${entry.at}::timestamptz AND payload=${entry.raw}::text::jsonb AS identical
    FROM bob_evidence.results WHERE kind=${entry.kind} AND source_key=${entry.key} AND source_revision=${entry.rev}`;
  if (check?.identical !== true) throw new Error('Source revision readback mismatch');
  return inserted.length;
}

async function researchReport(sql, cache, entries) {
  const revisions = entries.filter(row => row.kind === 'research').map(row => row.rev).sort();
  const version = 'reported-days-coverage-v1';
  const digest = await revision(JSON.stringify(revisions));
  let cached;
  try {
    cached = await cache.lookup(digest, version);
  } catch {
    // A cache outage must not prevent the authoritative SQL report.
  }
  if (cached && cached.total === revisions.length && Number.isSafeInteger(cached.complete) &&
      cached.complete >= 0 && cached.complete <= cached.total &&
      cached.incomplete === cached.total - cached.complete) {
    return { ...cached, cache: 'hit', reportSqlQueries: 0 };
  }

  const [counts] = await sql`SELECT count(*)::int AS total,
      (count(*) FILTER (WHERE (payload->>'expected')::bigint > 0
        AND (payload->>'valid')::bigint >= (payload->>'expected')::bigint))::int AS complete
    FROM bob_evidence.results WHERE kind='research'
      AND source_revision IN (SELECT jsonb_array_elements_text(${JSON.stringify(revisions)}::text::jsonb))`;
  if (counts.total !== revisions.length) throw new Error('Research report revision mismatch');
  const summary = { total: counts.total, complete: counts.complete, incomplete: counts.total - counts.complete };
  let stored = false;
  try {
    stored = await cache.store(digest, version, summary);
  } catch {
    // The SQL answer is usable even if Valkey cannot accept this entry.
  }
  return { ...summary, cache: stored ? 'filled' : 'unavailable', reportSqlQueries: 1 };
}

export class CaptureResults extends WorkflowEntrypoint {
  async run(event, step) {
    if (event.instanceId.startsWith('daily-')) {
      const day = event.instanceId.slice(6);
      const due = Date.parse(day + 'T20:52:00Z');
      if (!Number.isFinite(due) || new Date(due).toISOString().slice(0, 10) !== day) {
        throw new Error('Invalid daily capture date');
      }
      const wait = await step.do('Check capture time', async () => due > Date.now());
      if (wait) await step.sleepUntil('Wait for weekday capture', new Date(due));
      await step.do('Queue next weekday before capture', async () => {
        const next = new Date(Math.max(due, Date.now()));
        next.setUTCHours(20, 52, 0, 0);
        if (next.getTime() <= Date.now()) next.setUTCDate(next.getUTCDate() + 1);
        while ([0, 6].includes(next.getUTCDay())) next.setUTCDate(next.getUTCDate() + 1);
        const id = 'daily-' + next.toISOString().slice(0, 10);
        await this.env.CAPTURE.createBatch([{ id }]);
        return id;
      });

      // Final coverage is published after the 22:00 Zurich close on a 15-minute cadence.
      const afterClose = Date.parse(day + 'T21:20:00Z');
      const waitForReport = await step.do('Check for final daily report window', async () => afterClose > Date.now());
      if (waitForReport) await step.sleepUntil('Wait for final daily report window', new Date(afterClose));
    }
    return step.do('Capture verified external results', { retries:{limit:2,delay:'5 seconds',backoff:'exponential'},timeout:'45 seconds' }, async () => {
      const sql = postgres(this.env.RESULTS.connectionString, {max:1,prepare:false,fetch_types:false,connect_timeout:8,onnotice(){}});
      try {
        const [origin] = await sql`SELECT current_database() AS db, current_user AS role`;
        if (origin.db !== 'bob_results' || origin.role !== 'bob_results_writer') throw new Error('Unexpected database binding');
        const entries = await readSources(this.env.CATALOG);
        const capture = await sql.begin(async tx => {
          const counts = { research:0, simulation:0, inserted:0 };
          for (const entry of entries) {
            counts.inserted += await writeVerified(tx, entry);
            counts[entry.kind]++;
          }
          await tx`INSERT INTO bob_evidence.results(kind,source_key,source_revision,observed_at,payload)
            SELECT 'monitoring','postgres/database-capacity',${event.instanceId},clock_timestamp(),
              jsonb_build_object('database',datname,'databaseBytes',pg_database_size(datname),'connections',numbackends,'source','pg_stat_database')
            FROM pg_stat_database WHERE datname=current_database()
            ON CONFLICT (kind,source_key,source_revision) DO NOTHING`;
          const [metric] = await tx`SELECT observed_at, payload->>'databaseBytes' AS bytes FROM bob_evidence.results
             WHERE kind='monitoring' AND source_key='postgres/database-capacity' AND source_revision=${event.instanceId}`;
          if (!metric || !(Number(metric.bytes)>0)) throw new Error('Missing capacity readback');
          return {...counts, monitoring:1, databaseBytes:metric.bytes, capacityObservedAt:metric.observed_at.toISOString()};
        });
        const controls = entries.filter(entry => entry.key.startsWith('classic-control/'));
        const controlTimes = controls.map(entry => entry.at).sort();
        const classicControls = { observed: controls.length, expected: 8,
          oldestSourceAt: controlTimes[0] ?? null, latestSourceAt: controlTimes.at(-1) ?? null };
        const researchCoverage = await researchReport(sql, this.env.CACHE, entries);
        return { ...capture, researchCoverage, classicControls };
      } catch (error) {
        const code = /^[0-9A-Z_]{2,32}$/.test(error.code || '') ? error.code : 'CHECK_FAILED';
        throw new Error('Results capture failed: '+code);
      } finally {
        await sql.end({timeout:1});
      }
    });
  }
}
export default {
  fetch() {
    return new Response(null, { status: 404 });
  }
};
