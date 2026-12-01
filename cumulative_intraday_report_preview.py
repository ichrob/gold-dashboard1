"""Bounded read-only estimate of intraday report deduplication.

Measure canonical JSON and normalized serialized entry bytes separately from
PostgreSQL stored column bytes. No mutation, persistence, external provider,
scheduler or raw report output. Not a physical-volume savings proof.
"""
from datetime import date

import cumulative_intraday_report as adapter
import cumulative_report_store as store

MAX_REPORTS = 7

_IDENTITIES_SQL = """SELECT run_day,version,pg_column_size(report)
    FROM bob_intraday_research_daily
    ORDER BY run_day DESC,version DESC LIMIT %s"""


def preview(conn, *, limit=MAX_REPORTS):
    if type(limit) is not int or not 1 <= limit <= MAX_REPORTS:
        raise ValueError("invalid preview limit")
    store._require_idle(conn)
    unique = {}
    source_json = 0
    source_stored = 0
    normalized_separate = 0
    entries_total = 0
    first_day = last_day = None
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            store._limits(conn)
            identities = conn.execute(_IDENTITIES_SQL,(limit,)).fetchall()
            if len(identities)>limit:
                raise ValueError("preview bound exceeded")
            for day,version,stored_bytes in identities:
                if type(day) is not date or type(stored_bytes) is not int or stored_bytes<1:
                    raise ValueError("invalid source metadata")
                row = adapter.read_source(conn,day,version)
                if row is None or row[:2]!=(day,version):
                    raise ValueError("source row unavailable")
                digest,entries = adapter.pack(row)
                if adapter.unpack(digest,entries)!=row:
                    raise ValueError("source parity failed")
                source_json += len(adapter._json(row[-1]))
                source_stored += stored_bytes
                encoded = store._entries(entries)
                for key,raw in encoded.items():
                    size = len(raw.encode("utf-8"))
                    if key in unique and unique[key]!=size:
                        raise ValueError("entry size mismatch")
                    unique[key] = size
                    normalized_separate += size
                entries_total += len(encoded)
                first_day = day if first_day is None else min(first_day,day)
                last_day = day if last_day is None else max(last_day,day)
                # Only integer byte counts and digests survive the iteration.
                del row,entries,encoded
        normalized_unique = sum(unique.values())
        return {"status":"sampled" if identities else "empty",
                "readOnly":True,"sourceRows":len(identities),
                "firstDay":first_day.isoformat() if first_day else None,
                "lastDay":last_day.isoformat() if last_day else None,
                "sourceCanonicalReportBytes":source_json,
                "sourcePostgresColumnBytes":source_stored,
                "normalizedWithoutSharingBytes":normalized_separate,
                "normalizedSharedEntryBytes":normalized_unique,
                "duplicateEntryReferences":entries_total-len(unique),
                "normalizedEntryBytesLessThanSourceJson":bool(identities) and normalized_unique<source_json,
                "scope":"serialized-entry-estimate-excludes-row-index-toast-and-marker-overhead",
                "physicalBytesFreed":None,"deletionAuthorized":False}
    except Exception:
        return {"status":"unavailable","readOnly":True,
                "physicalBytesFreed":None,"deletionAuthorized":False}
