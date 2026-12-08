// Deterministic, network-free product selection for each policy-scoped market.
const fs = require('node:fs');
const offline = () => { throw Error('network disabled in classic selector'); };
require('node:net').Socket.prototype.connect = offline;
globalThis.fetch = offline;
const selector = require('../../paper_selection.js');
const input = JSON.parse(fs.readFileSync(0,'utf8'));
const output = {};
for (const [profile, market] of Object.entries(input.markets || {})) {
  output[profile] = selector.evaluate({market,bundle:input.bundle,
    products:input.products,quotes:input.quotes},input.now);
}
process.stdout.write(JSON.stringify(output));
