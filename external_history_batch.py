"""Evaluate a content-addressed Bob evidence snapshot outside Render.

Run with python -m external_history_batch evaluate SHA256. The private B2 object is
bob/history/<SHA256>.zip. Only summarized counts and the input digest leave
the temporary Aiven session. The input can be retried without double counting.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import zipfile

import evidence_archive as archive
import storage_decision_weekly as weekly
import storage_quality_evaluation as quality
from aiven_readonly_probe import _valid_aiven_uri

BUCKET = 'ichrob-bob-operations-archive'
SOURCE = {
    'bob_diagnostic_history': {'recorded_at', 'stage', 'payload', 'id'},
    'bob_metric_checks': {'version', 'scope', 'bar_at', 'checked_at', 'payload'},
    'bob_knowledge_snapshots': {'area', 'slot', 'summary'},
}


def evaluate(conn, path, digest, index_events=None):
    from psycopg import sql
    if path.stat().st_size > archive.MAX_BYTES or archive.digest(path) != digest:
        raise ValueError('Archive digest or size mismatch')
    # The temporary timeline stores only input timestamps across archive segments.
    # A gap describes recorded input coverage during the configured session.
    conn.execute("CREATE TEMP TABLE history_inputs(at timestamptz NOT NULL)")
    diagnostics = Counter()
    metrics = Counter()
    snapshots = []
    with zipfile.ZipFile(path) as z:
        if (len(z.namelist()) != len(set(z.namelist())) or
                z.getinfo('manifest.json').file_size > 2 * 1024 * 1024):
            raise ValueError('Invalid archive members')
        manifest = json.loads(z.read('manifest.json'))
        if manifest['version'] != archive.VERSION:
            raise ValueError('Unsupported archive version')
        at = datetime.fromisoformat(manifest['createdAt'])
        if at.tzinfo is None:
            raise ValueError('Missing archive timezone')
        end = int(at.timestamp() // weekly.DAY) * weekly.DAY
        last_day = datetime.fromtimestamp(end, timezone.utc).date()
        first_day = last_day - timedelta(days=7)
        seen = Counter()
        for index, part in enumerate(manifest['tables']):
            name = part['name']
            if name not in SOURCE:
                continue
            columns = part['columns']
            if (part['segment'] != seen[name] or part['file'] != f'{index}.copy'
                    or not SOURCE[name] <= {c for c, t in columns}
                    or any(not archive.TYPE.fullmatch(t) for c, t in columns)
                    or z.getinfo(part['file']).file_size != part['bytes']
                    or not 0 <= part['bytes'] <= archive.SEGMENT_BYTES):
                raise ValueError('Invalid archive segment')
            seen[name] += 1
            fields = sql.SQL(',').join(sql.SQL('{} {}').format(sql.Identifier(c), sql.SQL(t)) for c, t in columns)
            with conn.transaction():
                conn.execute("SET LOCAL search_path = pg_temp,pg_catalog")
                conn.execute(sql.SQL('CREATE TEMP TABLE original ({}) ON COMMIT DROP').format(fields))
                sha = hashlib.sha256()
                rows = 0
                with z.open(part['file']) as data, conn.cursor().copy('COPY pg_temp.original FROM STDIN') as cp:
                    for block in iter(lambda: data.read(256 * 1024), b''):
                        sha.update(block)
                        rows += block.count(b'\n')
                        cp.write(block)
                if sha.hexdigest() != part['sha256'] or rows != part['rows']:
                    raise ValueError('Original segment mismatch')
                if name == 'bob_diagnostic_history':
                    conn.execute("INSERT INTO pg_temp.history_inputs SELECT recorded_at FROM pg_temp.original WHERE stage='input'")
                    if index_events:
                        with conn.cursor(name='history_events') as cursor:
                            cursor.execute("""SELECT id,recorded_at,encode(sha256(convert_to(
                                jsonb_build_array(stage,payload)::text,'UTF8')),'hex') FROM pg_temp.original""")
                            while page := cursor.fetchmany(100):
                                index_events(page, digest, index, at.astimezone(timezone.utc).isoformat())
                    for stage, n in conn.execute('SELECT stage,count(*) FROM pg_temp.original GROUP BY stage'):
                        diagnostics[stage] += n
                elif name == 'bob_metric_checks':
                    # Use the same label priority as the regular quality capture.
                    for scope, label, day, n in conn.execute("""
                        SELECT CASE WHEN strpos(scope,':') > 0 THEN split_part(scope,':',1) ELSE 'other' END, CASE
                          WHEN payload ? '_bobColdMetricV1' OR payload ? '_bobColdMetricV2' THEN 'archived-original-not-inline'
                          WHEN jsonb_typeof(payload->'metrics')='object' AND NOT(payload ? 'status')
                            THEN 'individual-metrics-no-overall-status'
                          ELSE coalesce(payload->>'status','unclassified') END,
                          (to_timestamp(checked_at/1000.0) AT TIME ZONE 'UTC')::date,count(*)
                        FROM pg_temp.original WHERE checked_at >= %s AND checked_at < %s GROUP BY 1,2,3
                    """, ((end-7*weekly.DAY)*1000, end*1000)):
                        metrics[(day.isoformat(), scope if scope in quality._FAMILIES else 'other',
                                 label if label in quality._STATES else 'unclassified')] += n
                else:
                    snapshots.extend(conn.execute("""SELECT slot,summary->'decisionOutcomeSample'
                        FROM pg_temp.original WHERE area='decisions' AND slot >= %s AND slot < %s
                        LIMIT 15""", (end-14*weekly.DAY,end)).fetchall())
                    if len(snapshots) > 14:
                        raise ValueError('Repeated decision day')
    gaps = conn.execute("""WITH session_inputs AS (
        SELECT at,at AT TIME ZONE 'Europe/Zurich' AS local_at FROM pg_temp.history_inputs
    ), intervals AS (
        SELECT at-lag(at) OVER (PARTITION BY local_at::date ORDER BY at) AS elapsed FROM session_inputs
        WHERE extract(isodow FROM local_at) <= 5 AND local_at::time >= time '08:00'
          AND local_at::time < time '22:00')
        SELECT count(*) FILTER (WHERE elapsed > interval '120 seconds'),
               extract(epoch FROM max(elapsed)) FROM intervals""").fetchone()
    conn.execute("DROP TABLE pg_temp.history_inputs")
    groups = {}
    for (day, family, label), n in metrics.items():
        groups.setdefault((day, family), {})[label] = n
    rows = [(day, family, sum(counts.values()), counts) for (day, family), counts in groups.items()]
    return {'inputSha256': digest, 'archiveAt': at.isoformat(),
            'missingTables': sorted(SOURCE.keys() - seen.keys()),
            'diagnosticStageCounts': dict(diagnostics),
            'inputIntervalsOver120Seconds': gaps[0],
            'longestInSessionInputIntervalSeconds': float(gaps[1]) if gaps[1] is not None else None,
            'quality': quality.summarize_daily_labels(rows, first_day.isoformat(), last_day.isoformat()),
            'weekly': weekly.summarize(snapshots, end)}


def b2_client():
    import boto3
    return boto3.client('s3', endpoint_url='https://s3.eu-central-003.backblazeb2.com',
                        region_name='eu-central-003', aws_access_key_id=os.environ['B2_KEY_ID'],
                        aws_secret_access_key=os.environ['B2_APPLICATION_KEY'])


def upload_snapshot(path):
    """Accept only a three-table archive produced by evidence_archive.export."""
    if path.stat().st_size > archive.MAX_BYTES:
        raise ValueError('Archive size exceeded')
    with zipfile.ZipFile(path) as z:
        if z.getinfo('manifest.json').file_size > 2*1024*1024:
            raise ValueError('Manifest too large')
        manifest = json.loads(z.read('manifest.json'))
        parts = manifest['tables']
        if (manifest.get('version') != archive.VERSION or {p['name'] for p in parts} != SOURCE.keys()
                or sorted(z.namelist()) != sorted(['manifest.json']+[f'{i}.copy' for i in range(len(parts))])
                or any(p['file'] != f'{i}.copy' for i,p in enumerate(parts))):
            raise ValueError('Expected dedicated historical evidence archive')
    digest = archive.digest(path)
    client = b2_client()
    key = f'bob/history/{digest}.zip'
    from botocore.exceptions import ClientError
    try:
        client.head_object(Bucket=BUCKET, Key=key)
    except ClientError as exc:
        if exc.response['ResponseMetadata']['HTTPStatusCode'] != 404:
            raise
        with path.open('rb') as source:
            client.put_object(Bucket=BUCKET, Key=key, Body=source, ServerSideEncryption='AES256')
    # Full remote readback precedes acceptance of either a new or previous upload.
    result = hashlib.sha256()
    with client.get_object(Bucket=BUCKET, Key=key)['Body'] as body:
        for chunk in body.iter_chunks(262144):
            result.update(chunk)
    if result.hexdigest() != digest:
        raise ValueError('B2 readback mismatch')
    return {'inputSha256': digest, 'remoteReadbackVerified': True}


def run(digest):
    import psycopg
    import aiven_provider_host_metrics
    if not re.fullmatch('[0-9a-f]{64}', digest):
        raise ValueError('Expected archive SHA-256')
    uri = os.environ['BOB_AIVEN_HISTORY_URL']
    if not _valid_aiven_uri(uri):
        raise ValueError('Expected Aiven database')
    from urllib.parse import urlsplit
    host = aiven_provider_host_metrics.read().get('host') or {}
    service = 'bob-archive-restore'
    if (host.get('service') != service or not urlsplit(uri).hostname.startswith(service+'-')
            or not aiven_provider_host_metrics.history_capacity_available(host)):
        raise RuntimeError('Aiven headroom unconfirmed')
    client = b2_client()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'source.zip'
        obj = client.get_object(Bucket=BUCKET, Key=f'bob/history/{digest}.zip')
        with obj['Body'] as body, path.open('xb') as out:
            if not 0 < obj['ContentLength'] <= archive.MAX_BYTES:
                raise ValueError('Archive size exceeded')
            for chunk in body.iter_chunks(262144):
                out.write(chunk)
        with psycopg.connect(uri, sslmode='verify-full', sslrootcert=os.environ['BOB_AIVEN_HISTORY_CA_FILE'],
                             autocommit=True, connect_timeout=5, application_name='bob_external_history',
                             options='-c work_mem=2048 -c statement_timeout=30000') as conn:
            import history_turso_index
            history_turso_index.execute(history_turso_index.DDL)
            result = evaluate(conn, path, digest, history_turso_index.write)
    if result['missingTables']:
        raise ValueError('Incomplete archive scope')
    payload = json.dumps(result, sort_keys=True).encode()
    client.put_object(Bucket=BUCKET, Key=f'bob/history/results/v1/{digest}.json',
                      Body=payload, ContentType='application/json', ServerSideEncryption='AES256')
    from external_history_result import publish
    publish(result)
    return {'inputSha256': digest, 'externalResultStored': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('evaluate').add_argument('digest')
    commands.add_parser('upload').add_argument('archive', type=Path)
    commands.add_parser('bootstrap').add_argument('destination', type=Path)
    try:
        args = parser.parse_args()
        if args.command == 'evaluate':
            result = run(args.digest)
        elif args.command == 'bootstrap':
            archive.export(os.environ['BOB_HISTORY_SOURCE_READ_DSN'], args.destination, tables=set(SOURCE))
            result = upload_snapshot(args.destination)
        else:
            result = upload_snapshot(args.archive)
        print(json.dumps(result, sort_keys=True))
    except Exception as exc:
        raise SystemExit('External history unavailable: ' + type(exc).__name__) from None
