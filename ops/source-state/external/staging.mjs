import {createClient} from '@libsql/client/web';
import worker from '../worker.mjs';

const paths = new Set(['/v1/operations', '/v1/ledger', '/v1/status-views']);

function result(value) {
  return {results: value.rows.map(row => Object.fromEntries(
    value.columns.map((key, index) => [key, row[index]]))),
    meta: {changes: value.rowsAffected}};
}

// Closed SQL templates are supplied by worker.mjs; all user data is bound.
const journalTable = /\bbob_(?:operations_v1|operation_codes_v1|health_flags_v2|health_samples_v2|repairs_v1|status_views_v1|operations_archive_cursor_v1)\b/g;

export function session(client, isolated = false) {
  function prepare(sql, args = []) {
    const statement = {sql: isolated ? sql.replace(journalTable, name => name.replace('bob_', 'bob_next_')) : sql, args};
    const all = async () => result(await client.execute(statement));
    return {statement, bind: (...values) => prepare(sql, values),
      all, run: all, first: async () => (await all()).results[0] ?? null};
  }
  return {prepare, async batch(statements) {
    const batch = statements.map(item => item.statement);
    const mode = batch.every(item => /^\s*SELECT\b/i.test(item.sql)) ? 'read' : 'write';
    return (await client.batch(batch, mode)).map(result);
  }};
}

export function stagingFetch(openClient) {
  return async (request, env, ctx) => {
    if (!paths.has(new URL(request.url).pathname)) return new Response(null, {status: 404});
    if (!env.WRITE_TOKEN || request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN)
      return new Response(null, {status: 403});
    const client = openClient({url: env.TURSO_DATABASE_URL, authToken: env.TURSO_AUTH_TOKEN});
    const pending = [];
    const context = {waitUntil(task) {
      pending.push(task);
      ctx.waitUntil(task);
    }};
    try {
      return await worker.fetch(request, {WRITE_TOKEN: env.WRITE_TOKEN,
        HEALTH_CODE_STORAGE: env.HEALTH_CODE_STORAGE,
        OPS_ARCHIVE: env.OPS_ARCHIVE,
        DB: {withSession: () => session(client, env.JOURNAL_TABLE_SET === 'next')}}, context);
    } finally {
      if (pending.length) ctx.waitUntil(Promise.allSettled(pending).then(() => client.close()));
      else client.close();
    }
  };
}

export default {fetch: stagingFetch(createClient)};
