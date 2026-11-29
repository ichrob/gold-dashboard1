# Bob — independent gold intraday research

Research only, no orders, no live policy changes, no existing account changes.
Owner: independent research integration. This draft is not a production deployment.

## Prototype
Call `gold_intraday_research.research(raw)` on at most 30,000 ordered closed
original XAU/USD minute bars with source and instrument metadata. Minimum 2,400
bars; first two thirds discovery, final third untouched descriptive holdout.
Costs are assumed reference basis points, not issuer quotes. No profitable
strategy claim; no automatic ranking or promotion. No new worker or storage.
Fixed one-factor hypotheses, non-overlapping positions per variant, stop-first
intrabar convention, gap rejection, UTC hour and market regime attribution.
The deterministic random control is preliminary, not exposure-matched.
No-trade control returns zero. Closed-equity drawdown excludes open risk.

## Acceptance checklist before completion
- [ ] Verify tests and full CI on exact candidate SHA; independently audit
  intrabar bounds, trailing and partial exits, MFE/MAE and cost assumptions.
- [ ] Integrate bounded existing original 1m/5m/15m/30m/1h data adapter and
  causal indicator comparison (EMA, MACD, ADX, Bollinger, ATR, market structure,
  volatility, confirmation, early/late entry, ablation and matched controls).
- [ ] Record rejected opportunities prospectively, pair identical timestamps
  and compare realizable counterfactual outcomes with matched exposure and cost.
- [ ] Add point-in-time macro news releases and cross-asset gold/USD index,
  yields, real yields and silver inputs with release timestamps and stale-data
  checks. Unknown data is unavailable, never fabricated.
- [ ] Add observed issuer bid/ask, product terms, KO barrier path, FX,
  financing, fees, execution delays, quote gaps and availability. Separate
  spot proxy from actual paper-product result. Compare leverage 5/10/15/20/30/40/50
  at identical simulated risk; include full-loss KO and stop slippage. Never
  use estimated execution as verified net EUR/CHF returns.
- [ ] Add purged rolling walk-forward, frozen forward shadow cohorts, day-block
  Monte Carlo, stressed costs and gaps, parameter robustness, exposure-matched
  random control and multiplicity-aware uncertainty; pre-register discovery
  selection and keep final holdout inaccessible until protocol frozen.
- [ ] Report net returns, expectancy, hit rate, profit factor, marked and closed
  drawdown, exposure, gain capture, KO counts, unknown outcomes, missed
  opportunities and sample sizes by strategy, market phase, side, time and costs.
- [ ] Add read-only mobile research dashboard with evidence status, comparison
  and persistent bounded summaries, no automatic changes to trading policy.
- [ ] Run prospective evidence using existing research service and bounded
  storage, no extra paid infrastructure, no overlapping watchdog. No raw
  data deletion as a consequence of research.
- [ ] Verify exact deployed build and first naturally calculated report.
  Findings must include uncertainty and insufficient-evidence status, not
  declare winners on small samples or on an optimized holdout.

Current implementation is a stand-alone spot-model prototype with synthetic unit
fixtures; it is not the complete research platform or a product simulator.

## Validation extension
`gold_research_validation.validate(raw)` is now implemented separately from
the exploratory matrix. Up to six disjoint 1,200-minute-bar test slices follow
2,400-minute-bar rolling training slices, with a 60-bar separation. Only
predeclared six strategies are eligible; a candidate must have at least 20
training trades and positive assumed-cost returns under both standard and
stress costs. Otherwise no-trade is selected. The selected strategy is compared
with a fixed trend reference. These thresholds are initial research assumptions,
not evidence of profitability. No selection uses the corresponding test slice.
UTC-day block bootstrap resamples three consecutive observed days, including
zero-trade days, for 500 seeded paths. At least 20 days and 30 trades are needed;
otherwise bootstrap reports insufficient evidence. It estimates descriptive
closed-equity sensitivity, not a guaranteed loss bound. The current bounded
minute input may be too short for these minimums. Prospective persistence,
multiple-testing-aware inference, matched controls, marked drawdown and
observed-product validation are still open. Synthetic regression tests were
added; CI must be checked on the final head before publication.

