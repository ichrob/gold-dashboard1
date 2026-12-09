# AURUM external research – v1 shadow only

Owner case #2583, shared history #2580, existing external research owner #2310. Never run on Render (including CI jobs that call or deploy Render), never use Render as input/storage/fallback, no Aiven, no paid capacity, no broker/real orders. Main and deployed services remain unchanged.

## Reproducible local/external tests

From a verified checkout of this isolated branch on an approved non-Render host with Node.js, run `node research/aurum_shadow.test.mjs` and `node research/aurum_stream.test.mjs`. Both are synthetic fixtures, no network, no accounts or external data. `sessionRecords` builds compact per-hour examples from bounded contiguous single-source XAU/USD 1m closed OHLC segments. `evaluate` compares up to 48 distinct UTC days, seven return horizons and 52 paired alternatives including no-trade, with conservative ambiguous-bar stop ordering and stressed round-trip costs. `evaluateStream` validates every chronological record and retains at most 48 candidates rather than loading five years at once. Records must carry actual observed availability times (closed bar time through following minute), strict source identity and matured outcome time before decision. Missing archive observation times cannot be manufactured; a separate explicit modeled historical-timing study is required if needed. Do not mix those with observed revision tests. The forecast's `action` remains WAIT; `shadowAction` is unvalidated research output only. Quantiles and neighbor fractions are empirical analog estimates, not calibrated probabilities. Score is a heuristic, not a confidence interval.

## Remaining gates (not implemented/accepted)

- Verified original five-year common history/calendar and data-use permission, archive revisions and exact SHA-256 manifest adapter with external compressed, bounded readback. Source validation and external capacity/CPU/quota proof before executing real research. No silent truncation when bounds are exceeded, no invented gaps/availability.
- Add aligned FX/yield/silver/futures/news reaction fingerprint; independently validate every input and historical as-of availability; distinguish absent data from zero. Improve movement stage and probability calibration. Explicit counterfactual forecast invalidation and conservative dynamic exit/hold comparison for existing virtual positions, without loosening hard stop.
- Same-data, same-cost, same-risk frozen walk-forward + untouched holdout against #2580 baseline; realistic gaps, slippage, KO/product quote evidence separated from spot proxies. Out-of-sample robustness and matched shadow sessions. Independent review and exact-head tests on verified external execution environment; no deployment until all gates pass.
- Only then controlled external-only research runtime, compact immutable checkpoints and direct authenticated Bob Handy display. No new Render traffic or changes to running accounts; no claim of product performance or profitability until actual evidence.

The JS function bodies used to generate the two initial modules passed 20 + 6 synthetic assertions in a separate isolated JS environment. This is not exact-checkout Node CI, a benchmark, archive acceptance or a deployment. The streaming wrapper integration and actual IO adapter still require external tests. No PR or main merge yet; [skip ci] commits prevent incidental push CI; do not trigger workflows without verifying they never touch Render.

## Shared history adapter (external-only)

`research/aurum_history.mjs` reads the exact shared #2580/#2581 gzip JSONL candle/calendar files, verifies both compressed SHA-256 digests before/after a complete read and checks each minute against the independently supplied calendar. A bounded 363-bar rolling window yields the same hourly analog records as the original whole contiguous session, without a second history copy or arbitrary session cuts. Training labels mature strictly before the requested decision. Local execution refuses Render environment markers. The adapter expects `status=matches_supplied_calendar`, hashes, source, start/endExclusive, bars, and independently established `rightsVerified`, `independentCalendarVerified`, `availabilityVerified` acceptance; synthetic fixtures explicitly use `SYNTHETIC_TEST`. All source rows must carry original `availableAt` within the original causal timing gate. Current HistData normalization in #2581 contains no observed availability time; it must remain blocked for this observed-revision AURUM study, not receive manufactured timestamps. Passing hashes and calendar agreement alone do not establish data rights or availability provenance. An externally approved manifest remains a separate gate.

