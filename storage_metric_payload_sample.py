"""Operator-only bounded read-only sample of recent metric originals.

No runtime hook, DDL, archive access, or raw payload output. The supplied
connection must be idle and dedicated to this read-only transaction.
"""
import time
from storage_metric_payload_benchmark import benchmark

HOURS = 6
WINDOW_MS = HOURS * 3600 * 1000
PAGE_ROWS = 64
FAMILIES = ('display', 'dmi', 'product', 'trade', 'other')
SQL = """WITH page AS MATERIALIZED (
    SELECT version, scope, bar_at, checked_at, payload
    FROM bob_metric_checks
    WHERE checked_at >= %s AND checked_at < %s
    ORDER BY checked_at DESC LIMIT 64
)
SELECT version, scope, bar_at, checked_at,
       CASE WHEN octet_length(payload::text) <= 65536 THEN payload ELSE NULL END
FROM page"""


def sample(conn, *, now_ms=None):
    """Four nonoverlapping recent six-hour windows; not random or full coverage."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if type(now_ms) is not int or now_ms <= 4 * WINDOW_MS:
        raise ValueError('invalid sample clock')
    if not conn.autocommit:
        raise ValueError('dedicated autocommit connection required')
    windows = []
    rows = []
    try:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            conn.execute("SET LOCAL statement_timeout = '2s'")
            conn.execute("SET LOCAL lock_timeout = '500ms'")
            for i in range(4):
                end = now_ms - i * WINDOW_MS
                start = end - WINDOW_MS
                page = conn.execute(SQL, (start, end)).fetchall()
                if len(page) > PAGE_ROWS:
                    raise ValueError('sample limit exceeded')
                rows.extend(page)
                windows.append({'startMs': start, 'endMsExclusive': end,
                                'rows': len(page), 'atLimit': len(page) == PAGE_ROWS})
        grouped = {k: [] for k in FAMILIES}
        for row in rows:
            family = row[1].split(':', 1)[0] if isinstance(row[1], str) else 'other'
            grouped[family if family in FAMILIES else 'other'].append(row)
        return {'status': 'sampled' if rows else 'empty', 'readOnly': True,
                'scope': 'four-recent-bounded-time-pages-not-representative',
                'windows': windows, 'total': benchmark(rows),
                'families': {k: benchmark(v) for k, v in grouped.items()},
                'physicalBytesFreed': None, 'productionWriterChanged': False}
    except Exception:
        # No partial window result or exception text that could reveal data.
        return {'status': 'unavailable', 'readOnly': True,
                'physicalBytesFreed': None, 'productionWriterChanged': False}
