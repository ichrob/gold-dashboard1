"""Frozen research inputs and source: no provider refetch, no archived-code execution."""
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import zlib
import strategy_lab
import research_learning
import candle_revision_selection as candle_selection

VERSION = 'bob-research-replay-v1'
FILES = ('strategy_lab.py','research_learning.py','research_self_review.py')
MAX_RAW = 8_000_000
MAX_COMPRESSED = 500_000


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def sources():
    return {name:Path(__file__).with_name(name).read_text() for name in FILES}


def make(rows, previous, day, checkpoint, report):
    package=dict(version=VERSION,scope='historical-and-forward-reference-research',
        day=day,checkpoint=checkpoint,rows=rows,previous=previous,expected={k:v for k,v in report.items() if k!='replay'},
        sources=sources(),python=platform.python_version(),build=os.environ.get('RENDER_GIT_COMMIT','unknown'),
        costBpsPerSide=report.get('costBpsPerSide',strategy_lab.COST_BPS_PER_SIDE))
    # The selector is small enough to regenerate from an old immutable envelope.
    # Capture its identity before publishing so future corrections cannot change it.
    package['candleSelectionSha256'] = candle_selection.digest(candle_selection.capture(rows))
    raw=canonical(package);compressed=zlib.compress(raw,9)
    if len(raw)>MAX_RAW or len(compressed)>MAX_COMPRESSED:raise ValueError('Replay package too large')
    return dict(id=hashlib.sha256(raw).hexdigest(),data=base64.b64encode(compressed).decode(),encoding='zlib-base64')


def unpack(envelope):
    if not isinstance(envelope,dict) or envelope.get('encoding')!='zlib-base64':raise ValueError('Invalid replay package')
    data=envelope.get('data')
    if not isinstance(data,str) or len(data)>4*((MAX_COMPRESSED+2)//3):raise ValueError('Replay package too large')
    compressed=base64.b64decode(data,validate=True)
    if len(compressed)>MAX_COMPRESSED:raise ValueError('Replay package too large')
    decoder=zlib.decompressobj();raw=decoder.decompress(compressed,MAX_RAW+1)
    if len(raw)>MAX_RAW or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:raise ValueError('Invalid compressed replay')
    if hashlib.sha256(raw).hexdigest()!=envelope.get('id'):raise ValueError('Replay checksum mismatch')
    package=json.loads(raw)
    if package.get('version')!=VERSION or set(package.get('sources',{}))!=set(FILES):raise ValueError('Invalid replay schema')
    return package,compressed


def replay(envelope, *, external_rows=None):
    package,_=unpack(envelope)
    # Never execute code delivered by a request or loaded from the database.
    # For an older engine, use the matching reviewed Git revision offline.
    if package['sources']!=sources():raise ValueError('Matching reviewed engine required')
    rows = package['rows'] if external_rows is None else external_rows
    if external_rows is not None and not isinstance(rows, list):
        raise ValueError('External replay rows must be an ordered list')
    if external_rows is not None and canonical(rows) != canonical(package['rows']):
        return dict(matches=False, inputsMatch=False, resultCompared=False,
                    expectedRows=len(package['rows']), externalRows=len(rows))
    report=strategy_lab.run(rows,cost_bps=package['costBpsPerSide'])
    report=research_learning.enrich(report,rows,package['previous'],day=package['day'])
    report['learningCycle']['checkpoint']=package['checkpoint']
    result = dict(matches=canonical(report)==canonical(package['expected']), report=report)
    if external_rows is not None:
        result.update(inputsMatch=True, resultCompared=True, externalRows=len(rows))
    return result


def external_selection(envelope, *, publish=False):
    from cloudflare_candle_history_r2 import exchange
    package, _ = unpack(envelope)
    selector_id = package.get('candleSelectionSha256')
    if publish or selector_id is None:
        selection = candle_selection.capture(package['rows'])
        derived = candle_selection.digest(selection)
        if selector_id is not None and selector_id != derived:
            raise ValueError('Captured candle selection differs')
        selector_id = derived
        if publish:
            exchange('snapshots', selector_id, candle_selection.encode(selection))
    # exchange checks the object hash on every read.
    return selector_id, json.loads(exchange('snapshots', selector_id))


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS bob_research_replays (
        id TEXT PRIMARY KEY, day DATE NOT NULL, recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        package BYTEA NOT NULL, row_count INTEGER NOT NULL, engine_version TEXT NOT NULL,
        scope TEXT NOT NULL)""")
    conn.execute('CREATE INDEX IF NOT EXISTS bob_research_replays_day ON bob_research_replays(day DESC,recorded_at DESC)')


def save(conn,envelope,day,report):
    package,compressed=unpack(envelope)
    expected={k:v for k,v in report.items() if k!='replay'}
    if package['day']!=str(day) or canonical(package['expected'])!=canonical(expected):raise ValueError('Replay/report mismatch')
    if package['sources']!=sources():raise ValueError('Replay engine mismatch')
    if replay(envelope)['matches'] is not True:raise ValueError('Replay result mismatch')
    if os.environ.get('BOB_SOURCE_D1_TOKEN'):
        # Preserve the original research package if the external mirror is temporarily offline.
        # The same immutable selector can be republished from the stored replay on retry.
        from urllib.error import URLError
        try:
            external_selection(envelope, publish=True)
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            print('BOB_CANDLE_SELECTION_MIRROR_PENDING', envelope['id'], type(exc).__name__, flush=True)
    conn.execute("""INSERT INTO bob_research_replays(id,day,package,row_count,engine_version,scope)
        VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (envelope['id'],day,compressed,len(package['rows']),report['version'],package['scope']))


