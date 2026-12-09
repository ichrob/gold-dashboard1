"""Bounded local activity receipts; the diagnostic CLI never starts work.

Credential masking is best effort, not a guarantee that arbitrary text is public.
Callers must select result fields and pass known secret values explicitly. Error
messages must be safe descriptions, never raw exceptions, headers or environments.
"""
import argparse
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import drafts


MAX_ENTRIES = 100
MAX_LIST_LIMIT = 100
MAX_RESULT_BYTES = 65536
MAX_RESULT_DEPTH = 6
MAX_RESULT_ITEMS = 50
MAX_RESULT_VISITS = 500
# A processed container can add masked fields without visiting their values.
# It can also add terminal shortening markers one level below the depth limit.
MAX_STORED_DEPTH = MAX_RESULT_DEPTH + 1
MAX_STORED_NODES = 1 + MAX_RESULT_VISITS * MAX_RESULT_ITEMS
MAX_DIAGNOSTIC_BYTES = 7000
LOCK_TIMEOUT = 0.5
# Serialize only short journal transactions in this console process. Without
# this, SQLite's independent busy-handler backoffs can starve an HTTP thread
# even when every individual transaction finishes promptly. Other processes
# still use SQLite's bounded lock protection; no operation is replayed.
_WRITE_LOCK = threading.Lock()
TABLE = "activity_journal"
MASK = "[REDACTED]"
SHORTENED = "… [gekürzt]"
STATUS_NOTE = "started belegt nur den Beginn, keinen laufenden Prozess oder Abschluss."
_FIELDS = ("id", "kind", "status", "task", "path", "model", "created", "updated", "error_code")
_STATUS_FIELDS = ("id", "kind", "status", "created", "updated", "error_code", "truncated")
_CREDENTIAL_NAME = re.compile(
    r"(?i)(?:^|[_-])(?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|"
    r"passwd|pwd|secret|client[_-]?secret|credential|authorization|cookie|"
    r"session(?:[_-]?id)?|signature|sig|jwt|auth|bob[_-]?key)(?:$|[_-])")
_OMIT_FIELDS = {"headers", "request_headers", "response_headers", "env", "environ",
                "environment", "exception", "traceback", "raw_error"}
_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)", re.S)
_HEADER = re.compile(r"(?im)^([ \t]*(?:(?:proxy-)?authorization|cookie|set-cookie|x-bob-key)[ \t]*:[ \t]*)[^\r\n]*")
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9+/_=.:-]{6,}")
_ASSIGNMENT = re.compile(
    r"(?i)([\"']?\b[A-Za-z0-9_-]{0,64}(?:api[_-]?key|token|password|passwd|pwd|secret|"
    r"credential|authorization|cookie|session[_-]?id|signature|jwt|bob[_-]?key)"
    r"[A-Za-z0-9_-]{0,64}[\"']?[ \t]*[:=][ \t]*)(\"[^\"]*\"|'[^']*'|[^\s,;&}\"']+)")
_QUERY = re.compile(r"(?i)([?&](?:key|sig|auth|session|code)=)[^\s&#\"']*")
_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]{0,15}://)[^/\s?#@:]+:[^/\s?#@]*@")
_TOKEN = re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{16,}|"
                    r"sk-(?:proj-)?[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{16,}|"
                    r"xox[baprs]-[A-Za-z0-9-]{10,}|eyJ[A-Za-z0-9_-]{5,}\."
                    r"[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,})\b")


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)


def _size(value):
    return len(_json(value).encode("utf-8"))


def _secrets(values):
    if type(values) not in (tuple, list) or len(values) > 64:
        raise ValueError("Ungültige Liste zu maskierender Werte.")
    if any(type(value) is not str or len(value) > 16384 for value in values):
        raise ValueError("Ungültiger zu maskierender Wert.")
    return sorted({value for value in values if value}, key=len, reverse=True)


