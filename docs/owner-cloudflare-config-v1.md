# Owner Cloudflare configuration v1

This optional diagnostic contract describes the configuration observed by the
existing authenticated Source State Worker. It is read-only metadata, not a
ledger, scheduler, market-source, model-execution, paper-profit or order proof.
It adds no fetch, SQL statement, persistent write, timer or provider binding.

## Producer and existing transport

Only a successful, authenticated `POST /v1/status-views` with `op: "read"`
adds `_ownerCloudflareConfig` beside the existing report keys. Save operations,
unauthorized requests and failed reads do not manufacture an observation.
The value has exactly these fields and is at most 1,024 UTF-8 bytes:

```json
{
  "schemaVersion": 1,
  "source": "cloudflare-source-state",
  "scope": "dispatcher-configuration",
  "readOnly": true,
  "realOrders": false,
  "observedAt": "2026-12-09T12:00:00.000Z",
  "classicDispatchEnabled": false,
  "classicWriterBound": false
}
```

The example is synthetic. `observedAt` is the Worker's actual configuration
observation time at that response, never the time of a supposed Classic tick.
`classicDispatchEnabled` is exactly `env.CLASSIC_CAMPAIGN_ENABLED === "1"`.
`classicWriterBound` means the actual `CLASSIC_WRITER` binding has a callable
`fetch`. It does not prove token readiness, the other Worker's configuration,
reachability, successful scheduling or a completed financial calculation.
Secrets, service URLs, account identifiers and binding contents are excluded.

The existing `status_views.rpc` read owner observes this optional field before
the existing report filter discards unrelated keys. Joining an existing Future
does not create another observation or replace the original clock. Metadata
errors never change the ordinary status result or an acknowledged upload.
Missing or malformed metadata is explicitly unavailable; it cannot retain an
old affirmative configuration. A read failure also cannot refresh old data.
An older outstanding read cannot replace a newer read's accepted result.

## Existing device acknowledgement

After the existing DB context completes, the matching successful regular
device-report acknowledgement may include `ownerCloudflareConfig`. The same
projection may appear in the existing private Android diagnostic status.
The ACK itself never fetches Cloudflare. Without a natural successful status
read in that Push process, the projection is unavailable.

The ACK value is at most 1,024 UTF-8 bytes and has exactly this shape:

```json
{
  "schemaVersion": 1,
  "source": "cloudflare-source-state",
  "scope": "dispatcher-configuration",
  "readOnly": true,
  "realOrders": false,
  "limits": {"reportMaxAgeMs": 30000},
  "observation": {
    "state": "observed",
    "reason": null,
    "observedAt": "2026-12-09T12:00:00.000Z",
    "classicDispatchEnabled": false,
    "classicWriterBound": false
  }
}
```

`limits.reportMaxAgeMs` is taken from the actual existing Python
`status_views.TTL["android-diagnostic-status"]`, converted to milliseconds.
It is the evidence display lifetime, not a Classic trading or source rule.
It must be an integer in `[1, 86400000]`; no client default is substituted.
The current existing TTL is 30 seconds. The overall ACK remains bounded by
the existing 8,192-byte limit, including the product-evidence projection.

All schema integers and booleans are exact types: strings, fractional numbers
and booleans used as integers are invalid. Unknown fields are rejected. Times
are ASCII RFC3339, at most 40 characters, with uppercase `T` and `Z` or a valid
numeric offset (hours 00–23, minutes 00–59), and optional 1–9 fractional digits.

An observed value has a valid original `observedAt`, `reason: null` and two
actual booleans. It makes no statement about whether a configuration is good
or whether a job ran. Both `true` and `false` are facts only while observed.

An unavailable value has `state: "unavailable"`, a closed reason, a valid
original time or `null`, and **both configuration booleans set to `null`**.
Closed reasons are `not-observed`, `source-unavailable`, `invalid-evidence`,
`source-stale`, `source-future`, and `clock-changed`. Unavailability must never
be displayed as a confirmed disabled configuration. Valid server limits can
remain readable independently of unavailable configuration facts.

Age is measured against the original Worker time. Age exactly equal to the
limit remains in range; age greater than the limit is stale. A future source
time is unavailable. A once-expired or future observation cannot revive when
the local clock moves backwards or the same source receipt is reread. Use
monotonic process time alongside wall time and bound all process-local state.

## Native storage and display

Only the current pairing, the current outbox item and its exactly matching
successful regular ACK can update this metadata. Use the existing private
diagnostic preferences and their existing lock/editor; no extra network,
job, public export of raw JSON, or polling while a menu is open.
Missing or invalid optional metadata clears previous metadata and limits.
As with the existing product projection, process/boot/monotonic context changes
must conservatively invalidate observation facts rather than redate them.

The central `Mehr → Sperrenverwaltung` catalog shows technical, read-only
entries: original configuration observation and display lifetime, the Classic
dispatch flag, and the presence of the Worker binding. German wording must
identify this as observed Dispatcher-Konfiguration, not successful Classic
execution, all Cloudflare settings, healthy scheduling or current market data.
The existing copied owner report carries the same human-readable scope.

## Acceptance

Shared examples are in `testdata/owner_cloudflare_config_v1.json` and are
explicitly synthetic. Server and native tests use the same wire contract.
Additional tests cover read-owner ordering, clock rollback, expired data,
missing/malformed optional metadata, actual ACK identity/pairing gates,
configuration errors not breaking ordinary reads, unchanged SQL/fetch counts,
the shared-fixture build input and the total existing ACK size bound.

Deployment acceptance requires the existing Source State Worker, both existing
server services and the signed native release to contain their reviewed
changes. A dated live configuration observation proves this diagnostic path
only. Natural Classic execution and actual Samsung UI acceptance remain
separate facts and must not be inferred from passing tests or a published APK.
