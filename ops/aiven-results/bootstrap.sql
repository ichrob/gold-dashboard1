BEGIN;
DO $guard$
BEGIN
  IF current_database() <> 'bob_results' THEN
    RAISE EXCEPTION 'Expected the dedicated bob_results database';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_roles WHERE rolname = 'bob_results_writer' AND rolcanlogin
      AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
  ) THEN
    RAISE EXCEPTION 'Expected the limited bob_results_writer login';
  END IF;
END
$guard$;

REVOKE ALL ON DATABASE bob_results FROM PUBLIC;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE bob_results TO bob_results_writer;
CREATE SCHEMA bob_evidence;
REVOKE ALL ON SCHEMA bob_evidence FROM PUBLIC;

CREATE TABLE bob_evidence.results (
  kind text NOT NULL CHECK (kind IN ('simulation', 'research', 'monitoring')),
  source_key text NOT NULL CHECK (length(source_key) BETWEEN 1 AND 240),
  source_revision text NOT NULL CHECK (length(source_revision) BETWEEN 1 AND 240),
  observed_at timestamptz NOT NULL,
  payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'
                                AND octet_length(payload::text) <= 262144),
  stored_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (kind, source_key, source_revision)
);

GRANT USAGE ON SCHEMA bob_evidence TO bob_results_writer;
GRANT SELECT ON bob_evidence.results TO bob_results_writer;
GRANT INSERT (kind, source_key, source_revision, observed_at, payload)
  ON bob_evidence.results TO bob_results_writer;
COMMIT;