def _redact(text, secrets=()):
    if type(text) is not str:
        raise ValueError("Journaltext muss eine Zeichenfolge sein.")
    for value in secrets:
        text = text.replace(value, MASK)
    text = _PEM.sub(MASK, text)
    text = _HEADER.sub(lambda match: match[1] + MASK, text)
    text = _BEARER.sub(lambda match: match[1] + " " + MASK, text)
    text = _ASSIGNMENT.sub(lambda match: match[1] + MASK, text)
    text = _QUERY.sub(lambda match: match[1] + MASK, text)
    text = _USERINFO.sub(lambda match: match[1] + MASK + "@", text)
    text = _TOKEN.sub(MASK, text)
    if "Traceback (most recent call last):" in text:
        text = "Technischer Traceback nicht gespeichert."
    return text.encode("utf-8", errors="replace").decode("utf-8")


def _text(value, limit, name, secrets, truncation):
    value = _redact(value, secrets)
    raw = value.encode("utf-8")
    if len(raw) <= limit:
        return value
    value = raw[:max(0, limit - len(SHORTENED.encode("utf-8")))].decode("utf-8", errors="ignore") + SHORTENED
    truncation[name] = {"original_bytes": len(raw), "stored_bytes": len(value.encode("utf-8")), "limit_bytes": limit}
    return value


def _clean_result(value, secrets):
    """Only ordinary JSON primitives, with bounded nesting and collection sizes."""
    nodes = 0
    changed = False
    ancestors = set()

    def clean(item, depth=0):
        nonlocal nodes, changed
        nodes += 1
        if nodes > MAX_RESULT_VISITS or depth > MAX_RESULT_DEPTH:
            changed = True
            return SHORTENED
        if item is None or type(item) is bool:
            return item
        if type(item) is str:
            return _redact(item, secrets)
        if type(item) is int and item.bit_length() <= 64:
            return item
        if type(item) is float and math.isfinite(item):
            return item
        if type(item) not in (list, dict):
            raise ValueError("Journalergebnis muss begrenzte JSON-Daten enthalten.")
        if id(item) in ancestors:
            raise ValueError("Zyklisches Journalergebnis ist ungültig.")
        ancestors.add(id(item))
        try:
            if len(item) > MAX_RESULT_ITEMS:
                changed = True
            if type(item) is list:
                return [clean(child, depth + 1) for child in item[:MAX_RESULT_ITEMS]]
            result = {}
            for index, (key, child) in enumerate(item.items()):
                if index >= MAX_RESULT_ITEMS:
                    break
                if type(key) is not str or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", key):
                    raise ValueError("Ungültiger Feldname im Journalergebnis.")
                stored_key = key if _redact(key, secrets) == key else "redacted_field_" + str(index)
                result[stored_key] = MASK if key.lower() in _OMIT_FIELDS or _CREDENTIAL_NAME.search(key) else clean(child, depth + 1)
            return result
        finally:
            ancestors.remove(id(item))

    return clean(value), changed


def _fit(value, budget):
    """Preserve JSON structure while fitting the serialized byte budget."""
    if _size(value) <= budget:
        return value
    if type(value) is str:
        marker = SHORTENED if _size(SHORTENED) <= budget else ""
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _size(value[:mid] + marker) <= budget:
                lo = mid
            else:
                hi = mid - 1
        return value[:lo] + marker
    if type(value) is list:
        out = []
        for item in value:
            remaining = budget - _size(out) - (2 if out else 0)
            if remaining < 4:
                break
            out.append(_fit(item, remaining))
        return out
    if type(value) is dict:
        out = {}
        for key, item in value.items():
            remaining = budget - _size(out) - _size(key) - 2 - (2 if out else 0)
            if remaining < 4:
                break
            out[key] = _fit(item, remaining)
        return out
    return None


def _result(value, secrets, truncation):
    value, changed = _clean_result(value, secrets)
    before = _size(value)
    if before > MAX_RESULT_BYTES:
        value = _fit(value, MAX_RESULT_BYTES)
    if changed or before > MAX_RESULT_BYTES:
        truncation["result"] = {"stored_bytes": _size(value), "limit_bytes": MAX_RESULT_BYTES,
                                "content_omitted": True}
    return value


def _identifier(ident):
    if type(ident) is not str or not re.fullmatch(r"[a-f0-9]{32}", ident):
        raise ValueError("Ungültige Journal-ID.")
    return ident


