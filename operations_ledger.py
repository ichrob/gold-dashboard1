"""Private Cloudflare operations ledger. Authenticated caller validates event shapes."""
from datetime import datetime, timezone
import time
from operational_journal import call

URL = 'https://bob-source-state.robsimon.workers.dev/v1/ledger'


def query(op, **args):
    return call(URL, {'op': op, **args})


def clock(value):
    return datetime.fromtimestamp(value, timezone.utc)


def delivery_page(args):
    rows = query('delivery-page', start=datetime.fromisoformat(args['start']).timestamp(),
                 end=datetime.fromisoformat(args['end']).timestamp(), offset=args['offset'])
    return [(r['id'], clock(r['received']), r['payload']) for r in rows]


def receipts(keys):
    return [(r['id'], r['rid'], r['state'], clock(r['received']))
            for r in query('receipt-keys', ids=list(keys))]


def write_repair(value):
    from bob_repair_store import validate
    uid, kind, code, when = validate(value)
    row = dict(type='repair', id=uid, kind=kind, code=code, received=time.time(),
               at=datetime.fromisoformat(when).timestamp())
    saved, = query('repair-put', rows=[row])
    return {'ok': True, 'stored': saved}


def summary():
    from bob_repair_store import format_summary
    packet = query('repair-summary')
    return format_summary({row['kind']: row['n'] for row in packet['totals']},
                          [(r['kind'], r['code'], clock(r['at'])) for r in packet['last'][:12]])


def details():
    packet = query('repair-summary')
    return {'status':'observed','bounded':True,'emptyMeans':'no-stored-observations',
            'items':[{'at':clock(r['at']).isoformat(), 'recordedAt':clock(r['received']).isoformat(),
                      'kind':r['kind'], 'code':r['code']} for r in packet['last']]}


def legacy_health(conn):
    recoveries = query('recoveries')
    if not recoveries:
        return []
    # Only legacy health observations still reside in SQL. For post-cutover
    # recoveries the indexed stage/time range is empty.
    return conn.execute("""SELECT e.code,e.kind,to_timestamp(e.at),
        count(*) FILTER (WHERE h.payload->>'evidenceVersion'='2' AND h.payload->'goodCodes' ? e.code),
        count(*) FILTER (WHERE h.payload->'badCodes' ? e.code),max(h.observed_at),min(h.observed_at),e.recurrences
        FROM jsonb_to_recordset(%s::jsonb) AS e(id text,code text,kind text,at double precision,recurrences bigint)
        LEFT JOIN bob_diagnostic_history h ON h.stage='health' AND h.observed_at>e.at
        AND (h.payload->'goodCodes' ? e.code OR h.payload->'badCodes' ? e.code)
        GROUP BY e.id,e.code,e.kind,e.at,e.recurrences ORDER BY e.at DESC,e.id DESC,e.code,e.kind""", (__import__('json').dumps(recoveries),)).fetchall()