## Product research extension
`gold_product_research.proxy_grid` compares the seven predeclared idealized
leverages 5/10/15/20/30/40/50 using identical full-loss capital budgets, including
assumed round-trip costs. The research defaults are 1,000 account-currency
units and 1% full-loss budget, not a live sizing recommendation. It uses
minute OHLC and a synthetic barrier at entry +/- entry/leverage; any touch
has zero recovery under this model. It never assigns real ISINs to proxies.
`quote_replay` accepts a fixed externally verified product barrier and
point-in-time bid/ask and FX bid/ask at every minute boundary. Entry uses ask,
exit uses bid; whole-unit paper size and explicitly supplied fees are included.
It rejects gaps, changes in terms or sources, stale/misaligned FX and missing
metadata. Any detected reference barrier touch leaves actual settlement
unknown and reports a separate zero-recovery stress value. Real issuers may
observe different underlying quotes or hours, and a product can stop quoting
after a KO; missing quote coverage is unknown, not a profitable outcome.
Even a complete replay has no verified fill, liquidity, or complete barrier
monitoring. Product-net validation remains false. The adapter must establish
the exact product terms, observation venue and times, lifecycle, financing,
currency conversions, fee schedule, and availability before product-level
results can be considered evidence. Constant terms are assumed within each
short research window. No market order, real product selection or live risk
policy is changed. Six additional synthetic test methods cover the model and
fail-closed data checks. Integration with strategy entry/exit windows, observed
product data, paired sample coverage and dashboard are still required.

The paired-window helper compares all seven leverages on the identical
non-overlapping predeclared windows and returns net model sums, mean result,
wins/losses, KO touches, worst net and unknown coverage. The sums are additive
fixed-budget comparisons, not compounded accounts. Window provenance is the
caller's responsibility. Two additional regression methods test shared
coverage and overlap rejection. No claim that an optimal leverage is known.

## Paired opportunity and context extensions
`gold_opportunity_research.audit` uses predeclared, nonoverlapping windows
on the final chronological third. The raw strategy opportunity is held
constant and four policies compare EMA stretch (2.5 ATR), EMA trend
confirmation, both or neither. Both cost scenarios report accepted/rejected
known and unknown cases, missed positive net cases and avoided negative net
cases. Sums are additive proxy returns, not a portfolio. The random direction
control shares candidate windows but is not matched on realized exposure or
direction mix. This is not a replay of production rejection logs.
`gold_context_research.study` accepts original DXY, US10Y, US10Y_REAL,
XAG/USD observations with availability timestamps and original CPI, NFP,
FOMC, PCE and GDP release timestamps. No future or revised information,
stale inputs are unknown. It compares aligned/opposed/flat/unknown context
and observed post-release cohorts, without interpreting absent release
evidence as a complete event calendar. The directional relations are
predeclared hypotheses; results are descriptive and do not establish causal
or predictive advantage. No external feeds are wired, no real events
invented, no actual indicator or news performance results. Seven synthetic
test methods cover accounting, publication-time boundaries, gaps and missing
or invalid evidence. Remaining: prospective paired decision log adapter,
complete calendar and cross-asset sources, multi-timeframe indicator
ablation, integration, bounded persistence, UI and full CI.

## Unified research center and existing evidence adapter
`gold_research_center.run` combines the strategy matrix, rolling validation,
day-block bootstrap, rejected-opportunity audit, common-window leverage proxy
and context cohorts into one deterministic JSON summary capped at 64 KiB.
SHA-256 hashes identify exact supplied inputs. Rule-review suggestions are
descriptive and use predeclared sample/advantage checks, never live promotion.
The in-memory adapter deliberately returns insufficient data because the
existing source-isolated minute checkpoint is capped at 2,000 rows.

