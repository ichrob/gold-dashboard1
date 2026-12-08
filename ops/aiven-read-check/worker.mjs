import postgres from 'postgres';
import { WorkflowEntrypoint } from 'cloudflare:workers';

export class AivenReadCheck extends WorkflowEntrypoint {
  async run(event, step) {
    return step.do('Read Aiven PostgreSQL', { retries: { limit: 0, delay: '1 second' }, timeout: '30 seconds' }, async () => {
      const sql = postgres(this.env.AIVEN.connectionString, {
        max: 1, fetch_types: false, prepare: false, connect_timeout: 8,
        onnotice() {}
      });
      try {
        const [row] = await sql`SELECT 1 AS probe, current_database() AS database,
          current_user AS role, clock_timestamp() AS observed_at,
          pg_database_size(current_database())::text AS database_bytes,
          (SELECT numbackends FROM pg_stat_database WHERE datname = current_database()) AS connections,
          (SELECT count(*)::int FROM information_schema.tables
           WHERE table_schema NOT IN ('information_schema','pg_catalog')
             AND table_type = 'BASE TABLE') AS visible_tables`;
        if (row.probe !== 1 || row.database !== 'defaultdb' || row.role !== 'bob_history_batch') {
          throw new Error('Unexpected Aiven database or role');
        }
        return { probe: row.probe, database: row.database, role: row.role,
          observedAt: row.observed_at.toISOString(), visibleTables: row.visible_tables,
          databaseBytes: row.database_bytes, connections: row.connections };
      } catch (error) {
        const code = /^[A-Z0-9_]{1,32}$/.test(error.code || '') ? error.code : 'CHECK_FAILED';
        throw new Error('Aiven read check: ' + code);
      } finally {
        await sql.end({ timeout: 1 });
      }
    });
  }
}

export default { fetch() { return new Response(null, { status: 404 }); } };
