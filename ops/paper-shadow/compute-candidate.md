# Private shadow-model compute candidate (#2310 / #2394)

This is an inactive code candidate for the two existing experimental paper
model families, independent-intraday and confirmed-scenario. It is separate
from the eight-classic-account financial ledger and from AURUM.

The actual existing Cloudflare pilot on 07.12.2026 (08:22/23 Zurich) matched
both synthetic model results but recorded 47.486 / 53.107 ms provider CPU
in the ordinary Python HTTP Worker. That exceeds the documented Free
HTTP Worker allowance; a local wall-clock observation is not a replacement
for provider CPU. See the original #2310 measurement comment 7475011578.
The old Render comparison is forbidden by the merged #2394 guard.

The named SQLite `ShadowModelCompute` Durable Object now runs the unchanged
original transition, canonical predecessor/hash verification and response
serialization. The HTTP Worker checks route/method and the existing
optional provider-version contract, then forwards the request without
reading it, importing model modules or initializing their timezone. The
compute object independently rechecks the route and version, initializes
the same pinned Zurich timezone if needed, and returns the same canonical
state/digest/realOrders contract plus the compute-path header. If the private
binding is absent, it returns 503, not a direct HTTP fallback. Legacy
diagnostic version semantics remain unchanged. No storage calls, durable
checkpoint state, account writes, alarm, separate scheduler, external
source fetch or real order exist in the compute object. The existing
external checkpoint writer/claims/CAS remain unchanged.

Test: `python -m unittest test_paper_worker_version_guard test_private_paper_model_http`.
Both original model families are compared against their exact CPython
reference transitions and retained predecessor digests using synthetic
inputs, with missing/wrong model version and missing DO binding tests.
Local test with existing isolated worker clock-helper module:
`PYTHONPATH=ops/paper-shadow python -m unittest -v test_paper_worker_version_guard test_private_paper_model_http`
(6/6 passed). It substitutes only the Cloudflare SDK/binding boundary.
No actual provider runtime, deployment, capacity or natural result claim.

Before any delivery: independently review exact head; build the existing
private `bob-paper-simulation-shadow` version preserving its original
bindings, public route/preview disabled. Add the private `SHADOW_COMPUTE`
binding and one SQLite class migration under verified Free entitlement.
Do not switch checkpoint, start an existing/old writer, flip the research
pause, supply stale data, call Render or create a new scheduler. Actual
isolated Workerd/provider CPU, duration, request/storage reserve and
original external input/authority/restore evidence plus natural comparison
and restart remain mandatory. No activation until these gates pass.

The existing Bob CI validation job also runs
`node ops/paper-shadow/test_compute_worker.mjs` with the same pinned local
Miniflare/workerd toolchain already installed for Classic. Four exact
synthetic CPython reference transitions are generated using the original
two models and then compared with the actual local Python DO runtime.
The fixture uses the existing isolated clock helper; no external I/O
or source data. This local CI does not measure Cloudflare provider CPU.

## Actual private provider capacity, 09 Dec 2026

The independently reviewed original #2623 model modules were deployed only to
the existing private `bob-paper-simulation-shadow` Worker, without routes,
previews, timers, financial bindings or a research-pause change. Exact provider
version `97e198b7-1d57-4ad8-8538-9e140dd670f1`, SQLite ShadowModelCompute.
Two bounded one-shot fixture workflows through the direct DO binding actually
returned HTTP 200 and byte-identical response SHA-256 for both transitions of
each original family – four synthetic cases, including saved predecessors.
Provider DO CPU was 372/6/23/21 ms, wall 377/6/24/21 ms; direct JS harness
1/3 ms. See [redacted receipt](evidence/shadow-provider-capacity-20261209.json).
Test binding removed after both terminal results. No checkpoint was written
and no external market source was used; this is not a natural comparison.

The Classic pilot independently measured 234 ms cold CPU in the stateless
Python router despite a lightweight forwarding handler. Therefore the
checkpoint candidate now requires `SHADOW_MODEL_COMPUTE`, a private external
SQLite DO namespace bound to class ShadowModelCompute in
bob-paper-simulation-shadow. Its ordinary comparison must pin
`SHADOW_MODEL_VERSION`; the limited prior diagnostic epoch retains its
existing explicit per-epoch model version. Both paths check the provider
version and sqlite-do-v1 response marker; no MODEL service fallback. An absent
binding/pin blocks before any new claim or checkpoint/diagnosis write.
Previous replay/anchor/CAS, claim budget, realOrders=false and time gates stay
unchanged. The active private checkpoint Worker is NOT switched by this code
or the synthetic pilot; its old MODEL binding is not evidence of activation.