`gold_research_archive.report` is an explicit read-only adapter to the existing
bob_candle_evidence table. A dedicated idle psycopg connection and aware
archive cutoff are required. The single indexed query is capped at 8,401
revision rows (8,400 usable maximum), uses 1.5s statement and 200ms lock
timeouts, reads only xaus/1m, and excludes ambiguous revisions and any
truncated boundary clock. It does not claim historical availability from
archive insertion timestamps. Actual production coverage, latency and
memory consumption remain to be measured. Seven synthetic regression
methods were added for combined reports and the archive adapter.
The previous 3cce0855 revision passed full Bob CI (run 45527919950).
New head needs its own full CI.

No existing hourly report or replay contract is modified: that contract
requires deterministic equality using the archived hourly inputs and source
files. Appending this new minute report there without versioned replay
support would invalidate independent reproduction. Separate bounded durable
report persistence, scheduling on the existing process, forward-cohort
state, evidence retention, multi-timeframe ablation, mobile display and
live verification remain open. No production database query or write
has been executed by this change.

## Daily persistence and scheduling
The preceding revision 155e09e4 passed Bob CI (run 45557097308).
`gold_research_daily` adds a separate append-only daily summary table, one
record per Zurich weekday and research version, maximum 64 KiB report.
Existing hourly reports, original candles, simulation accounts and archives
are untouched. The existing push audit loop calls the research tick, with
no additional thread/service. The initial daily window is 20:00–20:59 Zurich;
errors retry at most every 15 minutes within that window. Read connection
is released before CPU evaluation, then a separate short transaction inserts
the compact result. Concurrent processes may calculate twice but the DB key
prevents duplicate writes or replacement. Insufficient data is an explicit
stored result. The input hash is an identity, not a full independent replay
package or proof of source authenticity.
The flag BOB_INTRADAY_RESEARCH_ENABLED=1 is required before startup; otherwise
no table initialization, daily work or report DB read occurs. Existing
authenticated push service POST /intraday-research/read accepts an empty
object and exposes at most the latest report; there is no public write route.
Disabled mode intentionally hides report access while preserving stored rows.
No retention/deletion is authorized. At most one row/day/version; no promise
of bounded lifetime storage. Four regression tests cover disabled mode,
schedule, duplicate prevention, CPU outside DB context and report validation.
Remaining release gates: fresh full CI, resolve any shared-file conflicts
against main, database integration and measured RAM/CPU/latency headroom,
actual source coverage, exact deployed builds, first naturally stored report,
mobile presentation and frozen independent forward learning. Do not activate
the flag until operational evidence supports it. No production settings,
deployment or database writes were changed by this PR.

## Independent forward cohort and mobile presentation
The daily report now carries a frozen candidate, chosen from the last eligible
walk-forward fold, without changing it based on later outcomes. Future Zurich
08:00–19:00 sessions require all original minute clocks plus 200 warmup bars;
missing sessions and skipped weekdays are counted and not backfilled. Candidate
and trend control use standard and stressed assumed costs. After 20 complete
sessions and at least 30 trades per arm, positive additive net advantage under
both costs is a review suggestion only; after 40 attempted weekdays without
adequate evidence, the review ends as insufficient. The initial protocol is
a hypothesis, not a statistically calibrated approval rule; confidence
intervals, marked drawdown and product-level validation remain open.
A dedicated authenticated, mobile-friendly /gold-forschung page is linked
from the learning panel. It fetches only the latest stored research report,
escapes dynamic values, and never runs a simulation from a browser request.
Native Android navigation and live rendering remain to be confirmed.
No production activation was performed. The flag is still off by default.

