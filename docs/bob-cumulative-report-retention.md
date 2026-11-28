# Cumulative reports and retention

Owner requirement (28 November 2026): remove older reports promptly if their complete information is carried forward. Keep the latest and previous cumulative report, and retain an additional 24 hours after each report is superseded.

## Verified starting point

- `strategy_lab_store.py` stores complete daily walk-forward reports and accepted revisions, including distinct replay references. Its historical list contains metadata, not a full cumulative report.
- `gold_research_daily.py` stores immutable daily reports and advances forwardReview from a previous report. That does not establish that every prior field, original observation, or independent simulation result survives.
- The existing storage coordination #1329, independent backup/restore requirements, #1726 maintenance and #2224 archive work remain authoritative for existing rows. Never delete those rows based on this new module or a date alone.

## New storage model

The isolated `cumulative_report_store.py` uses five separate families: research, diagnostics, studies, simulations, improvements. Stable source identity, timestamps, versions, and exact record content must be mapped by a reviewed family-specific adapter. A changed record is a separate revision. Only byte-identical canonical records with matching identity are deduplicated.

A cumulative report is a generation marker, not another copy of all previous JSON. Each immutable entry is stored once per family; the fixed generation selects all earlier entries. New batches are bounded to 64 records / 256 KiB; individual entries to 16 KiB. Larger records need a verified, reconstructable family-specific format, not truncation. The reader returns bounded pages and verifies content hashes. Repeated identical batches do not create another report.

The retention function is off by default. After at least three committed generations, it locks the stream, verifies actual record counts for both retained generations, keeps the two newest markers, and removes at most 32 older markers at a time only after 24 hours from supersession. Shared immutable content is never removed by this function. This protects report content from redundant envelope deletion, but the two markers share a library and are **not an independent disaster recovery backup**.

## Activation order

1. Exact PR CI and isolated PostgreSQL tests, then select one family and implement its source adapter and complete reader. Compare source identities, exact original fields, record count, chronological/version semantics, and output parity. No original source payload may be omitted or truncated.
2. Confirm fresh independent recoverability including the new normalized tables and a bounded resource baseline. Review actual storage cost: do not keep a second permanent full copy of existing history. Use a small migration pilot, with an explicit reversible source-reference path only after complete readback and independent recovery evidence.
3. Integrate append and retention with an existing scheduled storage workflow, no additional worker. Default disabled. Use a single bounded prune pass per family per maintenance window; on any mismatch or failed transaction leave the data intact. Verify before/after logical bytes and provider physical bytes separately.
4. Extend to the other families only after individual adapter parity. Distinct original trades, simulation evidence, market data, source permissions, replay packages, audit records, and independent backups are outside this envelope-pruning scope.

No production schema, migration, deletion, paid resource, deployment, or savings is claimed by this draft.

## First concrete family adapter: daily intraday research

`cumulative_intraday_report.py` maps the actual six source columns of `bob_intraday_research_daily` (day, version, calculated_at, input_sha, status, complete report). It preserves the date/version/clock/fingerprint and all JSON fields in a content-verified manifest. Unchanged sections are split into bounded immutable chunks with content identity, so repeated sections can share storage across report days, not just identical retries. A reader reconstructs one selected manifest and its exact referenced chunks from a retained generation in a repeatable read-only snapshot, rather than loading the entire library. Hash, metadata, missing chunk, extra chunk and byte-budget failures do not permit deletion. The isolated PostgreSQL regression compares the complete source and reconstructed rows across three generations and verifies that removing an obsolete marker does not lose earlier report contents. The source rows are never mutated in this adapter. Live deployment requires source inventory/parity, independent recoverability, an agreed reference migration, and measurements (including actual storage overhead from chunks/manifests), not just the number of shared entries.

## Read-only size preview

The new `cumulative_intraday_report_preview.preview` compares up to seven latest original reports in one bounded read-only consistent transaction. Each report is reconstructed and checked, then discarded from the sample memory. Only aggregate counts and byte measurements survive; no raw report contents leave the function. It reports original canonical JSON bytes, actual PostgreSQL column bytes and normalized unique versus non-shared serialized entry bytes separately. The normalized figures exclude table/index/TOAST and marker overhead and do not predict physical disk recovery. A failed source or parity check invalidates the whole preview. No production caller or schema change is added. Direct external Render SQL is blocked by the existing private allowlist; do not open it. After CI, integrate the preview into the existing private storage diagnostic path, not a new polling worker, and measure before authorizing any migration or deletion.

## Clarified owner rule: redundancy is not an archive task

Do not make a new backup or transfer a redundant copy merely in order to delete it. Exact duplicate entries are rejected at append; obsolete cumulative markers older than 24 hours can be deleted directly, after checking each candidate's prefix count and both retained generations, without any extra copy. The original shared entry library remains unchanged. This rule applies only where redundancy has been proven in the actual representation. The existing protected strategy revision and simulation evidence tables can contain independently dated and versioned facts; they are not classified as redundant by matching age, title, or selected summary fields. For a migration of unique information, existing recovery requirements still apply; they are not a prerequisite for removing a proven duplicate marker.
