# Classic external single writer

This directory is a **disabled deployment candidate**, not evidence of a
provider rollout.  It creates no account or VM and performs no Apply action.

## Fresh Cloudflare campaign

The eight classic profiles start a separate paper campaign, `classic-cloudflare-20261209`.
The November repeat profiles open with EUR 800, 1,000, 3,000 and 5,000
respectively. Each of the four remaining profiles opens with EUR 1,000.
Opening positions, fees and P&L are zero. Historical accounts are closed to
further booking and remain independently readable in their original storage.

Use a dedicated SQLite Durable Object for this campaign. On the first eligible
market slot the caller supplies the original profile deadlines to
`openClassicCampaign`. All eight controls, case and day tables, and the campaign
record are created in one transaction. Opening an existing campaign returns
its recorded start time. A populated historical database cannot be initialized
as a fresh campaign. `commitClassicSlot` requires the matching campaign ID,
a slot at or after opening, fresh original inputs and the correct predecessor.

`build_cloudflare_selection.py` compiles the original selector and routing to
a static ES module. The local workerd tests run in the existing Bob CI job.
The private classic input reads all six closed BiQuote windows in a single D1 statement.
The ledger reads its open trades with the predecessor and requests one observation
from the existing candle-analysis binding. A missing matching evaluation aborts the slot.
Neither this input reader nor opening a campaign places a trade.
The Python planner calls the original `paper_simulation.run_once` for each
profile. Only the current control, open case, current Zurich day and open
case's day enter its temporary in-memory SQLite ledger. Each plan carries
the exact observation hash, campaign and predecessor. The authoritative
Durable Object commits all eight controls and the case/day changes atomically.
Open holdings without a fresh bid keep their original unknown valuation.
The private planner also returns the earliest expiry of the original accepted
bid, ask and, when used, CHF conversion clocks. The complete eight-account
commit rolls back if one of those prices expires while the model runs, even
when the shared gold spot is still fresh. Missing quotes retain their normal
unknown valuation and do not acquire an invented freshness deadline.
The offline test compares every persisted control, case and day to separate
full-history reference ledgers, including a restart during a quote gap,
deferred settlement and a historical case-ID conflict. Quote gaps never
supply a price. The bounded account snapshot does not contain closed cases.
The same comparison runs for direct issuer pairs, the original accepted EUR
paper backup and dated CHF pairs converted with the supplied original FX.
Independent entry reconciliation uses that accepted EUR pair, preserving the
original model even when the primary provider envelope has no bid or ask.
A proposed entry with an existing ID is recomputed at most once using only
its verified presence. An identical slot retry does not call the model.

Market analysis and per-profile product selection still use all six complete
original windows. For the subsequent booking call only, the stop study needs
the last twenty eligible 5m bars. The packet retains those exact originals
and six revision digests, row counts and closing clocks. The comparison run
uses the full windows to detect changes to booking outcomes.

`worker.mjs` now supplies the private, default-off service entry and exported
SQLite Durable Object class. `classic-dispatch.mjs` reuses the existing
`bob-source-state` minute trigger and forwards only its scheduled clock; the
Classic Worker itself reads the private original input and owns the ledger.
The candidate Wrangler file has no trigger and cannot create a sixth cron.
It keeps both financial booking and early-warning review disabled. Deployment
still requires separately supplied service bindings for the independently
verified product/input source and isolated Python model, two private secrets,
the exact original profile deadlines and an explicit activation change.

The candidate configs name the existing private candle input service and
the private, cross-Worker SQLite Durable Object binding
`CLASSIC_MODEL_COMPUTE` to `ClassicModel` in `bob-classic-model`.
The ledger calls the named DO directly, and the ordinary Python HTTP entry
returns 404. The DO returns a plan only when its actual Cloudflare version
UUID matches the version pinned by the ledger. Missing bindings or versions
fail closed, including when the retired HTTP service binding exists.
Neither candidate config creates a schedule or enables the campaign.

### Private input and scheduler identity

