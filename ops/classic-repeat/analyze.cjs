// Internal subprocess of the local booking service. Inputs are never broker orders.
const fs = require('node:fs');
// The evaluator consumes only supplied observations; all provider I/O is in the parent.
const offline = () => { throw Error('network disabled in classic evaluator'); };
require('node:net').Socket.prototype.connect = offline;
globalThis.fetch = offline;
const {evaluate} = require('../../background_analysis.js');
const selector = require('../../paper_selection.js');
(async () => {
  const input = JSON.parse(fs.readFileSync(0,'utf8'));
  const {classicIssuer} = await import('../candle-analysis/paper-input.mjs');
  const issue = await classicIssuer(input.proof);
  const now = input.now;
  // The parent uses the observation clock and rejects delayed commits.
  const NativeDate = Date;
  global.Date = class extends NativeDate {
    constructor(...args) { super(...(args.length ? args : [now])); }
    static now() { return now; }
  };
  const learningPolicy = issue(now);
  if (!learningPolicy) throw Error('learning-policy-unavailable');
  const config = {timeframe:'15m',trailAtr:1.5,bundle:input.bundle,learningPolicy};
  const market = evaluate(config);
  if (market.learningPolicy !== learningPolicy.version || !market.priceFresh ||
      market.dataAt !== Date.parse(input.bundle.spots.spot_price_as_of) ||
      market.price !== input.bundle.spots.xaus || !Number.isSafeInteger(market.analysisBarAt) ||
      now-market.analysisBarAt>1200000 || market.analysisBarAt>now) throw Error('unverified market');
  const selection = selector.evaluate({market,bundle:input.bundle,products:input.products,quotes:input.quotes},now);
  const monitoring = {};
  const byTrade = new Map();
  for (const [profile,trade] of Object.entries(input.trades)) {
    const key = JSON.stringify(trade);
    if (!byTrade.has(key)) byTrade.set(key,evaluate({...config,trade}));
    monitoring[profile] = byTrade.get(key);
  }
  let warningSelection;
  let reviewMarket;
  // On the external research executor only. Python independently validates
  // the displayed warning's own paper plan and the product/KO evidence.
  if (input.earlyWarningReview === true && !process.env.RENDER && !process.env.RENDER_SERVICE_ID) {
    // The shared evaluator retains its productive output contract. Normal
    // confirmation time is derived only in this research adapter and only
    // from the exact triggering closed 5m bar. Accelerated mode must already
    // carry its distinct source timestamp.
    reviewMarket = {...market};
    if (!Number.isSafeInteger(reviewMarket.confirmationAt) &&
        reviewMarket.entryTiming === 'five-minute-confirmation' &&
        Number.isSafeInteger(reviewMarket.analysisBarAt)) {
      reviewMarket.confirmationAt = reviewMarket.analysisBarAt + 300000;
    }
    const w = reviewMarket.earlyWarning || {};
    const plan = reviewMarket.warningPaperPlan;
    if (w.available === true && ['active','watch'].includes(w.state) &&
        w.comparisonOnly === true && w.affectsApproval === false &&
        w.extensionRisk !== true && ['LONG','SHORT'].includes(w.direction) &&
        Number.isSafeInteger(w.signalBarAt) && now < w.expiresAt &&
        plan?.kind === 'candidate' && plan.direction === w.direction && plan.unit === 'USD/oz') {
      try {
        const warningMarket = {...reviewMarket,direction:w.direction,plan,analysisBarAt:w.signalBarAt};
        warningSelection = selector.evaluate({market:warningMarket,bundle:input.bundle,
          products:input.products,quotes:input.quotes},now);
      } catch (_) { warningSelection = {choices:[]}; }
    }
  }
  process.stdout.write(JSON.stringify({market,selection,monitoring,learningPolicy,warningSelection,reviewMarket}));
})().catch(e => {console.error(e.message);process.exitCode=1;});

