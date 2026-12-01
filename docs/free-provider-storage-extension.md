# Free provider extension: #1329 / #2224

Status: 2026-11-28. Design and admission criteria only. No new service is active.
Do not treat an advertised quota as provisioned capacity or an absolute cost cap.

## Priorities and verified account state

1. Render PostgreSQL: active working data, retain all required live readers.
2. Drive: independent encrypted backup and existing rotation repair #2133.
3. Aiven: independent restore; a research aggregate pilot only after separate
   host capacity and restore acceptance. Never compete with restore.
4. Cloudflare D1: account database list returned zero databases; Workers Free
   offers 5 GB total, max 500 MB per DB, 5M rows read/day and 100k written/day.
   A first single DB should hold only a reconstructible, non-sensitive
   catalog/compact aggregate pilot, not raw trade evidence or sole backup.
   Target pilot <=16 MiB, indexed point reads, no full scans.
5. Cloudflare KV: namespace list returned zero. Free limits 1 GB total,
   100k reads/day, 1k writes/day. Cache only, never authoritative
   locks, quota counters, trading signals or secrets; eventual consistency.
6. Cloudflare R2: 403/10042 not enabled. No activation or paid subscription.
   Standard only; 9 GB, 900k Class A, 9M Class B conservative upper bounds
   proposed in this PR. Require durable shared reservations and reconciliation.
7. Oracle OCI Object Storage: separate from A1 compute capacity. Always Free
   only tenancy 20 GB combined, 50k requests/month; Free Trial different tier
   allocations and deletion risk after trial. Verify tenancy type, regional
   availability and quota first. No PAYG upgrade. Prefer encrypted Standard
   objects, proposed <=8 GB and <=40k monthly requests until account confirmed.
8. Backblaze B2: first 10 GB free, usage beyond included limits can cost.
   Account not provisioned; evaluate no-payment signup, verified zero caps
   for all supported charge classes and disable Class D/event notifications
   (not cappable). Never enable a payment method without owner approval.
9. Neon: 1 GB PostgreSQL/project, 100 CU-hours/project/month, aggregate account
   limits apply; advertised 5 GB object storage/project. Verify current pricing
   and actual account limits; one legitimate isolated restore/test project only.
   No project sharding to multiply free allowances. Not a live DB failover.
10. Supabase: 500 MB DB, 1 GB files on Free; inactivity pause and egress limits.
    Lower priority; no duplicate service unless a measurable gap remains.

Existing Cloudflare workers listed: free AI review, Oracle retry, watchdog and
background scanner. Reuse, no additional scheduler. Workers AI Free 10k
neurons/day; only free models and redacted non-sensitive diagnostic summaries,
no secrets, raw provider-licensed data or private account evidence.

Cloudflare subscriptions API returned 403 missing billing:read. No
confirmed account plan, actual usage or billing data. D1/KV remain disabled
until Workers Free verified by owner/authorized billing read. Do not assume
R2 activation leaves Workers plan unchanged.

## Implementation acceptance

- Read-only provider inventory records physical capacity and verified actual
  free quota, measured timestamp, plan, scope, costs, and availability.
  Separate potential capacity, usable headroom and replicas. Do not sum
  advertised free limits or count copies as new useful data.
- Only activated, private, scope-compatible providers with verified free plan
  and conservative reservation can receive a candidate. Unknown means defer;
  no automatic paid fallback. Provider-specific transfer and operation
  budgets include retries, multipart, metadata, listings, other usage, egress.
- Durable atomic reservations must be centralized, restart-safe and shared
  across workers, fail closed on stale/incomplete usage. Do not use KV for
  atomic counters. Test concurrency, replays, time boundaries, failed/ambiguous
  transfers and crash recovery. A local decision alone is not a cost cap.
- Encrypt before external storage; exact hash, independent remote read-back,
  isolated restore and reader-equality evidence required before local changes.
  Data licensing and privacy scope apply to every destination.
- First use D1 for a small reconstructible catalog, R2/OCI/B2 for immutable
  encrypted archive packages only if the cost gate is truly met. Aiven and
  independent Drive recovery remain intact. No production source deletion
  before existing exact-batch, restore, RAM/WAL/scratch and reader gates.
- Baseline, test, then measure net Render disk/RAM, query latency, transfer,
  and restore success. Stop if no benefit. Existing #1726, #2133 and storage
  owner retain their separate responsibilities. No parallel maintenance.
- New UI: one private inventory, potential vs activated capacity, free
  headroom, actual cost evidence (unknown if not observed), last successful
  backup and restore, forecast, failure reason. Never publish private IDs.

## Official references

- https://developers.cloudflare.com/d1/platform/pricing/
- https://developers.cloudflare.com/d1/platform/limits/
- https://developers.cloudflare.com/kv/platform/limits/
- https://developers.cloudflare.com/r2/pricing/
- https://developers.cloudflare.com/workers-ai/platform/pricing/
- https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
- https://www.backblaze.com/cloud-storage/pricing
- https://www.backblaze.com/docs/cloud-storage-data-caps-and-alerts
- https://neon.com/blog/neon-free-plan-1-gb-per-project
- https://neon.com/pricing
- https://supabase.com/pricing