Reproduce with `node research/aurum_history.test.mjs`: synthetic files only, no network, no Render, no broker, no permanent history copy. The complete stream must be consumed and the post-read hashes must pass before accepting any result; a yielded intermediate analog record is not an acceptance proof. There is still no real shared-history acceptance or confirmed free external execution budget.


## Isolated dynamic exit and reaction pilots (07.12.2026)

- `node research/aurum_exit.test.mjs`: paired virtual position outcomes with the identical observed review snapshot, original fixed bracket, adverse per-side slippage and fees. EXIT_NOW is executed at the earliest modeled safe open, not the already observed close; the existing stop/target remains effective until then. HOLD_FIXED, HOLD_TRAIL and HOLD_INVALIDATE are separate predeclared arms. Tighten after favorable observed closes only; stop cannot loosen. Forecast invalidation is an experimental giveback/reversal or stalled/adverse rule, not a validated learned exit. Gap stops and ambiguous stop/target bars are conservative. The paired descriptive summary requires at least 20 distinct UTC days selected before outcomes are known. Time-close and spot fills are proxies, not broker executions. The module does not yet predict the live value of holding; that requires a causally selected analog population and independent out-of-sample calibration.
- `node research/aurum_reaction.test.mjs`: synchronized observed closes for 5/15/30-minute changes in gold, dollar index, US yield, silver and a specific futures contract. Exact minute alignment and observed availability, consistent identities/units, no futures roll within a window, no silent imputation. A bounded ridge fit on 30–365 distinct past UTC days at the same UTC minute estimates the conditional gold move and a descriptive residual, with explicit extrapolation and no assumed sign. Yield percentage-point moves convert to basis points. News is not included. Independent source-rights/availability and identity acceptance, realistic trading-session alignment and future predictive-value testing remain mandatory. Residual is not a calibrated probability. The fingerprint is not yet integrated into the analog learner.

The 21 + 21 synthetic assertions in the JS environment that generated the new modules passed; repository source and test file contents were read back byte-for-byte. Exact-checkout Node tests of these new modules and independent code review remain required. Earlier 37 assertions were separately reported as executed Node tests in #2583. No Render API/network/DB call, deployment or branch merge; no new cron or change to live positions/accounts. The existing research owner handles common history and external capacity. No efficacy, availability or production claims from synthetic evidence.


## Frozen calibration and holdout diagnostics (07.12.2026)

`node research/aurum_calibration.test.mjs` checks a seven-horizon calibration layer using separately time-ordered, one-per-UTC-day forecast and observed-label receipts. Fixed calibration/holdout boundaries and model/protocol/source identity, canonical SHA-256 of forecast and label projections, no overlapping or unmatured labels, minimum 30 calibration and 30 holdout days; five fixed probability bins (minimum 10 days per bin; otherwise null), finite-sample residual quantile expansion for nominal 80% interval, paired raw/calibrated Brier on the identical supported rows, interval coverage and width on all accepted rows. The holdout does not update calibration. Receipt hashes check integrity only, not authenticity or actual pre-outcome issuance; independent immutable receipt timestamps, original source rights and availability, an independently frozen sampling policy and untouched holdout are prerequisites. Empirical interval calibration is not a guarantee for nonstationary/dependent market data. No trade selection, account changes or production eligibility. No real history or actual holdout assessed.

Exact files at prior branch head d451dee9 were downloaded and checked against all 11 Git blob hashes; all five prior Node test modules passed (79 assertions). The additional calibration module had 30 synthetic Node assertions; total 109, no CI/production claim. The #2580 development pilot uses a CFD-Bid archive without original observed availability; it is not causal AURUM Spot history. Do not fabricate timestamps or duplicate that archive. No Render/DB/network access from these local tests.


## Paired reaction-conditioned analogs (07.12.2026)