## Source correction and indicator comparison (25 November 2026)
Commit 19650354 passed Bob CI, CodeQL, risk, paper simulator and repair
checks (CI 45558885180). Private source diagnostics at 06:26 UTC showed
observed freshness during active monitored hours over seven completed days:
xaus/1m 0%, biquote/1m 99.64%. These are observed freshness ratios, not
provider uptime. Pin research archive to biquote/1m, explicitly broker
XAU/USD reference, not verified spot; no mixing or automatic fallback.
New report and forward protocol versions isolate results. Freeze source
identity; changed or missing source cannot score the future cohort.
Warmup is inside the observed session (08:00–19:00 Zurich, first 200
minutes) rather than requiring off-hours data. No backfill of skipped days.

New indicator study uses fixed MACD, Wilder ADX/DMI, Bollinger and
5/15/30/60-minute trend filters on the same predeclared momentum windows.
Higher frames are research aggregates of complete aligned original
minute bars, not original provider higher-frame candles. Results separate
missing inputs/outcomes and accepted/rejected model returns. No actual
indicator advantage proven. Synthetic tests cover causality, alignment,
gap reset, source pin and accounting. Full CI required on new head.

Render hourly 5-minute measurements around 05:27–06:27 UTC showed
push-service peak 225792000/536870900 bytes, scanner peak
181129220/536870900 bytes, database peak 232923140/268435460 bytes.
These off-hours samples do not prove headroom during research. External
read-only SQL probe was blocked by the production DB network allowlist;
no allowlist or credentials changed. Actual original archive coverage,
database latency and calculation peak remain unverified. At 8400 rows,
20-day bootstrap minimum may be unreachable; do not weaken evidence
criteria or claim Monte Carlo results. Keep daily flag disabled pending
measured workload and actual source coverage. No live release performed.

## Operational coverage probe and RAM admission
A separate opt-in BOB_INTRADAY_RESEARCH_PROBE_ENABLED=1 runs only when daily
research is disabled, once per process on a weekday 20:00–20:59 Zurich,
using the existing audit loop. It reads the bounded original biquote
archive, releases the connection and logs aggregate coverage, longest
contiguous history, complete 08:00–19:00 sessions, ambiguous clocks, read
duration and sampled container RAM. It writes no reports or schema, makes
no market-data request and performs no strategy calculation. Both flags
remain disabled by default; the probe has not run on production.
Before daily work and after the archive read, require known cgroup usage
at most 65% of its limit and at least 160 MiB free. Unknown memory defers
the research. After calculation, observe elapsed time and memory again;
if over 30s or insufficient headroom, do not persist and retry no sooner
than 15 minutes. This is an admission and post-calculation observation,
NOT a hard CPU timeout or peak-memory guarantee. It does not measure
database RAM directly. A sample is not sustained-load approval. Actual
archive coverage, peak resource use, daily calculation duration and
database workload remain deployment gates. Tests cover missing/high RAM,
contiguous and incomplete sessions, no DB access under pressure, and no
calculation during the default probe.
Prior cd73ccfe CI and CodeQL were cancelled; risk, paper and repair checks
passed. Wait for full checks on the final head; do not infer success from
a cancelled or superseded workflow. No production configuration, data,
database networking or orders have been changed.

## Legacy consolidation and retirement
Owner requested review of whether legacy simulations should be consolidated.
The 2026-11-25 07:38 UTC redacted production diagnostic shows 15 regular
profiles (7 completed, 8 running), 5 independent profiles (4 open at sample),
a retired older risk-paper delay study, and additional distinct prospective
and quality studies. Counts are point-in-time, not a complete original
archive. Do not store private account results in this public repository.

The new read-only gold_legacy_research_review.review adapter accepts the
existing redacted diagnostic areas, preserves distinct ledger identities,
closed versus current results and unknown position/outcome evidence, and
produces retirement recommendations only. It is not wired to production,
does not retrieve full histories, and cannot stop anything.

Transition sequence:
1. Preserve final summaries, original inputs, versions, costs, open/unknown
   cases, exclusion reasons and reproducibility evidence for completed tests.
   Completed profiles need no further trading; avoid redundant recomputation
   only after verifying their actual evaluation path.
