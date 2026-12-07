"""Local, passive cycle evidence; never a trade or an account ledger."""
import sqlite3
import subprocess
from urllib.error import HTTPError, URLError

SLOT_MS = 30_000
KEEP_SLOTS = 7 * 24 * 60 * 60 * 1000 // SLOT_MS
CODES = frozenset({'observation-committed', 'duplicate', 'outside-session',
                   'writer-busy', 'permission-denied', 'source-timeout',
                   'source-unavailable', 'spot-unavailable', 'candle-unavailable',
                   'policy-invalid', 'ledger-invalid', 'input-expired',
                   'evaluator-failed', 'unexpected-error', 'unknown-result'})


def result_code(result):
    if not isinstance(result, dict):
        return 'unknown-result'
    return {'booked': 'observation-committed', 'duplicate': 'duplicate',
            'outside-session': 'outside-session'}.get(result.get('status'), 'unknown-result')


def error_code(exc):
    # Classify only known error types/messages. Never persist arbitrary text.
    if isinstance(exc, PermissionError) or (isinstance(exc, HTTPError) and exc.code in (401,403)):
        return 'permission-denied'
    if isinstance(exc, subprocess.TimeoutExpired):
        return 'evaluator-failed'
    if isinstance(exc, TimeoutError) or (isinstance(exc, URLError) and isinstance(exc.reason, TimeoutError)):
        return 'source-timeout'
    if isinstance(exc, (URLError, HTTPError)):
        return 'source-unavailable'
    if isinstance(exc, subprocess.CalledProcessError):
        return 'evaluator-failed'
    if isinstance(exc, sqlite3.Error):
        return 'ledger-invalid'
    if isinstance(exc, (ValueError, RuntimeError)):
        message = str(exc)
        if message == 'both spot sources unavailable':
            return 'spot-unavailable'
        if message in ('stale original spot', 'inputs expired before commit', 'late or closed'):
            return 'input-expired'
        if message == 'original rule not verified':
            return 'policy-invalid'
        if message in ('registered ledger absent; restore required', 'wrong registered ledger'):
            return 'ledger-invalid'
        if message.startswith(('incomplete ', 'insufficient overlapping original ')) and message.endswith((' candles', ' history')):
            return 'candle-unavailable'
    return 'unexpected-error'


def record(root, started_ms, ended_ms, code):
    """Store at most one observed attempt per start slot, with no inferred gaps.

    An observation-committed receipt can represent a wait, not a purchase.
    A duplicate is not a second evaluated observation. No market timestamp is
    inferred from these local wall-clock measurements. This table never writes
    to ledger.sqlite3 and has no network dependency.
    """
    if code not in CODES or type(started_ms) is not int or type(ended_ms) is not int or not 0 < started_ms <= ended_ms:
        raise ValueError('invalid diagnostic event')
    slot = started_ms // SLOT_MS
    db = sqlite3.connect(root / 'cycle-diagnostics.sqlite3', timeout=0.25)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS cycles(slot INTEGER PRIMARY KEY, started_ms INTEGER NOT NULL, ended_ms INTEGER NOT NULL, code TEXT NOT NULL)')
            db.execute('INSERT INTO cycles VALUES(?,?,?,?) ON CONFLICT(slot) DO NOTHING', (slot, started_ms, ended_ms, code))
            # Highest observed slot bounds storage even after a wall-clock rollback.
            db.execute('DELETE FROM cycles WHERE slot <= (SELECT MAX(slot) FROM cycles) - ?', (KEEP_SLOTS,))
    finally:
        db.close()