`node research/aurum_joint.test.mjs` tests the bounded two-arm model: both arms use the same verified eligible spot/factor observations, fixed distinct-day and distance gates, maximum 48 neighbors per arm; one arm spot distance only, second arm 75% spot / 25% reaction squared distance. A missing reaction is excluded from both arms, not imputed; a conflicting digest/source/time fails closed. Futures contract must agree throughout the receipt's fit history and with the current receipt for candidate eligibility. Reaction receipts are built from the existing observed factor fit, identical aligned gold close movements and canonical hashes of original 61-bar spot revision, source identities, factor snapshot, prior-fit history, protocol and model. Receipt time must be independently established and pre-outcome; hashes alone do not authenticate upstream provenance, and historical spot revision hashes must come from the shared verified archive. No separate historical data copy. Comparison is descriptive: no performance claim, probabilities uncalibrated unless independently passed through the separate calibration/holdout gate, no trade execution. Exact original source/availability and untouched out-of-sample paired forecasts remain mandatory. Existing baseline scoring was factored without changing its prior behavior; all seven exact local Node modules passed 134 synthetic assertions, of which 25 are the new joint tests. No new CI, data acquisition, deployment or handoff claims.


## Fixed-clock frozen paired walk-forward (07.12.2026)

`node research/aurum_walkforward.test.mjs` executes a one-pass development and frozen-holdout runner. The shared verified history stream can optionally emit the identical training record and only its original 61-bar causal prefix (no duplicate archive). An independently supplied fixed UTC hourly decision schedule is hashed, with explicit expected, observed, paired, missing, invalid, missing reaction and insufficient-neighbor counts. At most 365 prior daily fixed-clock candidates per forecast, matured labels strictly earlier than decision, and pre-holdout training frozen at split; no holdout example ever updates it. Both spot and joint reaction arms use the identical eligible pool; their predictions never receive current outcomes. Seven-horizon Brier, median absolute error, empirical interval coverage/width, paired spot-proxy net/stressed outcomes and win fraction; NO_TRADE for nonpositive score. Fixed-clock daily subexperiment is intentionally separate from the all-hour baseline; summed basis points are descriptive, not compounded capital returns or an executable product result. No test-driven selection, real holdout or production eligibility. The independent calendar/source-rights/observed availability, receipt timestamp authentication and frozen protocol remain prerequisites. 25 new walk-forward and 2 additional shared-reader tests, all eight modules 161 synthetic assertions locally. The actual history stream and factor receipts must be joined with authenticated source evidence before use. No deployment, order, account or provider storage change.


## Causal paired position-exit analog (07.12.2026)

`node research/aurum_exit_analog.test.mjs` adds a bounded descriptive forecast of the four frozen virtual exit policies. Build an observation solely from the closed, original spot window available at review; original hard bracket must still be open. Seven risk-normalized observed position features, same direction/hold/cost/slippage, prior matured cases strictly before review, max 48 distinct days, at least 20, fixed distance threshold. History labels generated only by the original four-policy replay; parity of common snapshot required. Canonical original input/receipt and label-digest binds outcome to observation, no fabricated real issuance. Returns deltas vs EXIT_NOW, empirical p10/median/p90, paired better-than-exit fraction and conservative score; nonpositive score defaults only to hypothetical EXIT_NOW. Actual action always WAIT, no live position management. True product quotes, independently observed receipt timestamps, fixed selection/holdout and real interval calibration remain mandatory. 27 new synthetic assertions, nine exact local Node modules total 188. No runtime/deployment/Render access or actual performance claim.


## Frozen paired exit walk-forward (07.12.2026)

