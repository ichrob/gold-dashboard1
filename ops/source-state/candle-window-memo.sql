CREATE TABLE IF NOT EXISTS bob_candle_window_memo_v1 (
  source_key TEXT PRIMARY KEY,
  revision INTEGER NOT NULL,
  payload TEXT NOT NULL
);
