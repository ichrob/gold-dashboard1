# Model-price-only campaign, eight original signal profiles

Owner authorized a separate virtual intrinsic-price replacement on 10 December
2026. No broker orders, original quote authorizations, old account restarts,
or Render execution. Enable only via matching explicit CLASSIC_MODEL_MODE=1
in the existing source-state dispatcher and existing Classic writer. The
original private quote route is refused in model mode. Use the existing
ClassicLedger SQLite class at the separate name classic-model-price-20261210.
Do not reuse the old account object or add another scheduler.

The model projection uses the original private market compute, original
policy version and profile-specific account_market/entry_block_reason,
original 65% exposure and 3% day loss gate, duration and Bob stop management.
The synthetic product selection differs from original exchange-quote
selection: it uses verified current-day EUR XAU/USD terms (contract clock v2,
including the explicit validity deadline), conservative KO buffers, no
model leverage above 10x, and ranks by largest positive KO buffer.
Simulated entry and exit use intrinsic EUR plus/minus an **assumed** 0.5%
half-spread, the existing example fee EUR 1 per side and 0.05% slippage.
The mark, spreads and returns are model-only, not observed bid/ask or actual
executable prices. Position sizes reserve both sales fees and additionally
cap modeled stop losses at the remaining daily allowance. No new entries
on a missing signal, stale term, spot or FX; unknown KO crossings/gaps remain
unresolved rather than claiming an actual issuer event, zero recovery or fill.

Source-state retains the deployed contract clock v2 issuer validator.
The eight virtual profiles share the most recent complete authenticated DEGIRO
membership until a newer complete original import arrives. Membership has no
calendar rollover, but does not carry quote, KO or issuer-term freshness.
Partial or targeted rereads cannot replace a wider verified original list.
Apply model-owner-list-index.sql once to the existing source-state D1 before
activating the updated modules. Do not create a second writer or cron. The narrow read route
requires the existing private token. Fresh terms are acquired at most 3
times per date per persistent ledger, with >=10 minute spacing; one
successful current list is reused until a new revision/day. No extra list
imports, no provider credential, no public route. Original FX is read from
the existing BiQuote EUR/USD source; both original clocks must be <=60s
old and at most 15 seconds apart. No synthetic timestamp, no stale fallback.

The singleton SQLite state and receipt are committed atomically against the
previous minute/hash. A same-minute retry is a receipt readback, not a new
model evaluation. Events and input digests are stored separately.
Natural live receipts are model-checked/model-duplicate, never original
quote bookings. A neutral market is a full evaluated cycle, not a trade.
A waiting-* result is NOT a successful evaluated cycle.

Local tests:
- build_cloudflare_model.py then test_model_price_plan.py (7 cases)
- test_model_price_ledger.mjs with Miniflare and isolated planner: three
  synthetic 8-account receipts, duplicate rejection, persistent restart,
  exact previous hash, one terms refresh; no original quote route
- existing classic schedule/dispatcher and worker entry integration.
A local fixture is not actual live evidence. Obtain three natural consecutive
8/8 receipts and verify actual provider utilization after rollout. Never
treat synthetic performance as true product profits.
