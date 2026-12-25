# Bob read-only data bridge V1

Separate from the fixed offline order laboratory. No broker order execution, no
API credentials, no provider transport, no web server, no Render deployment,
no Android update and no DEGIRO change. The Python process consumes private
snapshots obtained by the host using **existing authenticated MCP connectors**.
The host, not the Python process, makes the authorized read-only calls. This
preserves the connected account's security context. Do not use an unofficial
DEGIRO API login or expose a write endpoint. The prior DEGIRO Connector SDK
model checks are separate; this bridge does not connect that SDK to DEGIRO.

## Host workflow (repeat on existing authorized read cycles only)
First verify personal SnapTrade plan, read-only active DEGIRO authorization,
and one matching non-paper investment account. For the product feed use Bob's
existing product audit and latest stored mobile reader report. Use only the
regular order history V2 read and cached activities (no paid 24h realtime
endpoint, no forced refresh, no paid resources). Where data/plan is unavailable,
stop without fabricating empty arrays. Never fetch other accounts.

Collect originally returned JSON objects (not tool wrapper strings) in a private
temporary directory with owner-only access. Envelope fields:
- assembledAt, ordersReceivedAt: ISO8601 host receipt/assembly timestamps, never
  asserted as broker original times.
- audit: authenticated Bob product audit (readOnly, items, original source times)
- mobile: existing mobile diagnostics result, including androidReader.runs
- partner, authorizations, accounts: SnapTrade personal-plan, active read
  connection and cached account-list result
- orderAccountId: the exact selected account used for order-history read
- orders: original successful V2 order-history result (orders array, including
  an explicitly empty array if that is what the provider returned)
- activities and activityAccountId: optional cached original transactions from
  the same account; absence is different from a successful empty response.

Run `python assemble.py private-original-results.json private-snapshot.json`.
The adapter selects current audit membership (old handset-only records are not
promoted), keeps timestamps and product/quote provenance, and never approves a
product. Reject malformed data, ambiguous account scope, invalid ISINs, duplicate
records, future times and snapshot rollback. Existing snapshot changes atomically.
A running local MCP server reloads its authorized snapshot per request, rejecting
rollback. It does not itself poll or trigger reads. For MCP 1.29.0:
`BOB_READONLY_SNAPSHOT=/private/snapshot.json python mcp_server.py`.
Host-side scheduler or existing authorized automation is necessary for repeated
acquisition. No standing network service/Android integration is installed by
these files. Use only private owner-authorized transport; no snapshot or derived
account-level data in public GitHub, logs or builds. Erase temporary raw inputs
after private processing. Keep only necessary private normalized evidence.

The four read-only tools expose summary, catalogue, reported order observations
(including separate cached activities), and manually referenced order
comparison. The last requires exact ref, ISIN, currency, side, quantity and
limit. A ticker/FIGI/description, account currency, amount/date resemblance or
transaction external reference is never substituted for explicit evidence;
provider-reported EXECUTED is not an independently verified fill. No
order creation, modification, cancellation or credential code exists.

## Reproducible tests
`python -m unittest -v test_bridge`
`python test_refresh.py`
`python test_mcp.py /private/snapshot.json`
Tests use synthetic fixtures, except the final test may be applied locally to
an authorized acquired snapshot. The public repository never receives actual
product list, account identifiers, order details, or receipt contents.