def read(conn,identity):
    if not isinstance(identity,str) or len(identity)!=64 or any(c not in '0123456789abcdef' for c in identity):raise ValueError('Invalid replay ID')
    row=conn.execute('SELECT package FROM bob_research_replays WHERE id=%s',(identity,)).fetchone()
    if not row:return dict(status='not-found',readOnly=True)
    envelope=dict(id=identity,data=base64.b64encode(bytes(row[0])).decode(),encoding='zlib-base64')
    unpack(envelope)
    return dict(status='observed',readOnly=True,replay=envelope)


def diagnostics(conn):
    rows=conn.execute('SELECT id,day,recorded_at,row_count,engine_version,scope FROM bob_research_replays ORDER BY day DESC,recorded_at DESC LIMIT 5').fetchall()
    size=conn.execute('SELECT pg_total_relation_size(%s::regclass),pg_database_size(current_database())',
                      ('bob_research_replays',)).fetchone()
    return dict(status='observed' if rows else 'no-records',readOnly=True,automaticExpiry=False,
        archiveBytes=size[0],databaseBytes=size[1],
        items=[dict(id=i,day=str(d),recordedAt=str(at),candles=n,engineVersion=v,scope=s) for i,d,at,n,v,s in rows])


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('envelope', type=Path)
    parser.add_argument('--external-rows', type=Path,
                        help='Ordered JSON input array from the independent archive reader')
    parser.add_argument('--expected-id', help='Independently pinned replay ID')
    parser.add_argument('--archive-series', choices=('xaus/1h', 'biquote/1h'))
    parser.add_argument('--archive-manifest')
    parser.add_argument('--as-of')
    parser.add_argument('--publish-selection', action='store_true')
    args = parser.parse_args()
    archive_mode = any((args.archive_series, args.archive_manifest, args.as_of, args.publish_selection))
    if archive_mode and (not all((args.archive_series, args.archive_manifest, args.as_of, args.expected_id)) or args.external_rows):
        parser.error('Archive selection requires series, manifest, as-of and expected ID')
    envelope = json.loads(args.envelope.read_bytes())
    envelope = envelope.get('replay', envelope)
    if args.expected_id is not None and args.expected_id != envelope.get('id'):
        parser.error('Unexpected replay ID')
    if archive_mode:
        from datetime import datetime
        from urllib.request import build_opener
        from bob_auth import NoRedirect
        selection_id, selection = external_selection(envelope, publish=args.publish_selection)
        rows = candle_selection.read_external(selection, args.archive_series, args.archive_manifest,
            datetime.fromisoformat(args.as_of), build_opener(NoRedirect()), os.environ['BOB_SOURCE_D1_TOKEN'])
        result = replay(envelope, external_rows=rows)
        summary = {key: value for key, value in result.items() if key != 'report'}
        summary.update(replayId=args.expected_id, selectionId=selection_id)
    elif args.external_rows is None:
        result = replay(envelope)
        summary = dict(matches=result['matches'], version=result['report']['version'])
    else:
        if not args.expected_id:
            parser.error('--external-rows requires --expected-id')
        with args.external_rows.open('rb') as stream:
            raw = stream.read(MAX_RAW + 1)
        if len(raw) > MAX_RAW:
            parser.error('External input exceeds replay size limit')
        rows = json.loads(raw)
        if not isinstance(rows, list):
            parser.error('External replay rows must be an ordered list')
        result = replay(envelope, external_rows=rows)
        summary = {key: value for key, value in result.items() if key != 'report'}
        summary['replayId'] = args.expected_id
    print(json.dumps(summary))
    raise SystemExit(0 if result['matches'] else 1)
