CREATE TABLE IF NOT EXISTS bob_repairs_v1(id TEXT PRIMARY KEY,kind TEXT NOT NULL,code TEXT NOT NULL,at REAL NOT NULL,received REAL NOT NULL);
CREATE INDEX IF NOT EXISTS bob_repair_clock ON bob_repairs_v1(at DESC,id DESC);
CREATE INDEX IF NOT EXISTS bob_repair_latest ON bob_repairs_v1(received DESC,id DESC);
CREATE INDEX IF NOT EXISTS bob_repair_code ON bob_repairs_v1(code,kind,at);
CREATE INDEX IF NOT EXISTS bob_delivery_trace ON bob_operations_v1(json_extract(event,'$.traceId')) WHERE stage='push-delivery';
