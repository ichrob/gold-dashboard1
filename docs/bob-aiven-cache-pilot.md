# Optional research aggregate cache: Render or Aiven Free Valkey

Status: pilot only. No production call site or automatic provisioning.

## Aiven
- In the existing Aiven project, inspect Services first; reuse an existing free Valkey instance if present.
- Otherwise create **Valkey / Free**, name `bob-valkey-cache`. Verify the summary is $0/month; do not select Developer, a trial or paid plan. Do not modify PostgreSQL (isolated restore target).
- Configure only the pilot environment via the protected Render dashboard. Never send the URI in chat, GitHub, or logs:
  - `BOB_AIVEN_CACHE_HOST`: exact Valkey service hostname shown in Aiven.
  - `BOB_AIVEN_CACHE_URI`: the dedicated Valkey TLS service URI (secret).
  - `BOB_AIVEN_CACHE_PLAN_CONFIRMED=free`: operator attestation after provider plan verification.
  - `BOB_AIVEN_CACHE_PILOT_ENABLED=1`: only for the bounded, explicitly authorized pilot.
- Keep certificate and hostname verification enabled. If provider uses a private CA, this initial adapter stays disabled until a separately verified CA setup is implemented; never bypass TLS checks.
- Install optional requirements in a dedicated pilot environment, not the existing production services.
- The only allowed pilot payload is a regenerable aggregate `{"total":3,"complete":2,"incomplete":1}` under a digest/version key, with 60 seconds expiry. No original observations, product details, positions, signals or credentials in cache.
- Run exactly one synthetic set/read test, verify expiry, test outage behavior and inspect provider memory/connection metrics. Do not delete or flush unrelated keys. No double-write to Render.
- Do not proceed to production until exact CI, real TLS/driver/plan checks and comparable RAM/latency measurements are documented. Disable by removing pilot flag; retain the original computation path.

Sources: https://aiven.io/docs/products/valkey/concepts/valkey-free-tier and https://aiven.io/docs/products/valkey/howto/manage-ssl-connectivity . Free Valkey has 1 GB RAM and maxmemory at 50%; it can shut down after inactivity. OpenSearch is a separate managed search pilot, not a Python compute host.
