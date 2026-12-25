"""Persistent local draft journal. Never writes to the repository or executes code."""
import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(os.environ.get("BOB_DEV_STATE", str(Path.home()/".bob-entwickler"/"drafts.sqlite3"))).expanduser()
MAX_DRAFTS = 200
MAX_PAYLOAD = 150000

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

@contextmanager
def connection():
    DB_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(DB_PATH, os.O_CREAT | os.O_RDWR | getattr(os,"O_NOFOLLOW",0), 0o600)
    try:
        if os.name == "posix":
            os.fchmod(fd,0o600)
    finally:
        os.close(fd)
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS drafts (
                id TEXT PRIMARY KEY, task TEXT NOT NULL, path TEXT NOT NULL,
                payload TEXT NOT NULL, created TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY, draft_id TEXT NOT NULL,
                action TEXT NOT NULL, at TEXT NOT NULL)""")
            yield db
    finally:
        db.close()

def save(task, proposal, original, ident=None):
    if not isinstance(task,str) or not task.strip() or len(task)>6000:
        raise ValueError("Ungültiger Auftrag.")
    if not isinstance(original,str) or hashlib.sha256(original.encode()).hexdigest()!=proposal["base_sha256"]:
        raise ValueError("Ausgangsversion stimmt nicht mit dem Vorschlag überein.")
    payload=json.dumps({**proposal,"original":original},ensure_ascii=False)
    if len(payload.encode())>MAX_PAYLOAD:
        raise ValueError("Entwurf zu groß.")
    ident=ident or uuid.uuid4().hex
    timestamp=now()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT COUNT(*) FROM drafts").fetchone()[0]>=MAX_DRAFTS:
            raise ValueError("Lokales Entwurfsarchiv voll. Keine Entwürfe wurden gelöscht.")
        db.execute("INSERT INTO drafts VALUES (?,?,?,?,?,0,?)",
                   (ident,task,proposal["path"],payload,timestamp,timestamp))
        db.execute("INSERT INTO events(draft_id,action,at) VALUES (?,?,?)",(ident,"created",timestamp))
    return ident

def listing():
    with connection() as db:
        return [dict(row) for row in db.execute("SELECT id,task,path,created,updated,archived FROM drafts ORDER BY created DESC,id DESC")]

def get(ident):
    if (not isinstance(ident,str) or len(ident)!=32
            or any(c not in "0123456789abcdef" for c in ident)):
        raise ValueError("Ungültige Entwurfs-ID.")
    with connection() as db:
        row=db.execute("SELECT * FROM drafts WHERE id=?",(ident,)).fetchone()
        if not row:
            raise ValueError("Entwurf nicht gefunden.")
        out=dict(row)
        out["proposal"]=json.loads(out.pop("payload"))
        out["events"]=[dict(x) for x in db.execute("SELECT action,at FROM events WHERE draft_id=? ORDER BY id",(ident,))]
        return out

def archive(ident, archived):
    if type(archived) is not bool:
        raise ValueError("Ungültiger Archivstatus.")
    if not isinstance(ident,str) or len(ident)!=32:
        raise ValueError("Ungültige Entwurfs-ID.")
    timestamp=now()
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT archived FROM drafts WHERE id=?",(ident,)).fetchone()
        if not row:
            raise ValueError("Entwurf nicht gefunden.")
        if bool(row["archived"]) != archived:
            db.execute("UPDATE drafts SET archived=?,updated=? WHERE id=?",(int(archived),timestamp,ident))
            db.execute("INSERT INTO events(draft_id,action,at) VALUES (?,?,?)",
                       (ident,"archived" if archived else "restored",timestamp))
    return get(ident)

def check_base(ident, source_reader):
    draft=get(ident)
    current=source_reader(draft["path"])
    digest=hashlib.sha256(current.encode()).hexdigest()
    match=digest==draft["proposal"]["base_sha256"]
    return {"matches":match,"current_sha256":digest,
            "status":"Ausgangsversion unverändert" if match else "Ausgangsversion verändert; Vorschlag neu erstellen"}

