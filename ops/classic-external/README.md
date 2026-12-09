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

The private production caller, isolated Python Worker package alongside the
older shadow models, verified product list and issuer quote source, measured
free CPU/storage budget and regular schedule remain to be accepted. The
test uses local CPython for the original model and workerd for storage.
CI also checks all twelve source-kind transitions inside the actual local
Python Worker runtime against those same independent eight-account results.
Verify three natural complete eight-profile slots and recovery.
No import of previous balances, handoff manifest or old journal is needed.

## Linux source candidate

The target must be Linux ARM64 with a dedicated `bob-classic` user.  Before an
operator may enable the unit, all of these gates must be independently true:

1. the provider's free entitlement and actual capacity are confirmed;
2. the source writer is serialized, a private backup is created and restored;
3. the existing owner has stopped the Samsung writer and issued an
   `authority.json` matching the restored manifest, identity digest, restore
   time and the redacted `targetNode` printed by the target preflight;
4. `preflight --require-authority` succeeds on the target.

## Oracle candidate boundary (checked 2026-12-08)

Oracle's current official Always Free documentation states 1,500 A1 OCPU-hours
and 9,000 GB-hours per month (described for an Always Free tenancy as 2 OCPUs
and 12 GB RAM), home-region-only compute, and a combined 200 GB free block
volume allowance.  A default boot volume consumes about 50 GB.  Thus the
requested 1 OCPU / 4 GB / 50 GB shape is inside the *published* allowance only
if the tenancy has the corresponding unused entitlement and the Console marks
the resources Always Free eligible:

* https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
* https://docs.oracle.com/en-us/iaas/Content/Compute/Tasks/troubleshooting-out-of-host-capacity.htm

This is not a tenancy or capacity acceptance.  Oracle documents A1 capacity as
dynamic and warns that Always Free shapes can return `Out of host capacity`.
It also documents possible reclamation of idle Always Free instances.  The open
PLAN/Console failure therefore keeps provider capacity, entitlement and
long-lived suitability unverified.  No VM, boot volume or Apply action is
authorized by this repository change.

The repository intentionally has no command that creates `authority.json`.
Its `targetNode` is the SHA-256 of the target Linux machine-id, never the raw
machine-id.  An authority receipt issued before this particular restore or for
another node is rejected, so copying restored state plus an old receipt cannot
authorize a second host.  Restoring a backup therefore cannot transfer
authority or start a second writer.  Never delete locks or kill an unknown
process to satisfy a gate.

After controlled activation, `acceptance` remains closed until it observes a
second external process start and at least three subsequent natural cycles,
each with eight distinct profiles and eight fresh original-source receipts.
The gate evaluates the latest common three-cycle window so bounded diagnostic
retention cannot invalidate older, otherwise valid history.  Every cycle in
that window must have a matching redacted resource receipt from the same
service attempt (duration, parent plus child CPU time, conservative parent plus
child peak RSS, bounded state bytes and free disk).  A missing or failed receipt
inside the window fails closed.  The acceptance output aggregates maxima/minima
without account data.  Only then can Samsung cease to be the transition bridge.
Android forced-stop behaviour is not part of the external recovery guarantee.

An earlier parent-only `resource_samples` table is preserved atomically as
`resource_samples_legacy_parent_v1` when first encountered.  Those historical
rows are never promoted to full service measurements.  Acceptance therefore
remains closed until the current table contains three new complete parent-plus-
child receipts in the latest common window.

The disabled candidate also enables the six-arm early-warning review in the
same process.  Its SQLite state and append-only receipt are separate from the
eight authoritative ledgers: a research failure is classified as failed and
can never replay a classic booking.  This opt-in is not a strategy activation;
real warning, horizon, issuer/KO and resource evidence remains mandatory.

The service has bounded systemd restart backoff and writes only redacted health,
start and cycle diagnostics.  Account balances remain inside the private SQLite
state and must never be copied into public logs or issues.