2. Keep existing live-model and unique prospective EMA/risk-cap/position-size
   cohorts while the new research lab is not active. Historical proxy
   comparisons do not replace their original prospective evidence. Preserve
   quality, latency, source, push and execution validation as separate
   operational tests, centrally displayed but not retired as trading studies.
3. Verify production lab build, coverage and repeatable reports; compare
   equivalent old/new policies on shared clocks, inputs, costs and scope.
   Establish that the new lab actually replaces each old study's purpose.
4. Retire redundant virtual profiles individually after confirmed preservation
   and explicit stop decision: no new entries, drain/reconcile open virtual
   positions, retain unknown outcomes, store final receipt, retain rollback.
   Never fabricate liquidation prices or alter real positions.
5. Centralize research catalog and evaluation, not all live safety systems.
   No original data deletion merely because a compact summary exists;
   archival/retention requires a separate verified preservation decision.
No legacy profiles or settings were changed. Previous fcf75370 checks all
passed (CI 45561273384); this new adapter and three tests require fresh CI.

## Consolidation implementation
The owner agreed to the staged transition. The preceding 6345ad53 revision
passed all five checks (CI 45569798751). The central private research page now
reads a bounded legacy inventory through the existing authenticated report
admission even while the new daily lab is disabled. Fixed code-owned
portfolio tables, one compact UNION of control projections and indexed
open-case existence checks, and the existing independent-paper report in a
savepoint. Missing positions and incomplete controls remain unknown. No full
case history scan or additional background worker. The daily append-only
report includes a dated compact legacy summary when enabled; an unavailable
read is explicitly recorded. A snapshot is not a verified archival backup.
The page separates regular and independent ledger values and shows retirement
recommendations, current open virtual position evidence and study catalog.
Unique EMA, risk-budget and position-size cohorts stay separate; other
study adapters and historical originals remain to be integrated. No
automatic retirement, force settlement, reset, deletion or real-order
action is reachable. Before any individual retirement, verify preserved
original evidence, scope equivalence, production center operation, open
position reconciliation and rollback/receipt. The new changes require fresh
full CI and production read-only validation. No production change performed.

### Private Termux executor

Use the existing daily-report table and a dedicated TLS PostgreSQL login with
SELECT on the research inputs and SELECT/INSERT on the daily report table.
Configure BOB_RESEARCH_DATABASE_URL and the server CA privately on the device.
The DSN must refer to the database containing the original candle evidence.
Aiven is suitable only if those inputs and the authoritative result table are
available there. Do not copy the Render application's general-purpose login.

Configure BOB_RESEARCH_DISPATCH_URL for the private dispatch Worker and
BOB_RESEARCH_DEVICE_TOKEN to match its DEVICE_TOKEN secret. The Worker offers
one dated job with an expiring lease. The handset checks verified closures
before claiming. PostgreSQL enforces the final unique report key on retries.

Run `BOB_INTRADAY_RESEARCH_ENABLED=1 python -m gold_research_external` from
the checkout with psycopg installed. Schedule it every fifteen minutes with
the device scheduler. The program checks Zurich time and confirmed gold
closures before opening a connection. Configure the same verified closures
on the handset as on the service. Confirm a successful run while the display
is off and verify the stored report through Bob. Then set
`BOB_INTRADAY_RESEARCH_EXECUTOR=external` on the service running the audit
loop. Keep BOB_INTRADAY_RESEARCH_ENABLED enabled so existing reports remain
readable. An offline handset delays the next report until a scheduled window.

On a paired Samsung, the alternative to a direct PostgreSQL connection is the
signed HTTPS handoff on the existing push service. Only the public device key
is installed on Render and Cloudflare. The phone reads pages of up to 128
original candles, computes locally and submits a bounded versioned report.
Every query has a fixed source, cutoff, row limit and timeout. The unique
daily report key makes a retry after a lost acknowledgement safe. The
published push endpoint accepts a signed ping even while the market is closed.
