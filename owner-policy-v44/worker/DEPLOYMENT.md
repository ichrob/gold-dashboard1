# V44 Worker phase 1 — deployed, locked

Date: 19 Dec 2026. Cloudflare account UI confirmed Workers Free active; no Workers Paid upgrade. Existing R2 Paid untouched. Worker uses one new SQLite-backed Durable Object namespace, no R2/D1, no Render, no cron, no network calls in Worker, and no broker or live trading operations. Preview URLs disabled.

Public non-sensitive health:
https://bob-owner-policy-v44.robsimon.workers.dev/health

Owner administration (signed POST):
https://bob-owner-policy-v44.robsimon.workers.dev/v44/policy

Separate Bob-side virtual-only/metadata-only signed POST:
https://bob-owner-policy-v44.robsimon.workers.dev/v44/bob

Deployment intentionally has neither OWNER_PUBLIC_JWK nor BOB_PUBLIC_JWK. Both protected routes reject access before invoking storage. The operator must verify Android attestation and securely pin the owner public key, and separately provision a narrowly scoped Bob consumer key. Never install a laboratory key in production. Never copy a Samsung private key. Bob's reader cannot apply changes. The owner has no live-order/broker/authentication-override action.

worker.mjs: bounded request, journal, nonce and draft capacities; nonce separation, revision/digest checks, ECDSA verification, atomic DO storage. Up to 100 revisions before protected maintenance; no unbounded growth. Complete hash chain is checked but not independently anchored. worker.test.mjs executes with real cryptographic test keys and a simulated transaction adapter; Cloudflare's actual storage transactions with registered real keys remain unverified. No real write has been run and no backup/restore proof has been claimed.

../bob_consumer.py: actual HTTPS client for exclusively virtual and metadata consumers; must be explicitly wired into a non-Render deployment and provisioned with the distinct reader key. It fails closed on any error. The productive Bob main branch and DEGIRO remain unchanged.

../android/V44PolicyActivity.java, app-v44.patch: native isolated Owner UI candidate on the V43 source. Copy existing V44PolicyClient.java and V44AndroidApproval.java into native app package and V44PolicyActivity.java alongside. Native owner key enrollment requires an operator-supplied single-use challenge and independent attestation validation; no unauthenticated self-registration. UI opens the live HTTPS status endpoint, performs real signed calls once enrolled, and shows explicit approval of exact server draft. Android SDK compilation, signed APK, physical device test and readback pending.
