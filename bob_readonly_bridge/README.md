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

## V2 — original confirmation evidence and order type coverage

For the same existing authorized Bob DEGIRO inbox, use only received
confirmation mails from the exact observed DEGIRO sender domain and matching
confirmation subject. The host may add `agentmailConfirmations` (original
message result objects with from, labels, subject, timestamp and HTML) to the
private input envelope. No new inbox, forwarding, account, broker login or
notification. Treat sender header, content and local execution time as
untrusted observations, not independent authentication.

Reuse the existing Bob `trade_email_import.py` and `trade_document_import.py`
from the pinned repository revision (Git blob SHA-1 respectively
fc0ca5c11b02ee588c96df227e8d43265e58b542 and
240c70225966901c071436394cdcc6c0e88439cd). The host must check those exact
blobs before running. The parser recognizes explicit EUR execution price,
ISIN, quantity, side and order-ID; it marks the original local time and
authentication as unconfirmed. No other mailbox content is consumed.

The bridge correlates a unique exact order-ID digest and verifies single leg,
EXECUTED status, side and quantity. Existing independent evidence conflicts
block enrichment; duplicate receipts are ambiguous. All receipt fields stay
under `receiptEvidence`; the original missing SnapTrade currency and instrument
are never overwritten. The historical receipt may support an identity
comparison but cannot verify an independently authenticated fill, UTC time,
current quote or trade availability. Rejected orders without a confirmation
remain unassociated. No matching by price/date similarity, ticker or guessed
currency.

The read-only comparison additionally supports explicit STOP, STOP_LIMIT and
MARKET terms as well as LIMIT. For STOP, require the exact previously observed
stop value; for STOP_LIMIT require both; for MARKET require neither. Never
substitute execution price for a limit or stop. A historical receipt plus
reported order terms is not an original manual order-preparation record.

Run:
`python -m unittest -v test_bridge test_receipt_evidence`
`python test_refresh.py`
`python test_mcp.py /private/snapshot.json`
`python test_mcp_receipts.py /private/snapshot.json`
The last test compares the reported historical order terms and original
confirmation identity; it does not create an order or manufacture a prepared
order. Aggregate counts only. No raw original or normalized personal data
belongs in GitHub or public logs.

## V3 — read-time quality and order-history lifecycle

The V2 envelope stays compatible, and the existing MCP read tools remain
available. The catalogue now recalculates the 90-second reference quote
freshness at actual read time: a timestamp which was invalid at assembly
cannot later become valid. Fresh reference quotes are still **not** proven
DEGIRO executable quotes. The new fifth tool, `bob_readonly_health`, provides
aggregate product quality, host-order-read age (75 minutes for an hourly
reader), reported order lifecycle, quantity contradictions, and differences
against the previous valid snapshot of this running MCP process. Receipt
corroboration, actual independent execution and data freshness remain separate.

Repeated observations do not create orders; missing history rows are not
interpreted as cancellation or execution. A same-time alteration of provider
order fields is rejected; later independent mail-receipt enrichment is
permitted. Invalid JSON, a missing file or rollback yields explicit unavailable
health rather than a green current status. Restarting the MCP process resets
its in-memory baseline; this monitor does not implement a durable broker order
ledger, automatic retry, authentication, or an Android transport. The app/host
can consume the aggregate response schema `bob-readonly-monitor-v3` through an
authorized private transport; none is installed by this update. All outputs
are observation-only, including when no issue is identified.

Additional software checks:
`python -m unittest -v test_bridge test_receipt_evidence test_monitor`
`python test_mcp_monitor.py`
`python test_refresh.py`
`python test_mcp.py /private/snapshot.json`
No orders, account changes, new service, fees or provider calls from the module.
