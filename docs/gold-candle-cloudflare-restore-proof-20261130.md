# Gold candle offload: bounded provider proof, 2026-11-30

## Confirmed evidence

- User's R2 dashboard screenshot, 06:50 Zurich: billing period November 28–December 28; class A 27, class B 12, stored 366 B; billable usage $0.00. This is a point-in-time manual observation, not a permanent cost cap.
- Existing bucket bob-private-archive: Standard storage class confirmed by authorized bucket metadata.
- Synthetic JSON object PUT and exact GET readback: 126 bytes, 05:51:46.652 UTC, no source data.
- Synthetic gzip archive PUT and exact binary GET readback: 05:54:22.454 UTC, 719 bytes, Standard. Key bob-tests/gold-candle-history/v1/72a078cfef3fbd4bb6566a9eb937350b9a099d6fcbefa7d70f5d0f074b4bfba2.json.gz. ETag 176a1ceb9bf63e38f117bf9c38c41aa2.
- Independently decompressed returned bytes: 3701 bytes, ten synthetic rows, timestamp/clock/fingerprint checks passed. SHA256 compressed 72a078cfef3fbd4bb6566a9eb937350b9a099d6fcbefa7d70f5d0f074b4bfba2; uncompressed de2c48533e373f2e8cad7c8acb8bf2aa3be572b73a7815fca30754ec2913c4bf. Compression 80.57% applies only to this synthetic fixture. No production records exported.
- Earlier authorized D1 read-only test: 2000 synthetic elements through parameterized JSON1, 616001 characters, no writes. Not an atomic write/rollback proof.
- Previous tested head d6e9292a1734757bc19252d9d8cffaf33763c12a: CI 46358442940 and separate repair check 46358443016 successful. This is not a release or live integration proof.

## Remaining gates

Use an isolated D1 write/rollback fixture only after D1 quota and test scope are confirmed. Verify source licensing, consistent historical source snapshot and independent complete manifest, all existing archive consumers, catch-up reconciliation, exact restored content, live endpoint authentication, latency/failure behavior, and coordinated cutover with rollback. No live changes while trading or sustained RAM pressure. No deletion of original data before independently verified complete restore. Enforce a conservative cumulative R2 and D1 budget, including existing account usage and retries; stop further export when usage evidence is stale or unknown. A free-tier screenshot is not a guarantee of future zero cost. Do not request denied billing scopes again.
