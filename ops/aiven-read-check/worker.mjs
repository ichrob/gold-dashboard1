import postgres from 'postgres';
import { WorkerEntrypoint, WorkflowEntrypoint } from 'cloudflare:workers';

async function readDatabase(env) {
  const sql = postgres(env.AIVEN.connectionString, {
    max: 1, fetch_types: false, prepare: false, connect_timeout: 8, onnotice() {}
  });
  try {
    const [row] = await sql.begin('read only', tx => tx`
      SELECT 1 AS probe, current_database() AS database, current_user AS role,
        current_setting('transaction_read_only') AS read_mode, clock_timestamp() AS observed_at,
        pg_database_size(current_database())::text AS database_bytes,
        (SELECT numbackends FROM pg_stat_database WHERE datname=current_database()) AS connections,
        (SELECT count(*)::int FROM information_schema.tables
         WHERE table_schema NOT IN ('information_schema','pg_catalog') AND table_type='BASE TABLE') AS visible_tables,
        CASE WHEN count(*) FILTER (WHERE backend_type IS NULL)=0
          THEN count(*) FILTER (WHERE backend_type='client backend')::int END AS clients,
        CASE WHEN count(*) FILTER (WHERE backend_type IS NULL OR (backend_type='client backend' AND state IS NULL))=0
          THEN count(*) FILTER (WHERE backend_type='client backend' AND state='active')::int END AS active_clients
      FROM pg_stat_activity WHERE pid<>pg_backend_pid()`);
    if (row.probe !== 1 || row.database !== 'defaultdb' || row.role !== 'bob_history_batch' || row.read_mode !== 'on') {
      throw new Error('Unexpected Aiven database, role or read mode');
    }
    return { probe: row.probe, database: row.database, role: row.role, observedAt: row.observed_at.toISOString(),
      visibleTables: row.visible_tables, databaseBytes: row.database_bytes, connections: row.connections,
      clientConnections: row.clients, activeClients: row.active_clients };
  } catch (error) {
    const code = /^[A-Z0-9_]{1,32}$/.test(error.code || '') ? error.code : 'CHECK_FAILED';
    throw new Error('Aiven read check: ' + code);
  } finally {
    await sql.end({ timeout: 1 });
  }
}

export class AivenHealth extends WorkerEntrypoint {
  async sample() {
    const row = await readDatabase(this.env);
    return { status: 'observed', observedAt: row.observedAt, databaseBytes: Number(row.databaseBytes),
      clientConnections: row.clientConnections, activeClients: row.activeClients, hostMemoryAvailablePercent: null };
  }
}

export class AivenReadCheck extends WorkflowEntrypoint {
  async run(event, step) {
    return step.do('Read Aiven PostgreSQL', { retries: { limit: 0, delay: '1 second' }, timeout: '30 seconds' },
      () => readDatabase(this.env));
  }
}

export default { fetch() { return new Response(null, { status: 404 }); } };