The candle endpoint returns an original market packet, not selections or
product quotes. The Classic entry composes it with the separately supplied
private `CLASSIC_PRODUCTS` binding, whose actual source version UUID and
distinct bearer secret must be pinned. That service must return
`classic-original-product-source-v1` for the requested minute, an exact
original `degiro-screenshot` product-list JSON and its SHA-256, its
capture clock, and the original quote envelopes (including explicit negative
observations) for every list member and every currently held ISIN. The list
clock and any original correction clock are preserved. The source must not
send fabricated paper approvals, re-date quotes or use Render as a fallback.
No such continuous provider service is asserted to exist by this candidate.

The verified list precedes acquisition of the common market snapshot.
The isolated Python module projects the same original account-market and
paper-quote policies used by the planner. The generated static
`classic-selection.mjs` evaluates the eight original selectors in the DO.
The source evidence is included in the hashed observation for booking.
**Opening/new entries:** the raw quote must carry an explicit executable
issuer-venue proof before paper projection. The closed candidate contract
accepts EUR non-OTC exchange pairs only: XSTU or XFRA with the corresponding
official exchange HTTPS source, `priceKind=issuer-bid-ask`,
`isExecutableQuote=true`, `degiroExecutable=false`, `tradeApproved=false`,
current market status, and separately timed original bid/ask (maximum 90s).
`venueAction` is a structured `original-issuer-firm-pair-v1` receipt with
`action=BID_ASK`, matching ISIN, MIC, currency, original source URL, side,
both prices and timestamps, verified same-day KO value/source/time and
review clock (under 8h), `originalSha256` of the actual provider response,
and `realOrders=false`. Its exact field bindings are checked by
`classic_private_plan.entry_deadline`; a producer must independently prove
the original bytes, source access and rights. A label, screenshot, chart,
research-only backup or self-asserted audit value is never this proof.
No actual authorized exchange feed is claimed by this contract.

The complete original list identity is retained. Its entry-admitted ISINs
are filtered before ranking and in both returned candidate arrays. The
private compute route independently rechecks the raw proof, list membership,
every choice, and any new case; the original quote/KO deadline still applies
through commit. For already-held cases the original raw valuation/stop
quotes are kept separately, including valid research-only observations;
missing quotes use the original unpriced-position rules. They cannot open
new cases. A first receipt without any qualified listed original is blocked.
No broker order or execution approval is created.
An incomplete source packet is a technical blocker, not a neutral market.

The existing minute trigger now uses the original Zurich 08:00–22:00
workflow and cohort closure dates. Each scheduled minute has one durable
identity independent of the actual observation half-minute. Its mapping
to the exact committed receipt is created atomically with all eight
controls. A retry—even if the market has changed to the second half of
the same minute—returns the original receipt before further input or model
requests. No previous-slot or quote-expiry safety check is relaxed.

### Candidate compute budget

The ledger invokes the private SQLite Durable Object `ClassicModel` directly
with version-pinned, bounded requests. No stateless Python HTTP router,
financial state, alarm, or separate schedule is used by the model. It runs
the existing pure Python planner and selection projection. The only
authoritative financial object is still `ClassicLedger`.
The pinned Zurich timezone is initialized and validated in the live DO
before importing original model modules, never in an upload snapshot. Cloudflare documents
longer CPU allowances for Durable Objects and a separate daily Free
duration/storage budget:
https://developers.cloudflare.com/durable-objects/platform/limits/ and
https://developers.cloudflare.com/durable-objects/platform/pricing/ .
The actual private synthetic provider pilot on 09 Dec 2026 is documented
in [the redacted capacity receipt](evidence/classic-provider-capacity-20261209.json).
Two original guarded 8-account transitions and the original selection
projection returned exact reference bytes in Cloudflare DO version
`4d34feac-5dfe-4f28-b4e8-1485869e396c`; DO CPU 412/38/6 ms, wall
416/63/45 ms. No Python HTTP invocation occurred in the successful
direct-DO tests. Prior provider runs measured 234 ms cold CPU in the
stateless Python router and independently identified `ZoneInfoNotFoundError`
after the upload snapshot. The fixed model remains private, unbound from
any booking writer; test access was retired. This is measured compute
capacity for three synthetic calls, not a full natural-market/ledger,
storage, or daily-total entitlement proof. Verify the complete private
daily path and account-wide quotas before activation. Keep no extra cron,
automatic upgrade or paid fallback.

