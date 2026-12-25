# Bob saved read evidence (Python and MCP)

This adapter reconciles **already-authorized saved observations**, not live broker data. It never uses credentials, calls a remote endpoint, infers a position ISIN from its symbol, converts currency, supplies executable quotations, grants approval or submits orders.

Prepare a private JSON file outside the repository with three objects:

- `audit`: existing Bob product audit, including `readOnly: true`, `listUploadedAt`, `lastCheckedAt` and `items` with `isin`, `direction`, `nativeCurrency` when observed.
- `bob`: existing `bob-product-observation-v1` cached payload, with `listUploadedAt`, `checkedAt`, and `products`. Optional `quote.currency` is distinct from native currency.
- `depot`: existing `snaptrade-degiro-positions-v2` cached payload, with `checkedAt`, `positionsAt`, `positions`. Position `currency` never establishes instrument identity; only an explicit, checksum-valid ISIN can match.

Do not commit the export or its private values. No automated export/production worker deployment is implied. New observations must arrive by the existing authorized read path. The process freezes its supplied snapshot until restart. Missing or conflicting currency stays unresolved. No real-time or trade-ready guarantee follows from a matching observation.

Run the aggregate report with Python 3.10+: `python bob_read_evidence.py /private/bob-read.json`.

For an existing local MCP client using the pinned `mcp==1.29.0`, launch `python bob_read_evidence_mcp.py /private/bob-read.json` via stdio. The only tools are `bob_read_evidence_summary` (aggregate) and `bob_read_evidence_product` (exact observed ISIN; no executable price). No network endpoint is opened. No broker or Cloudflare permission changes required.

Run `python -m unittest test_bob_read_evidence test_bob_read_evidence_mcp` (MCP transport test skips if optional package unavailable). All committed test identifiers are artificial, and no private observations are bundled.
