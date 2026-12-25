# Bob Python / Connector / MCP — isolated fixture laboratory

Reviewed Bob source base: `f9131ac4c27a512e19eda4038f15c3529bd32282`.

This new standalone executable uses the **existing** `degiro_sandbox.run`,
`PaperAdapter` and `vollautomatisch_engine` from Bob. It does not alter the
web server, production MCP, Android applications, database, Render configuration,
or existing trading/identity permissions.

## Start and reproduce

Python 3.12 and the local MCP SDK (tested 1.29.0) are required for the stdio test.
No broker account, paid provider or secrets are needed. The SDK is already
available in the test environment; do not install the web/Render requirements
to run this lab.

```sh
python -m unittest -v test_bob_connector_lab test_vollautomatisch_engine test_broker_bridge \
 test_degiro_sandbox.SandboxTests.test_replay_and_duplicate_protection \
 test_degiro_sandbox.SandboxTests.test_retry_after_sale_never_reopens \
 test_degiro_sandbox.SandboxTests.test_conflicting_key_and_stop_loosening \
 test_degiro_sandbox.SandboxTests.test_invalid_events_do_not_mutate \
 test_degiro_sandbox.SandboxTests.test_receipts_cannot_mutate_internal_state
```

MCP clients on the same local machine can start the dedicated process with
`python bob_connector_lab_mcp.py` (stdio only). The four tools are
`bob_lab_status`, `bob_lab_catalog`, `bob_lab_replay`, `bob_lab_matrix`.
No live broker method, arbitrary command or separate confirmation tool is exposed.
An in-process Python audit hook also rejects socket connect/bind, name resolution
and child process launch in the MCP process; this is defense in depth, not a
general-purpose OS sandbox.

## Scope and evidence

* The fixture product contract checks exact fictional ID, ISIN and currency.
  EUR/CHF mapping never converts or approves actual quotes.
* Bob's existing four fixed scenarios (target, stop gap, trailing and stale)
  are exercised for the eight real **account labels** taken from
  `paper_classic_accounts.py` and one Aurum fixture label. All use the same
  fixed simulation engine. This is routing/label isolation, not execution of
  the eight actual strategies or Aurum proprietary logic.
* Existing paper adapter tests cover duplicated/conflicting keys, invalid and
  oversold events, stop loosening and copy isolation.
* Actual MCP SDK stdio client initialized the server, listed all tools, called
  all four and received errors for an unavailable order-confirmation operation
  and invalid profile/scenario arguments.
* Bob already pins degiro-connector 3.0.36. The lab reads package version metadata
  only, and does not import/instantiate the broker client.
* The local package was not installed. A bounded binary-only download attempt
  failed (no matching distribution available to this environment's package index).
  Runtime compatibility of the actual SDK was not verified. The synthetic
  contract is Bob's internal contract, **not** DEGIRO's wire protocol or proof
  of actual product availability. No broker credentials were used.
* 36 unit/integration regression cases passed locally, plus 36 scenario/profile
  combinations included in the tests. The unrelated web route test in the
  original sandbox suite was not run (not modified); no full-repo CI ran.

The branch is additive, not merged. No Render deployment, APK change,
cloud runner, authenticated account access or live order was initiated.
Treat the fixture acceptance as passed, the actual connector compatibility
and any account/broker authorization as **not verified**. DEGIRO's published
terms prohibit automated trading; a sanctioned broker interface would be
needed for real automated orders.

## V2: original package model compatibility

The V1 receipt above records the previous local run. V2 adds the fifth local
MCP tool `bob_lab_sdk_model_probe`: it imports only SDK data models when the
pinned package is installed, constructs fixed fictional read-model objects,
and reports three booleans for portfolio, open-orders and warrants-search
schema compatibility. No broker API client, account/session creation, live
requests or order method is implemented or invoked.

The isolated branch-only GitHub Actions workflow uses a standard public-repo
Linux runner, pinned original wheel SHA-256, no checkout credentials, no cache
or deployment, and an unprivileged network namespace with a clean environment
for tests. If the package is absent, incompatible, the namespace cannot be
created or the real MCP probe does not return all three passing checks, the
mandatory SDK test fails. No test results may be inferred from the workflow
definition; only the completed run is evidence. The V1 36-case local suite
also passed again with the fifth tool present but the SDK absent locally.

### Verified V2 result (25 December 2026)

Original wheel SHA-256 verified; package 3.0.36 installed; dependency check
passed. The real MCP client received all three model checks as true and the
36 regression cases passed in the network-isolated run. This is acceptance of
the isolated read-model and synthetic simulation scope, not broker connectivity
or live trading. See [run 51748604320](https://github.com/ichrob/gold-dashboard1/actions/runs/51748604320)
and the machine-readable `bob_connector_lab_v2_acceptance.json`.