`node research/aurum_exit_walkforward.test.mjs` evaluates the unchanged four-policy exit analog on a fixed independently supplied UTC review schedule. Chronologically valid, matured prior labels only, rolling at most 365 previous daily candidates; freeze at holdout boundary, no holdout feedback. Missing observations, source-bound position-not-open and insufficient warmup, insufficient analogs and invalid cases are separate; the current outcome never enters selection. On identical paired spot-proxy cases report selected policy counts, baseline EXIT_NOW vs chosen cumulative spot-bps, mean paired delta, better/worse fraction and delta profit factor when defined. No capital returns, product execution, real exit, or calibrated performance claim. Hash of schedule/receipts checks integrity, not external authenticity. Actual original positions/quotes, independent release protocol and untouched holdout remain required. The other owner's separate modeled-time CFD development experiment at ff04f7f9 is preserved; exact two new CFD files read back and 18 synthetic assertions also passed, not actual history/Spot availability. 20 new exit walk-forward assertions, all eleven local modules 226 synthetic assertions. No runtime or deployment.


## Offline display receipt contract (07.12.2026)

`node research/aurum_display_receipt.test.mjs` verifies a bounded signed immutable external shadow projection (seven horizons, SHA-256 payload and model/protocol/source/independent-acceptance bindings, pinned RSA public identity, 120 s maximum validity). No HTTP or UI integration, no installed signer or trusted production key; the test key and acceptance are generated locally solely for synthetic checks. No arbitrary URL/metadata, no production action (WAIT only); mismatched, stale, future, synthetic, proxy, Render-derived, noncanonical or unaccepted receipts are unavailable. Even an authenticated receipt is explicitly uncalibrated research preview, never evidence of data rights, runtime capacity, market truth or predictive efficacy. Actual phase 7 direct external Bob Handy display remains gated on independently accepted observed sources, walk-forward/holdout, natural shadow and confirmed free execution, and a separately verified device integration; no deployment or new scheduler here.

All twelve Node test files passed locally (384 synthetic assertions, including 158 display receipt assertions), on the previously read back module set plus these two files. No Render request, account change, historical holdout exposure, provider CPU measurement or production acceptance.

## Existing observed-revision archive, read-only candidate (09.12.2026)

`aurum_r2_observed_window.mjs` bridges the existing native candle archive
without new D1 queries, storage, scheduler or Render calls. It accepts a bounded
read-only loader of the already SHA-named gzip objects, checks page and
original-row digests, every cursor link and the first observed revision for
each minute at a fixed historical cutoff. Only 61–120 contiguous, closed
BiQuote/MT5 reference bars with original stored observation times within one
minute after bar close are projected. A missing, late, estimated, mixed-source
or conflicting first revision is blocked, never filled or re-dated. The
stored `d1_first_seen_ms` is a collector receipt clock, not the provider's
publication time. The adapter does not query D1; this field name merely retains
the existing archive provenance.

Actual bounded independent read through the Cloudflare R2 API, 09.12.2026:
seven existing compressed pages (288 original rows) were downloaded to a
private temporary working area and revalidated locally. The contiguous
61-minute input window (18:46–19:46 Europe/Zurich, inclusive; fixed historical
cutoff 19:48 Zurich) passed all original timing/identity/OHLC checks and the
existing AURUM `validateSession` contract. Original page/row hashes and
backward cursor continuity were checked; no prices, raw archive data or
private credentials were added to the repository. Archive first-seen origin
01.12.2026. Five synthetic negative/positive regression tests also passed.
This is a real observed-revision **source-candidate** receipt, not a live
forecast, historical vintage, executable product price, or calibrated model.

Official provider terms dated 30.09.2026:
https://api.biquote.io/terms.html and https://api.biquote.io/docs/ .
The provider permits use in private research pipelines, own-product
storage and derived analyses at no charge within its limits, prohibits raw
feed redistribution and disclaims guaranteed tradeable prices. The provider
also states that upstream third-party rights can apply. Preserve that
limitation and the original broker reference identity; it is not independent
confirmation of genuine Spot or all underlying rights. The calendar API is a
possible *prospective* source of macro release/forecast observations, but
historical actual/forecast fields alone do not establish their first receipt
time. Do not create historical surprise times from them.

