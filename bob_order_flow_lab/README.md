# Bob shared offline order flow V1
A synthetic local Budget contract shared between Python/MCP, the Handy source candidate and the Owner review candidate. No DEGIRO connectivity, login, actual product, broker orders, sign keys, callbacks, APK distribution or server deployment.

- Python/MCP: fixed order preparation, exact currency and minor units, automatic paper execution, five simulated observation outcomes. Only an artificial filled event reaches the existing paper adapter. Duplicate replay verified.
- Handy candidate: checks the fixed local preparation and records the local proof only after its existing verified local button click. Existing verified app-to-app receipt keys are preserved. No changes to external accessibility interaction.
- Owner review candidate: checks preparation and proof, never authorizes a real order. It is not wired into the installed Owner APK; copy the generic Java contract and reviewer into the private Owner source project during a separately verified build.
- SHA-256 detects inconsistencies, not authenticity. It is a deterministic test marker, not a signed receipt or a DEGIRO transaction identifier. All observations are synthetic. Neither a paper click nor an app result establishes actual broker execution.
- Test: `python -m unittest -v test_bob_order_flow test_bob_connector_lab`. Java 21 compiler required for cross-language tests. CI also checks pinned original Connector SDK read models and existing paper engine regressions. The Lab MCP is stdio-only in an isolated process.
- No release, signing, Main merge or phone installation performed by this lab.
