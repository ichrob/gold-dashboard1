# Bounded OpenSearch synthetic startup pilot

The existing TLS health check succeeded. This next test writes only three fixed artificial counters and verifies a sum. It must remain disabled until the exact revision has passed CI and the service is confirmed Free, has a free shard, and the dedicated service permissions are appropriate.

- `BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED=1`: opt-in, default off.
- `BOB_OPENSEARCH_SYNTHETIC_PILOT_ID`: a freshly generated fixed 32-character lowercase hexadecimal identifier, not a credential.
- `BOB_OPENSEARCH_SYNTHETIC_EXPIRES_UNIX`: absolute UTC epoch seconds, no more than 900 seconds in the future when the scanner starts.
- Existing protected URI, host and Free-plan settings remain unchanged.
- The startup path retains the exact created synthetic index. Duplicate startup with the same ID can only attempt create and must not write again; the provider's create-index conflict is the admission gate. Never change IDs automatically.
- Read the fixed status and cleanup categories in Render. Disable the startup flag before cleanup; confirm the exact test index was created by this pilot and contains only synthetic test data. No wildcard deletion or automatic cleanup of ambiguous creation. A separate controlled cleanup path must be reviewed before enabling the startup pilot.
- Do not move any production data or declare memory savings on the basis of this synthetic test.

## Read-only acceptance after the write pilot

After the original log confirms a successful synthetic search, disable the writer with `BOB_OPENSEARCH_SYNTHETIC_PILOT_ENABLED=0`, retain the exact original pilot ID, and verify the old writer instance has stopped. On a subsequent controlled start, set `BOB_OPENSEARCH_SYNTHETIC_INSPECT_ENABLED=1` and `BOB_OPENSEARCH_SYNTHETIC_INSPECT_EXPIRES_UNIX` to an absolute UTC epoch no more than 900 seconds ahead. The inspector reads only the exact mapping and three expected synthetic documents; it logs a fixed category and cannot write or delete. Disable the inspect flag after one result. A confirmed inspection is evidence for subsequent separately authorized exact-index cleanup, not an automatic deletion permission. If data or ownership differs, leave the index untouched. Do not reuse IDs or run both flags together.