The R2 archive arrives asynchronously and cannot serve as a real-time
AURUM issuance path. The sample is strictly retrospective at a fixed cutoff;
sourceRightsVerified=false, spotSourceVerified=false,
liveForecastVerified=false and productionEligible=false remain mandatory.
The original Spot-vs-broker-reference distinction, independently accepted
factors, mature comparison days, frozen holdout, calibration, actual provider
resource receipts and natural prospective shadow forecasts remain separate
gates. No new forecasts/orders, accounts, provider writes or scheduler.

## Original delayed exchange pre-trade coverage pilot (09.12.2026)

`node --test research/aurum_mifir_delayed_spread.test.mjs` exercises a bounded
private-research reader for the official Boerse Stuttgart XSTU delayed MiFIR
pre-trade index:
https://www.boerse-stuttgart.de/de-de/fuer-geschaeftspartner/reports/mifir-ii-delayed-data/xstu-pre-trade/ .
The reader verifies the exact compressed SHA-256, strict file minute and two
observed row schemas, original transaction clocks, receipt time at least 15
minutes later, matching private list identities and same-original-row positive
EUR bid/ask/size pairs. It never merges bid and ask from different rows.
Equal-clock conflicting latest pairs are removed. An absent instrument is
reported as missing coverage, never as a zero spread. A delayed pair is neither
a fresh executable issuer quote nor an actual historical fill.

Actual private, manual, single-file pilot (no scheduled ingestion):
- Source file: XSTU-pretrade-20261209T1846.json.gz (19:46 CET).
- Read completed at 20:48:15 CET; compressed digest
  5d2673f6d082230f5caf06ff98df3223e7ff1d951ff271ed67a3986977c76204.
- 2,657,533 compressed bytes; 25,814,640 decompressed bytes; 108,622 original
  rows and 107,233 positive paired price/size rows.
- Both observed schemas validated (107,993 TransactionTime rows and
  629 TransactionTimestamp rows). None of the ten private list identities
  matched this particular minute; the receipt explicitly returned
  no_matching_product_observations, zero spread candidates.
- Five isolated positive/negative Node tests passed. No raw file, original
  ISINs, prices or credentials are included in Git or forwarded to another service.

This is a negative coverage measurement of one actual delayed file, not proof
that the venue has no suitable instruments across all minutes or segments.
The public delayed file service is distinct from the exchange's real-time
website; existing usage restrictions and third-party rights remain applicable.
No unattended scraping of the real-time site, assumed source rights, or
redistribution of original market data. This pilot does not establish full
product costs: spreads alone omit fees, slippage, financing, tracking and
actual fill evidence. It cannot replace the Classic production entry source,
and it provides no actual matched product-cost observations for AURUM yet.
The immutable receipt is explicitly privateResearchOnly, sourceRightsVerified=false,
liveQuoteVerified=false, fullProductCostsVerified=false, holdoutEligible=false,
productionEligible=false, realOrders=false, action=WAIT. No production runtime
or booking, no new cron and no Render/DB load.

## Actual official daily Treasury development archive (09.12.2026)

A bounded one-time official original read is now available for the previously
implemented Treasury source contract. The official archive link is the
1990–2024 CSV on the Treasury landing page:
https://home.treasury.gov/interest-rates-data-csv-archive/ .
Data.gov identifies this daily series as public/CC0-1.0:
https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates .
This is an actual **current archive snapshot**; it is not an independently
accepted historical vintage.

- Actual local file receipt clock: 09.12.2026, 20:56:33.975 Europe/Zurich
  (local file mtime, not an original economic release/first-seen time).
- 555,456 bytes, raw SHA-256
  258a594eb64e9d21d9e8574b0b8580b0a5230dce56bb284ec6aa49a9a260897f.
- 8,757 unique, strictly descending dated original rows, 1990-01-02 to
  2024-12-31, 14 exact fields. One historical 10Y field is explicitly absent
  (2010-10-11); no replacement or imputation.