def _limit(limit):
    if type(limit) is not int or not 1 <= limit <= MAX_LIST_LIMIT:
        raise ValueError("Journalgrenze muss zwischen 1 und 100 liegen.")
    return limit


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _check_readonly_mode(path):
    # SQLite mode=ro can still create a missing shared-memory file for WAL.
    # Refuse that mode rather than ignoring its latest commits with immutable=1.
    if any(os.path.lexists(str(path) + suffix) for suffix in ("-wal", "-shm")):
        raise ValueError("WAL-Journal kann hier nicht schreibfrei diagnostiziert werden.")
    with path.open("rb") as source:
        header = source.read(20)
    if header.startswith(b"SQLite format 3\x00") and 2 in header[18:20]:
        raise ValueError("WAL-Journal kann hier nicht schreibfrei diagnostiziert werden.")


@contextmanager
def _database(write=False, create=False):
    path = Path(drafts.DB_PATH).expanduser().absolute()
    db = None
    acquired = False
    deadline = time.monotonic() + LOCK_TIMEOUT
    try:
        if write:
            acquired = _WRITE_LOCK.acquire(timeout=LOCK_TIMEOUT)
            if not acquired:
                raise ValueError("Lokales Journal nicht verfügbar oder kurzzeitig belegt.")
        if create:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            try:
                if os.name == "posix":
                    os.fchmod(fd, 0o600)
            finally:
                os.close(fd)
        elif not path.is_file():
            if write:
                raise ValueError("Journal-Eintrag nicht gefunden.")
            yield None
            return
        if not write:
            _check_readonly_mode(path)
        db = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"),
                             uri=True, timeout=max(0, deadline - time.monotonic()) if write else LOCK_TIMEOUT,
                             isolation_level=None)
        db.row_factory = sqlite3.Row
        if write:
            db.execute("BEGIN IMMEDIATE")
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS activity_journal (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('started','succeeded','failed')),
                    task TEXT NOT NULL, path TEXT NOT NULL, model TEXT NOT NULL,
                    created TEXT NOT NULL, updated TEXT NOT NULL,
                    error_code TEXT NOT NULL, error_message TEXT NOT NULL,
                    result TEXT NOT NULL, truncation TEXT NOT NULL)""")
        else:
            db.execute("PRAGMA query_only=ON")
        yield db
        if write:
            # SQLite applies busy_timeout to each statement separately. BEGIN
            # may have consumed the wait budget before a reader blocks COMMIT.
            remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
            db.execute(f"PRAGMA busy_timeout={remaining_ms}")
            db.commit()
    except (sqlite3.Error, OSError):
        raise ValueError("Lokales Journal nicht verfügbar oder kurzzeitig belegt.") from None
    finally:
        try:
            if db is not None:
                try:
                    if db.in_transaction:
                        db.rollback()
                finally:
                    db.close()
        finally:
            if acquired:
                _WRITE_LOCK.release()


def _exists(db):
    return db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)).fetchone() is not None


def _stored_text(value, limit):
    if type(value) is not str:
        raise ValueError("Gespeicherter Journaltext ist ungültig.")
    try:
        valid = len(value) <= limit and len(value.encode("utf-8")) <= limit
    except UnicodeError:
        valid = False
    if not valid:
        raise ValueError("Gespeicherter Journaltext überschreitet die Grenze.")
    return value


def _stored_json(value, limit):
    value = _stored_text(value, limit)
    try:
        parsed = json.loads(value)
    except (ValueError, RecursionError, OverflowError):
        raise ValueError("Gespeicherte Journaldaten sind ungültig.") from None
    # Newer JSON decoders can accept deeply nested input without RecursionError.
    # Validate the stored shape explicitly before the reader's cleanup can
    # silently shorten an invalid record. This walk itself never recurses.
    pending = [(parsed, 0)]
    nodes = 0
    while pending:
        item, depth = pending.pop()
        nodes += 1
        if nodes > MAX_STORED_NODES or depth > MAX_STORED_DEPTH:
            raise ValueError("Gespeicherte Journaldaten überschreiten die Strukturgrenze.")
        if type(item) in (list, dict):
            if depth > MAX_RESULT_DEPTH or len(item) > MAX_RESULT_ITEMS:
                raise ValueError("Gespeicherte Journaldaten überschreiten die Strukturgrenze.")
            children = item.values() if type(item) is dict else item
            pending.extend((child, depth + 1) for child in children)
    return parsed


def _truncation(value):
    parsed = _stored_json(value, 4096)
    if type(parsed) is not dict or set(parsed) - {"task", "path", "model", "result", "error_message"}:
        raise ValueError("Gespeicherte Kürzungsdaten sind ungültig.")
    for item in parsed.values():
        if type(item) is not dict or set(item) - {"original_bytes", "stored_bytes", "limit_bytes", "content_omitted"}:
            raise ValueError("Gespeicherte Kürzungsdaten sind ungültig.")
        for key, number in item.items():
            if (key == "content_omitted" and type(number) is not bool) or (
                    key != "content_omitted" and (type(number) is not int or not 0 <= number < 2 ** 63)):
                raise ValueError("Gespeicherte Kürzungsdaten sind ungültig.")
    return parsed


def begin(kind, task, path="", model="", secrets=()):
    """Commit a start receipt before the caller performs any external work."""
    if type(kind) is not str or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", kind):
        raise ValueError("Ungültige Journal-Auftragsart.")
    if type(task) is not str or not task.strip():
        raise ValueError("Journalauftrag darf nicht leer sein.")
    secrets = _secrets(secrets)
    if _redact(kind, secrets) != kind:
        raise ValueError("Ungültige Journal-Auftragsart.")
    truncation = {}
    task = _text(task, 6000, "task", secrets, truncation)
    path = _text(path, 960, "path", secrets, truncation)
    model = _text(model, 256, "model", secrets, truncation)
    ident, timestamp = uuid.uuid4().hex, _now()
    with _database(write=True, create=True) as db:
        count = db.execute("SELECT COUNT(*) FROM activity_journal").fetchone()[0]
        required = max(0, count - MAX_ENTRIES + 1)
        if required:
            old = db.execute("""SELECT id FROM activity_journal WHERE status IN ('succeeded','failed')
                ORDER BY updated,created,rowid LIMIT ?""", (required,)).fetchall()
            if len(old) < required:
                raise ValueError("Lokales Auftragsjournal voll; offene Starteinträge bleiben erhalten.")
            db.executemany("DELETE FROM activity_journal WHERE id=?", [(row[0],) for row in old])
        db.execute("INSERT INTO activity_journal VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                   (ident, kind, "started", task, path, model, timestamp, timestamp,
                    "", "", "null", _json(truncation)))
    return ident


def finish(ident, result=None, error_code="", error_message="", secrets=()):
    """Atomically close one receipt; terminal receipts cannot be overwritten."""
    ident = _identifier(ident)
    if type(error_code) is not str or (error_code and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", error_code)):
        raise ValueError("Ungültiger Journal-Fehlercode.")
    secrets = _secrets(secrets)
    if _redact(error_code, secrets) != error_code:
        error_code = "REDACTED_ERROR"
    truncation = {}
    error_message = _text(error_message, 1024, "error_message", secrets, truncation)
    result = _result(result, secrets, truncation)
    status = "failed" if error_code or error_message else "succeeded"
    if status == "failed" and not error_code:
        error_code = "ACTIVITY_FAILED"
    with _database(write=True) as db:
        if not _exists(db):
            raise ValueError("Journal-Eintrag nicht gefunden.")
        old = db.execute("SELECT status,truncation FROM activity_journal WHERE id=?", (ident,)).fetchone()
        if old is None:
            raise ValueError("Journal-Eintrag nicht gefunden.")
        if old["status"] != "started":
            raise ValueError("Journal-Eintrag besitzt bereits einen Abschluss.")
        previous = _truncation(old["truncation"])
        previous.update(truncation)
        db.execute("""UPDATE activity_journal SET status=?,updated=?,error_code=?,error_message=?,result=?,truncation=?
            WHERE id=? AND status='started'""", (status, _now(), error_code, error_message,
                                                _json(result), _json(previous), ident))


def _metadata(row):
    out = {key: row[key] for key in _FIELDS}
    _identifier(out["id"])
    if (type(out["kind"]) is not str or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", out["kind"])
            or out["status"] not in ("started", "succeeded", "failed")):
        raise ValueError("Gespeicherter Journalstatus ist ungültig.")
    for key, bound in (("task", 6000), ("path", 960), ("model", 256), ("created", 64), ("updated", 64), ("error_code", 64)):
        out[key] = _redact(_stored_text(out[key], bound))
    if any(not re.fullmatch(r"[0-9TZ:+.\-]+", out[key]) for key in ("created", "updated")):
        raise ValueError("Gespeicherter Journalzeitpunkt ist ungültig.")
    if out["error_code"] and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", out["error_code"]):
        raise ValueError("Gespeicherter Journalfehlercode ist ungültig.")
    out["truncation"] = _truncation(row["truncation"])
    out["truncated"] = bool(out["truncation"])
    return out


def listing(limit=20):
    limit = _limit(limit)
    with _database() as db:
        if not _exists(db):
            return []
        rows = db.execute("""SELECT id,kind,status,task,path,model,created,updated,error_code,truncation
            FROM activity_journal ORDER BY created DESC,rowid DESC LIMIT ?""", (limit,))
        return [_metadata(row) for row in rows]


def get(ident):
    ident = _identifier(ident)
    with _database() as db:
        if not _exists(db):
            raise ValueError("Journal-Eintrag nicht gefunden.")
        row = db.execute("SELECT * FROM activity_journal WHERE id=?", (ident,)).fetchone()
        if row is None:
            raise ValueError("Journal-Eintrag nicht gefunden.")
        out = _metadata(row)
        result = _result(_stored_json(row["result"], MAX_RESULT_BYTES), (), out["truncation"])
        out.update(error_message=_redact(_stored_text(row["error_message"], 1024)), result=result)
        out["truncated"] = bool(out["truncation"])
        return out


def diagnostic_snapshot(limit=5, ident=None, max_bytes=7000):
    """Read local receipts only. Text is included solely for an explicit ID.

    The limit includes the newline when encoded with this module's JSON format.
    A smaller requested budget must be at least 256 bytes; larger ones are capped.
    """
    limit = _limit(limit)
    if type(max_bytes) is not int or max_bytes < 256:
        raise ValueError("Diagnosegrenze muss mindestens 256 Bytes betragen.")
    max_bytes = min(max_bytes, MAX_DIAGNOSTIC_BYTES)
    with _database() as db:
        available = _exists(db)
    snapshot = {"available": available, "content_included": ident is not None,
                "status_note": STATUS_NOTE, "truncated": False}
    if ident is not None:
        record = get(ident)
        safe, shape_changed = _clean_result(record, ())
        snapshot["entry"] = {key: safe[key] for key in _STATUS_FIELDS}
        content = {key: value for key, value in safe.items() if key not in _STATUS_FIELDS}
        snapshot["entry"].update(content)
        snapshot["truncated"] = shape_changed
    else:
        snapshot["entries"] = [{key: row[key] for key in _STATUS_FIELDS} for row in listing(limit)]
    if _size(snapshot) + 1 > max_bytes:
        snapshot["truncated"] = True
        if "entry" in snapshot:
            snapshot["entry"] = {key: safe[key] for key in _STATUS_FIELDS}
            if _size(snapshot) + 1 > max_bytes:
                snapshot.pop("status_note")
            for key, value in content.items():
                budget = max_bytes - 1 - _size(snapshot) - _size(key) - 4
                if budget < 4:
                    break
                snapshot["entry"][key] = _fit(value, budget)
        else:
            while snapshot["entries"] and _size(snapshot) + 1 > max_bytes:
                snapshot["entries"].pop()
    if _size(snapshot) + 1 > max_bytes:
        snapshot = {"available": available, "content_included": ident is not None,
                    "truncated": True, "notice": "Ausgabegrenze; engeren Ausschnitt wählen."}
    return snapshot


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("Ungültige Diagnoseargumente.")


def main(argv=None):
    parser = _Parser(description="Lokales Auftragsjournal lesen; keine KI, kein Netz und kein Serverstart.", allow_abbrev=False)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--id", dest="ident")
    try:
        args = parser.parse_args(argv)
        value = diagnostic_snapshot(limit=args.limit, ident=args.ident)
        code = 0
    except Exception:
        value = {"error_code": "ACTIVITY_DIAGNOSTIC_UNAVAILABLE",
                 "message": "Lokale Diagnose nicht verfügbar oder Argumente ungültig."}
        code = 1
    output = _json(value) + "\n"
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write(output.encode("utf-8"))
    else:
        sys.stdout.write(output)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
