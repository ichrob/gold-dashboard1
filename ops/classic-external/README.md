# Classic external single writer

This directory is a **disabled deployment candidate**, not evidence of a
provider rollout.  It creates no account or VM and performs no Apply action.

## Cloudflare migration

Cloudflare is the selected production target for the classic profiles. The Linux
candidate below documents the source ledger and its validation. The Cloudflare
adapters in this directory are not wired to a live writer.

`build_cloudflare_selection.py` compiles the original classic selector and
profile routing to a static ES module. `cloudflare-ledger.mjs` commits a slot
against an already restored SQLite Durable Object. Its caller must hold the
exclusive writer grant, bind the input digest and previous slot to the actual
observations and snapshot, supply the validated synchronous model transition,
and check original data freshness at commit. Neither module grants authority.

The two local workerd checks in Bob CI use synthetic inputs. Acceptance still
requires the original eight-account ledger with all dependencies, independent
restore verification, original market inputs, free capacity, a controlled
handover and three natural complete slots plus recovery.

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
