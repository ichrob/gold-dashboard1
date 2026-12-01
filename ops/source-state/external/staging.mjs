import {createClient} from '@libsql/client/web';
import worker from '../worker.mjs';

const paths = new Set(['/v1/operations', '/v1/ledger', '/v1/status-views']);

function result(value) {
  return {results: value.rows.map(row => Object.fromEntries(
    value.columns.map((key, index) => [key, row[index]]))),
    meta: {changes: value.rowsAffected}};
}

export function session(client) {
  function prepare(sql, args = []) {
    const statement = {sql, args};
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

export default {
  async fetch(request, env, ctx) {
    if (!paths.has(new URL(request.url).pathname)) return new Response(null, {status: 404});
    if (!env.WRITE_TOKEN || request.headers.get('Authorization') !== 'Bearer ' + env.WRITE_TOKEN)
      return new Response(null, {status: 403});
    const client = createClient({url: env.TURSO_DATABASE_URL, authToken: env.TURSO_AUTH_TOKEN});
    try {
      return await worker.fetch(request, {WRITE_TOKEN: env.WRITE_TOKEN,
        HEALTH_CODE_STORAGE: env.HEALTH_CODE_STORAGE,
        DB: {withSession: () => session(client)}}, ctx);
    } finally {
      client.close();
    }
  }
};
