import {build} from 'esbuild';
await build({
  entryPoints:['worker.mjs'],outfile:'dist.mjs',format:'esm',platform:'node',
  bundle:true,minify:true,alias:{'redis-errors':'redis-errors/lib/modern.js'},external:['cloudflare:*'],
  banner:{js:`import buffer from 'node:buffer'; import decoder from 'node:string_decoder'; import assert from 'node:assert'; import util from 'node:util';
const builtins={buffer,string_decoder:decoder,assert,util};
function require(name){if(!Object.hasOwn(builtins,name))throw new Error('Unsupported module');return builtins[name];}`}
});