### Original market computation must not run in the Free HTTP CPU budget

The recorded 07.12.2026 original 08:20/08:21 provider input attempts left
0/2 receipts. The then-deployed candle-analysis invocations consumed
42.332/16.496 ms CPU; the source-state invocations failed. This is an
observed previous runtime failure, not a new candidate measurement.
The separately measured old Python shadow model also exceeded 10 ms.
Moving only the Python planning work cannot clear the market evaluator's
additional CPU requirement.

The candidate therefore exports **PaperMarketCompute** within the existing
private `bob-candle-analysis` worker. Its HTTP router forwards the request
stream directly to the named SQLite DO. D1 reading (the same one-statement
six-window read), digest/clock checks, original static evaluator, per-distinct
open-position monitoring, spot lookup and response serialization happen in
the DO. No table, ledger, alarm, added feed read or new scheduler. The
existing legacy comparison GET uses it only when bound; its previously
deployed behavior is unchanged otherwise. Classic must return a blocked
response without this private compute binding, never fall back to the
ordinary HTTP evaluator. The ledger verifies the exact private
`CLASSIC_INPUT_VERSION`, response version/compute marker and includes
verified market compute version in the hashed observation.

Before any rollout, review the exact head and build the byte-verified
`evaluator.mjs` via the existing `build_cloudflare_background.py` generator.
The deployment owner must preserve all existing private candle-analysis
settings and its existing DB ID, add the Worker Version Metadata binding
`CF_VERSION_METADATA`, the within-worker `PAPER_MARKET_COMPUTE` DO binding
and a single SQLite class migration for PaperMarketCompute, with no
public route/preview and no additional cron. New Classic writer and model
remain disabled. No deploy command or real DB/namespace ID is included.
The version UUID and the named DO must be read back before enabling
Classic; the old market worker cannot satisfy the new marker. Test
runtime uses only synthetic policy/spot/240 closed windows and 8 distinct
open monitors; no real market or independent source permission.
Actual provider CPU, duration, requests, current free reserve, source
authorization and natural 8/8 financial receipts still require controlled
acceptance. The stateless compute DO is not a second booking authority.


For an offline build, generate the selector using
`python ops/classic-external/build_cloudflare_selection.py /tmp/classic-selection.mjs`.
Stage that file as `classic-selection.mjs` alongside the candidate's source
modules and config, exactly as the regular CI dry run does. The new local
tests exercise the real isolated Python code and original generated selector
with synthetic source packets and native SQLite as well as the existing
workerd integration. They are not live source or provider deployment proofs.

The isolated Python Worker package alongside the older shadow models,
verified product list and issuer quote source, measured free CPU/storage
budget and regular provider execution remain to be accepted. The
tests keep all twelve source-kind and eight early-warning reference
transitions in the isolated original model/SQLite comparisons. The actual
local Python Worker additionally checks the guarded, synthetic firm opening
and held-only valuation against their CPython results; all twenty legacy
unbound vectors must be rejected as runtime input. That distinguishes
economic-model parity from the new-campaign production admission gate.
Verify three natural complete eight-profile slots and recovery.
No import of previous balances, handoff manifest or old journal is needed.

## Optional Cloudflare early-warning review

The Classic candidate now has an explicit, default-off `earlyWarningReview`
argument on `bookClassicObservation`. It is an internal call option, not a
public endpoint, environment toggle, deployment or scheduler. No productive
Classic Worker/SQLite namespace is asserted to exist by this code. The hook
uses two bounded research tables in the candidate's same SQLite Durable
Object; it needs no additional binding. The tables are created atomically
only with a **new** campaign. Existing ledgers are never migrated or cleared.
Absent tables fail research safely while account booking remains independent.