- The 2024-only development projection has 250 unique 10Y rows,
  2024-01-02 through 2024-12-31, exact integer basis points. Two separate local
  implementations (Python decimal/CSV and Node bounded projection) produced
  the same canonical SHA-256
  5ffa84dae9929b8c796eb2e5e1294ada73a3288df42164cf3db4c32bf17c16d0.
  No 2025/26 values were read. Only the aggregate unsigned receipt, not the
  original or projected numeric series, is retained in Git:
  `research/evidence/aurum_treasury_2024_unsigned_archive_receipt.json`.

`node --test research/aurum_treasury_archive_projection.test.mjs` passes four
bounded schema/clock/holdout/number integrity tests. The unchanged source
contract also passes its 26 synthetic assertions. The new reader can project
the exact original to the existing source receipt contract, but never signs
its own source acceptance. Independently accepted rights metadata,
holdout plan, witness signature, actual historical timing and calendar
remain mandatory. This candidate provides no observed as-of minute, no
intraday factor, no calibrated forecast and no positive efficacy. WAIT,
holdout unopened, no provider/Render/DB load, no second permanent archive
and no orders.

## Original 2024 FOMC archive — linked PDF and on-page statement (09.12.2026)

The eight official FOMC statements were obtained directly from the Board's
[2024 archive](https://www.federalreserve.gov/newsevents/pressreleases/2024-press-fomc.htm).
Each exact official HTML page exposes a linked PDF. The actual eight PDFs
were downloaded on 09 Dec 2026 between 22:50:55 and 22:51:52 UTC, with
actual SHA-256 and lengths; together 1,314,386 original PDF bytes.
The official [rights notice](https://www.federalreserve.gov/disclaimer.htm)
generally allows reuse of the Board's own public-domain information;
the private research/rights-witness acceptance remains separate.
No PDF seals, logos, raw documents or rendered statement text are committed.
The exact original files are retained in a private audit archive
(archive SHA256 9afe32dd33cb9fd8d69bd8aff652d882be0852de236e39baf4efc4bac68a4028).

`aurum_fomc_archive_projection.py` verifies the frozen eight-day calendar,
per-file original byte sizes and hashes, on-page title/date/release time,
the matching date and time printed in the PDF, and all normalized wording
and numeric text of the statement on PDF pages 1–2. It removes only observed
PDF pagination and attachment/contact boundaries, and normalizes layout
whitespace and typography. HTML is a saved rendered-text projection, **not**
raw HTTP response bytes. The local receipt does not substitute PDF bytes for
the existing HTML manifest or impersonate its independent RSA witness.

Actual extraction using Poppler pdftotext 25.03.0: **8/8 complete
statement bodies identical**, with the official 2:00 p.m. EST/EDT release
times (19:00/18:00 UTC). Independently coded local Node layout-mode
extraction and digest reconstruction reproduced all eight normalized body
hashes and the entire unsigned receipt hash. Re-running the Python
projection also returned byte-identical receipt JSON. The nine focused
synthetic regression tests passed; wrong dates, content/numbers, bytes,
URL, symlinks, future observations, duplicate/missing days and Render
execution are rejected. Reproduction:
`python -m unittest aurum_fomc_archive_projection_test` from research;
`python aurum_fomc_archive_projection.py <private-original-directory>`;
`node aurum_fomc_archive_layout_crosscheck.mjs <private-original-directory> evidence/aurum_fomc_2024_unsigned_linked_pdf_receipt.json`.

[Unsigned redacted receipt](evidence/aurum_fomc_2024_unsigned_linked_pdf_receipt.json),
payload SHA-256
`068c6972bb64afed63e2c3ffd33aae621c132a6914856d225f892eea20d75b80`.
Today's download/observation times are not 2024 receipt/vintage timestamps.
Both technical checks were local, not an independent reviewer. No source
acceptance flags, signature, intraday factor, historical receipt, model
performance, calibration, source-usage witness, production, order or
holdout acceptance is asserted. AURUM remains WAIT; all 2025/26 holdout
data untouched, no Render/D1/Aiven/new scheduler or provider computation.
The earlier 0/7 improvement finding and all independent acceptance gates
remain unchanged.
