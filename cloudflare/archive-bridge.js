import { WorkerEntrypoint } from 'cloudflare:workers';
const KEY = 'bob-synthetic-db-restore-v1-7796680dbc568c1d3ccdcbb302c48c69103281811617247f76aa568da8e9d3d0';
const EXPECTED = '7796680dbc568c1d3ccdcbb302c48c69103281811617247f76aa568da8e9d3d0';
export default class extends WorkerEntrypoint {
  fetch() { return new Response('Not found', {status:404}); }
  async probeSyntheticArchive() {
    const obj = await this.env.ARCHIVE.get(KEY);
    if (!obj) return {verified:false};
    if (obj.size !== 194) { await obj.body.cancel(); return {verified:false}; }
    const bytes = await obj.arrayBuffer();
    if (bytes.byteLength !== 194) return {verified:false};
    const hex = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)), b => b.toString(16).padStart(2,'0')).join('');
    return {verified:hex===EXPECTED,syntheticOnly:true,bytes:194};
  }
}