The Python adapter reuses the original six-arm state machine: immediate and
30/60/120-second rechecks from the first actual observation, a separate fixed
ADX/DMI hypothesis, and a main confirmation bound to the same warning. The
existing `early1000dec` and `normal1000dec` selections are reused from the
identical hashed sample. No second selector, quote fetch or source refresh is
introduced. The latest 20 original closed 5m bars already carried by the
Classic input are sufficient for the original study's source-quality check.
The source's explicit `estimated=false` remains mandatory; an absent flag is
not manufactured. Normal confirmation derives its close clock only in this
research adapter, matching the existing local adapter; accelerated timing is
never substituted.

Only four active case payloads and one archived-ID presence check cross the
private model boundary. Each case is limited to 64 KiB, the total snapshot to
256 KiB, and the campaign to 4,096 cases and 131,072 research receipts. These
are hard safety limits, **not** a claim of available provider storage or CPU.
At capacity the code keeps existing evidence and refuses further research;
there is no automatic deletion or rollover. The original 1/5/15/30/60-minute
observation horizons, 90-second gap rule and 45-second horizon tolerance remain
unchanged. Missing, stale, terminal or non-native-EUR product evidence stays
unpriced. Product observations remain issuer models with assumed costs;
`actualNetVerified` and `brokerExecutionVerified` are always false.

The eight-account financial commit completes first. Research then commits its
case changes and append-only receipt in a separate transaction against that
exact booked slot/input digest. Product clocks actually used by research must
still be valid at its own final commit. A stale quote, corrupt plan, storage
failure or interrupted research write rolls back only research and attempts
an explicit failure receipt. A duplicate financial slot never reruns research
or changes a previous failure into success. When a failure receipt itself
cannot be stored, the returned result explicitly says `persisted=false`.

The tests compare all six arms through every horizon with the original local
SQLite implementation, and use real local workerd SQLite for persistence,
restart, duplicate handling, missed/expired evidence and interrupted writes.
The isolated package and actual Python Worker are checked with eight additional
warning vectors alongside the twelve existing account vectors. These are
synthetic offline proofs. Fresh private sources, confirmed free provider
capacity, explicit deployment/activation and natural forward cases remain
separate acceptance gates in #1891/#2310. Neither the old Samsung writer nor
the retired service template may be started to fill these gaps.

## Retired Linux, Oracle and Samsung history

The fresh Cloudflare campaign superseded the earlier migration proposal on
2026-12-09. The Samsung writer has already been shut down and must remain
stopped. The old Linux/systemd files and import helpers are retained only for
historical audit and offline regression tests. Do not install or enable
`bob-classic.service`, restart the Samsung session, create an Oracle target,
or import historical balances for the new campaign. Merging this code does
none of those things.

The retired proposal assumed Linux ARM64 with a dedicated `bob-classic` user.
Its historical gates required provider entitlement and capacity, a serialized
backup and restore, and an owner-issued `authority.json` matching the source
stop, restored manifest, identity digest, restore time and target node.
`preflight --require-authority` still checks that old contract in isolation;
passing it does not authorize the retired deployment.

### Historical Oracle assessment (2026-12-08; withdrawn)

The earlier assessment referred to Oracle's published Always Free allowances
and capacity restrictions. Those references remain historical context only;
they establish no current entitlement, available capacity or deployment
authorization:

* https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
* https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/troubleshooting-out-of-host-capacity.htm

The earlier PLAN/Console failure left capacity, entitlement and long-lived
suitability unverified. The Oracle proposal has been withdrawn; no VM, boot
volume or Apply action belongs to the current Cloudflare task.

