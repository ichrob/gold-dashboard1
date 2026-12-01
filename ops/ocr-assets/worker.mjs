// Only the public engine and language files listed in Bob's pinned manifest.
import assets from '../../ocr_assets.json';

export default {
  async fetch(request, env, ctx) {
    if (request.method !== 'GET' && request.method !== 'HEAD')
      return new Response(null, {status:405, headers:{Allow:'GET, HEAD'}});
    const url = new URL(request.url);
    const [, prefix, digest, name, ...extra] = url.pathname.split('/');
    if (prefix !== 'v1' || extra.length || url.search || !Object.hasOwn(assets, name)
        || assets[name][1] !== digest) return new Response(null, {status:404});
    const cache = caches.default;
    const hit = await cache.match(url.href);
    if (hit) return request.method === 'HEAD' ? new Response(null, hit) : hit;
    const upstream = await fetch(assets[name][0], {redirect:'manual'});
    if (!upstream.ok) return new Response(null, {status:502});
    const limit = 8 * 1024 * 1024;
    const chunks = [];
    let size = 0;
    const reader = upstream.body.getReader();
    for (;;) {
      const {value, done} = await reader.read();
      if (done) break;
      size += value.length;
      if (size > limit) { await reader.cancel(); return new Response(null, {status:502}); }
      chunks.push(value);
    }
    const bytes = await new Blob(chunks).arrayBuffer();
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
    if (Array.from(hash, n => n.toString(16).padStart(2,'0')).join('') !== digest)
      return new Response(null, {status:502});
    const response = new Response(bytes, {headers:{
      'Content-Type': name.endsWith('.js') ? 'application/javascript' : 'application/octet-stream',
      'Cache-Control':'public, max-age=31536000, immutable', 'X-Content-Type-Options':'nosniff',
      'Content-Length':String(size)
    }});
    ctx.waitUntil(cache.put(url.href, response.clone()));
    return request.method === 'HEAD' ? new Response(null, response) : response;
  }
};
