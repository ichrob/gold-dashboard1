// Include the isolated storage adapter tests in Bob's existing JS regression loop.
// No Cloudflare credentials, requests, or provisioned resources are used.
const {execFileSync} = require('node:child_process');
const {join} = require('node:path');
execFileSync(process.execPath, ['--test', join(__dirname, 'ops/paper-offload/confirmed-shadow-d1.test.mjs')], {stdio: 'inherit', timeout: 30000});