The repository intentionally has no command that creates `authority.json`.
Its `targetNode` is the SHA-256 of the target Linux machine-id, never the raw
machine-id.  An authority receipt issued before this particular restore or for
another node is rejected, so copying restored state plus an old receipt cannot
authorize a second host.  Restoring a backup therefore cannot transfer
authority or start a second writer.  Never delete locks or kill an unknown
process to satisfy a gate.

The unused legacy `acceptance` helper requires a second external process start
and at least three subsequent natural cycles,
each with eight distinct profiles and eight fresh original-source receipts.
The gate evaluates the latest common three-cycle window so bounded diagnostic
retention cannot invalidate older, otherwise valid history.  Every cycle in
that window must have a matching redacted resource receipt from the same
service attempt (duration, parent plus child CPU time, conservative parent plus
child peak RSS, bounded state bytes and free disk).  A missing or failed receipt
inside the window fails closed.  The acceptance output aggregates maxima/minima
without account data. These legacy receipts do not substitute for the fresh
Cloudflare campaign's own source, quota, eight-account and recovery evidence.
Samsung is no longer a transition bridge and must not be restarted.

An earlier parent-only `resource_samples` table is preserved atomically as
`resource_samples_legacy_parent_v1` when first encountered.  Those historical
rows are never promoted to full service measurements.  Acceptance therefore
remains closed until the current table contains three new complete parent-plus-
child receipts in the latest common window.

The retired systemd template would enable the six-arm early-warning review in
the same process if manually installed; the template must remain inactive.
Its SQLite state and append-only receipt are separate from the
eight authoritative ledgers: a research failure is classified as failed and
can never replay a classic booking.  This opt-in is not a strategy activation;
real warning, horizon, issuer/KO and resource evidence remains mandatory.

The service has bounded systemd restart backoff and writes only redacted health,
start and cycle diagnostics.  Account balances remain inside the private SQLite
state and must never be copied into public logs or issues.

### Private morning research valuation

The existing Cloudflare scheduler can inspect the latest authenticated handset
run after 08:00 Zurich. It records up to two ordinary research attempts per batch. If the second
found a verified contract but no time-aligned market inputs, an unused
third daily attempt can be used once for recovery. The total remains capped
at three per day in one private D1 row. It has no authority to open the ledger.
Only the identifiers matched by the server to the owner's imported list are
used. Their observed screen numbers do not enter the calculation. For the
supported SG EUR spot turbo path, independently dated issuer terms, currency
treatment, current gold and USD/EUR must pass validation. The result is an
intrinsic EUR value without a bid, ask, executable price or P&L.

The authenticated research route can also read the original list from the
existing private audit transfer when its producer includes the exact committed
feed and matching durable audit fingerprint. Old reports without that field
remain valid audits and cannot become original product lists. No extra
PostgreSQL or provider calls are performed by the audit exporter. The normal
booking path continues to require its own qualified original source.

Set CLASSIC_PROFILE_ENDS to original-december-2026-v1 to apply the original
policy at the first eligible tick. The four repeats get twenty trading days
from that tick; the four fixed December policies expire 15 Dec 2026 at 16:00
Zurich. No expired cohort is silently restarted.

If only the market clocks are unavailable, the private row retains the
qualified contracts for fifteen minutes. Up to three market-only checks use
that row within twenty minutes of the last list check. They do not refresh
the list or change the daily counters. The older row without contract values
can revalidate just its eligible identities once. Model values carry their
original spot and FX clocks and arithmetic inputs. They have no ledger role.

After a partial morning result, the existing five-minute scheduler checks the
still-unresolved identities at most hourly (up to twelve checks for that
batch). Late issuer publication can complete an identity without changing
the source clocks of earlier values. One subsequent market-only attempt can
use still-valid terms from that check. Confirmed Swiss DOTS CHF observations
remain outside this EUR research universe. There is no booking authority.

A newer authenticated owner upload has a separate allowance after ordinary
daily retries have been exhausted (up to three acquisitions, at least thirty
minutes apart). Its own matched membership and source clocks are mandatory.
Only a completed result for the still-current digest replaces the old row.
