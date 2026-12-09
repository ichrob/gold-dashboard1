// Deterministic, network-free product selection for each policy-scoped market.
const fs = require('node:fs');
const offline = () => { throw Error('network disabled in classic selector'); };
require('node:net').Socket.prototype.connect = offline;
globalThis.fetch = offline;
const selector = require('../../paper_selection.js');
const input = JSON.parse(fs.readFileSync(0,'utf8'));
const output = {};
for (const [profile, market] of Object.entries(input.markets || {})) {
  if (profile === 'early5m1000nov' && market?.paperEntrySource !== 'two-candle-5m-paper-v1') {
    // The original two-5m account never falls through to the main selector.
    // Missing or invalid source approval is a wait, not a different strategy.
    output[profile] = {choices:[],reasons:['Zwei-5m-Originalfreigabe fehlt']};
    continue;
  }
  output[profile] = selector.evaluate({market,bundle:input.bundle,
    products:input.products,quotes:input.quotes,
    twoCandlePaper:profile === 'early5m1000nov'},input.now);
}
process.stdout.write(JSON.stringify(output));
