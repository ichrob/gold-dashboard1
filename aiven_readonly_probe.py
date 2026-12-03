"""Opt-in, single-connection Aiven PostgreSQL canary; no production fallback.

Nothing imports or runs this probe in Bob's live services. Credentials are read
only from an operator-managed environment variable and never logged. It performs
only fixed read-only SQL and returns status codes without exception messages.
"""
import json
import os
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit


def _valid_aiven_uri(uri):
    try:
        parts = urlsplit(uri)
        # Reject libpq query overrides which could silently redirect the target.
        parameters = [key.lower() for key, _ in parse_qsl(parts.query, keep_blank_values=True)]
        return (parts.scheme in ('postgres', 'postgresql')
                and bool(parts.hostname)
                and parts.hostname.endswith('.aivencloud.com')
                and bool(parts.port)
                and bool(parts.username) and bool(parts.password)
                and not parts.fragment
                and all(key == 'sslmode' for key in parameters))
    except (ValueError, TypeError):
        return False


@contextmanager
def _temporary_ca_certificate(pem):
    # PEM is handled only inside the process; 0600 file removed on exit.
    with tempfile.TemporaryDirectory(prefix='bob-aiven-ca-') as directory:
        path = Path(directory) / 'ca.pem'
        path.write_text(pem, encoding='ascii')
        path.chmod(0o600)
        yield str(path)


def _safe_connection_failure_status(error):
    """Classify expected connection failures without returning exception text."""
    if isinstance(error, TimeoutError):
        return 'connection-timeout'
    sqlstate = getattr(error, 'sqlstate', None)
    if sqlstate in ('28000', '28P01'):
        return 'authentication-not-confirmed'
    message = str(error).lower()
    if any(token in message for token in (
            'certificate verify failed', 'certificate validation failed',
            'ssl error', 'tls error')):
        return 'tls-not-confirmed'
    if any(token in message for token in ('timeout expired', 'timed out')):
        return 'connection-timeout'
    if any(token in message for token in (
            'password authentication failed', 'authentication failed')):
        return 'authentication-not-confirmed'
    if any(token in message for token in (
            'could not translate host name', 'name or service not known')):
        return 'dns-not-confirmed'
    if any(token in message for token in (
            'connection refused', 'network is unreachable', 'no route to host')):
        return 'network-not-confirmed'
    return 'connection-not-confirmed'


def probe(environ=None, connect=None, *, coverage_day=None, include_failure_phase=False):
    """Return a bounded, secret-free status; never accept arbitrary SQL."""
    phase = 'local-setup'

    def failure(status, read_only=True):
        result = {'status': status, 'readOnly': read_only}
        if include_failure_phase:
            result['failurePhase'] = phase
        return result

    env = os.environ if environ is None else environ
    uri = env.get('BOB_AIVEN_TEST_DATABASE_URL', '')
    pem = env.get('BOB_AIVEN_TEST_CA_PEM', '').strip()
    root = env.get('BOB_AIVEN_TEST_CA_FILE', '') or '/etc/secrets/bob_aiven_ca.pem'
    if not uri or not (pem or Path(root).is_file()):
        return failure('not-configured')
    if not _valid_aiven_uri(uri):
        return failure('invalid-configuration')
    # A full PEM can be entered as a second Render environment variable.
    if pem and (len(pem) > 32768 or not pem.startswith('-----BEGIN CERTIFICATE-----')
                or not pem.endswith('-----END CERTIFICATE-----')):
        return failure('invalid-configuration')
    try:
        if connect is None:
            import psycopg
            connect = psycopg.connect
        ca = _temporary_ca_certificate(pem + '\n') if pem else nullcontext(root)
        # Explicit settings override a weaker sslmode=require in Aiven's URI.
        with ca as ca_path:
            phase = 'connect-tls'
            with connect(uri, sslmode='verify-full', sslrootcert=ca_path,
                         connect_timeout=5, autocommit=True,
                         application_name='bob_aiven_test_read_only',
                         options='-c default_transaction_read_only=on -c statement_timeout=1500') as conn:
                phase = 'read-only-sql'
                with conn.cursor() as cursor:
                    cursor.execute('BEGIN READ ONLY')
                    cursor.execute("SELECT current_setting('transaction_read_only')")
                    if cursor.fetchone()[0] != 'on':
                        return failure('read-only-not-confirmed', read_only=False)
                    if coverage_day is not None:
                        from datetime import date, datetime, time, timedelta
                        from zoneinfo import ZoneInfo
                        if type(coverage_day) is not date:
                            raise ValueError("expected local date")
                        zone = ZoneInfo("Europe/Zurich")
                        start = datetime.combine(coverage_day, time.min, zone)
                        end = start + timedelta(days=1)
                        cursor.execute("SELECT to_regclass('public.bob_candle_evidence')")
                        if cursor.fetchone()[0] is None:
                            return {"status": "archive-absent", "readOnly": True}
                        cursor.execute("""SELECT count(DISTINCT open_time), min(open_time),
                            max(open_time), count(*) - count(DISTINCT open_time)
                            FROM public.bob_candle_evidence WHERE source_key=%s
                            AND open_time >= %s AND open_time < %s""",
                            ("biquote/1m", int(start.timestamp()*1000), int(end.timestamp()*1000)))
                        count, first, last, extra = cursor.fetchone()
                        return dict(status="observed" if count else "empty", readOnly=True,
                                    day=coverage_day.isoformat(), clocks=count, firstAt=first,
                                    lastAt=last, extraRevisions=extra)
                    cursor.execute('SELECT 1')
                    if cursor.fetchone()[0] != 1:
                        return failure('query-not-confirmed')
        return {'status': 'connected-read-only', 'readOnly': True}
    except Exception as error:
        # libpq/psycopg exception strings can contain endpoints and credentials.
        return failure(_safe_connection_failure_status(error))


def main():
    result = probe()
    print(json.dumps(result, sort_keys=True))
    return 0 if result['status'] == 'connected-read-only' else 2


if __name__ == '__main__':
    raise SystemExit(main())
