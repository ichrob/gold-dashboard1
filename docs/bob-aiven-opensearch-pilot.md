# Aiven OpenSearch Free connection acceptance

The owner dashboard confirmed the Free / Gratis-4-20 plan (4 GB RAM, 20 GB storage). This is a managed search service, not additional scanner Python RAM. Verify the service is running and still Free before activation.

In the existing scanner's protected Render Environment, enter:
- `BOB_OPENSEARCH_URI`: the dedicated HTTPS service URI, including credentials. Never paste into chat, source code, issues, or logs.
- `BOB_OPENSEARCH_HOST`: the exact Aiven service hostname.
- `BOB_OPENSEARCH_PLAN_CONFIRMED=free`: operator attestation, not independent billing evidence.
- `BOB_OPENSEARCH_PILOT_ENABLED=1`: only for the bounded read-only connection acceptance after the reviewed revision is live.

At scanner startup, the optional daemon performs one authenticated TLS GET to the fixed cluster-health endpoint. It reports only a fixed `BOB_OPENSEARCH_CANARY status=...` category. No raw response, credentials, redirects, indexing or research data transfer. Disable the flag after acceptance. A red cluster is not a successful operational health check; yellow may reflect a single-node replica allocation and needs review.

A TLS failure requires validated CA configuration, not disabling certificate verification. A successful connection is not a measured RAM saving. Before any indexing pilot, verify data rights, scope, quota, and use only synthetic data with a bounded index; preserve existing original records and PostgreSQL restoration path.
