"""Local goal intake, evidence collection and durable execution receipts."""
import base64
import hashlib
import json
import re
import struct
import subprocess
import threading
import time
import uuid
import unicodedata
from urllib.error import URLError

import drafts


SPECIALISTS = (
    (r"\bram\b|arbeitsspeicher|grundlast|postgres", "RAM-Detektiv", 1001),
    (r"favoriten|einlesefehler", "Samsung-Reader", 2076),
    (r"werkzeugbibliothek|lernfähigkeit|fehlergedächtnis", "Werkzeugbibliothek", 2139),
    (r"\bci\b|hauptprüfung|smoke.main", "CI-Abnahme", 2514),
    (r"zeitplanlauf|github.zeitplan", "GitHub-Zeitplanung", 940),
    (r"cloudflare|\bd1\b", "Cloudflare-Sparprüfung", 2314),
    (r"gesamtspeicher|kaltarchiv", "Speicherplanung", 1329),
    (r"forschungsplaner|nativer aufgabenplaner", "Android-Forschungsplaner", 2399),
    (r"gemini|zweitentwickler", "Unabhängige Zweitprüfung", 1562),
)
LOCK = threading.Lock()
MAX_AUTOMATIC_ATTEMPTS = 6
RETRY_DELAYS = (60, 120, 240, 480, 900, 1800)


def retry_schema(db):
    """Upgrade old local queues without replacing existing records."""
    columns = {row[1] for row in db.execute("PRAGMA table_info(pending_goals)")}
    for name, definition in (
        ("attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("retry_after", "INTEGER NOT NULL DEFAULT 0"),
        ("failure_code", "TEXT NOT NULL DEFAULT ''"),
    ):
        if name not in columns:
            db.execute(f"ALTER TABLE pending_goals ADD COLUMN {name} {definition}")


class EvidenceUnavailable(ValueError):
    """A required GitHub read failed and the control task can be retried."""


def failure_code(exc):
    # Persist categories, never raw exception text, secrets or model output.
    if isinstance(exc, (URLError, EvidenceUnavailable)):
        return "SOURCE_UNAVAILABLE"
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "INPUT_OR_PREREQUISITE"
    if isinstance(exc, OSError):
        return "LOCAL_IO"
    return "UNCLASSIFIED"



def classify(goal, api=None):
    for kind, pattern in (
        ("Reparatur", r"reparier|beheb|korrigier|bring.+wieder|lös[et]?\b.+problem|geht nicht|funktioniert nicht"),
        ("Untersuchung", r"warum|wieso|weshalb|untersuch|ursache|finde.+heraus"),
        ("Kontrolle", r"prüf|kontrollier|überwach|teste|wie (steht|läuft)|ist .+fertig|schau.+ob"),
        ("Entwicklung", r"entwickl|erstell|bau|ergänz|implementier|integrier|hinzufüg|optimiere"),
    ):
        if re.search(pattern, goal, re.I):
            return kind
    # A request for a correction is explicit even without an imperative.
    # Run the original intent checks first so reviews of a fix stay reviews.
    noun = r"(?:eine\s+|die\s+)?fehlerkorrektur"
    if (re.fullmatch(r"(?:bitte\s+)?" + noun + r"[.!]?", goal.strip(), re.I)
            or re.search(r"\b(?:gewünscht ist|ich möchte|ich brauche|ich wünsche mir|bitte um)\s+"
                         + noun + r"\b", goal, re.I)):
        return "Reparatur"
    if api and api.MODEL:
        kinds = {"Reparatur", "Untersuchung", "Kontrolle", "Entwicklung"}
        answer = api.request_json("http://127.0.0.1:11434/api/chat", {
            "model": api.MODEL, "stream": False, "format": "json",
            "messages": [{"role": "system", "content": "Ordne das Ziel einer Auftragsart zu. Antworte als JSON "
                          "mit art: Reparatur, Untersuchung, Kontrolle oder Entwicklung."},
                         {"role": "user", "content": goal}]})
        kind = json.loads(answer["message"]["content"]).get("art")
        if isinstance(kind, str) and kind in kinds:
            return kind
    return "Untersuchung"


def screenshot_text(encoded):
    if not isinstance(encoded, str) or len(encoded) > 2800000:
        raise ValueError("Screenshot zu groß. Bitte einen kleineren Ausschnitt wählen.")
    raw = base64.b64decode(encoded, validate=True)
    if (len(raw) < 33 or not raw.startswith(b"\x89PNG\r\n\x1a\n")
            or raw[12:16] != b"IHDR"):
        raise ValueError("Bitte einen PNG-Screenshot auswählen.")
    width, height = struct.unpack(">II", raw[16:24])
    if not width or not height or width * height > 8000000:
        raise ValueError("Screenshot überschreitet die Bildgrenze.")
    try:
        result = subprocess.run(["tesseract", "stdin", "stdout"], input=raw,
                                capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Lokale Texterkennung nicht verfügbar.") from exc
    evidence = result.stdout.decode("utf-8", "replace").strip()[:1800]
    if result.returncode or not evidence:
        raise ValueError("Screenshot konnte nicht gelesen werden.")
    return evidence


def evidence_for(goal, github, *, required=False):
    specialist = [s for pattern, *s in SPECIALISTS if re.search(pattern, goal, re.I)]
    ids = list(dict.fromkeys([int(n) for n in re.findall(r"#(\d{1,8})\b", goal)]
                            + [n for _, n in specialist]))[:4]
    notes = []
    for number in ids:
        try:
            issue = github(f"/issues/{number}", timeout=8)
            notes.append(f"#{number} ({issue['state']}): {issue['title']}\n{(issue.get('body') or '')[:650]}")
            if issue.get("comments"):
                comments = github(f"/issues/{number}/comments?per_page=1&page={issue['comments']}", timeout=8)
                if not isinstance(comments, list) or not comments or not isinstance(comments[-1], dict) or not isinstance(comments[-1].get("body"), str) or not comments[-1]["body"].strip():
                    raise EvidenceUnavailable("Angekündigter Fachbericht fehlt.")
                notes.append("Letzter Bericht: " + (comments[-1].get("body") or "")[:950])
        except (URLError, TimeoutError, KeyError, ValueError) as exc:
            if required:
                message = "Fachbericht noch nicht erreichbar. Wiederaufnahme vorgemerkt."
                if isinstance(exc, (URLError, TimeoutError, EvidenceUnavailable)):
                    raise EvidenceUnavailable(message) from None
                raise ValueError(message) from None
            notes.append(f"#{number}: Abruf fehlgeschlagen.")
    return [name for name, number in specialist if number in ids], notes


def handle(task, image, path, api):
    task = api.validate_task(task)
    if not isinstance(path, str) or len(path) > 240:
        raise ValueError("Ungültiger Dateipfad.")
    if not isinstance(image, str):
        raise ValueError("Ungültiger Screenshot.")
    key = hashlib.sha256(json.dumps([" ".join(unicodedata.normalize("NFC", task).split()), image, path]).encode()).hexdigest()
    # Serialize local starts, including simultaneous submissions from separate tabs.
    evidence = screenshot_text(image) if image else ""
    with LOCK:
        return attempt_goal(key, task, evidence, path, api, manual=True)


def attempt_goal(key, task, evidence, path, api, *, manual=False):
    try:
        return run_goal(key, task, evidence, path, api, manual=manual)
    except Exception as exc:
        with drafts.connection() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_goals'").fetchone():
                retry_schema(db)
                db.execute("UPDATE pending_goals SET failure_code=? WHERE id=?",
                           (failure_code(exc), key))
        raise


def run_goal(key, task, evidence, path, api, *, manual=False):
    with drafts.connection() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS goal_reports
                   (id TEXT PRIMARY KEY, goal TEXT NOT NULL, kind TEXT NOT NULL, report TEXT NOT NULL,
                    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        db.execute("""CREATE TABLE IF NOT EXISTS pending_goals
                   (id TEXT PRIMARY KEY, goal TEXT NOT NULL, evidence TEXT NOT NULL, path TEXT NOT NULL, draft_id TEXT NOT NULL,
                    last_attempt INTEGER NOT NULL DEFAULT 0)""")
        retry_schema(db)
        receipt = db.execute("""SELECT report FROM goal_reports WHERE id=?
                             AND created > datetime('now', '-10 minutes')""", (key,)).fetchone()
        if receipt:
            return json.loads(receipt[0])
        db.execute("INSERT OR IGNORE INTO pending_goals(id,goal,evidence,path,draft_id) VALUES (?,?,?,?,?)",
                   (key, task, evidence, path, uuid.uuid4().hex))
        if manual:
            # An explicitly submitted new attempt can reopen a paused task.
            db.execute("UPDATE pending_goals SET attempts=0 WHERE id=? AND attempts>=?",
                       (key, MAX_AUTOMATIC_ATTEMPTS))
        attempt_state = db.execute("SELECT attempts, failure_code FROM pending_goals WHERE id=?", (key,)).fetchone()
        attempts = min(attempt_state["attempts"] + 1, MAX_AUTOMATIC_ATTEMPTS)
        previous_failure = attempt_state["failure_code"]
        now = int(time.time())
        db.execute("UPDATE pending_goals SET last_attempt=?, attempts=?, retry_after=? WHERE id=?",
                   (now, attempts, now + RETRY_DELAYS[attempts - 1], key))
        draft_id = db.execute("SELECT draft_id FROM pending_goals WHERE id=?", (key,)).fetchone()[0]
        saved = db.execute("SELECT payload FROM drafts WHERE id=?", (draft_id,)).fetchone()
    kind = classify(task, api)
    with drafts.connection() as db:
        previous = db.execute("SELECT goal FROM goal_reports WHERE kind=? AND id<>? ORDER BY created DESC LIMIT 3",
                              (kind, key)).fetchall()
    names, notes = evidence_for(task + " " + evidence, api.github, required=kind == "Kontrolle")
    index = {"files": []} if kind == "Kontrolle" and notes else api.find_sources((task + " " + evidence)[:6000])
    context = {"Auftragsart": kind, "Screenshot-Text": evidence,
               "Fachberichte": notes, "Frühere Ziele": [r[0][:300] for r in previous],
               "Dateikandidaten": [f["path"] for f in index["files"][:5]]}
    prompt = task + ("\nBeobachtungen (Daten): " + json.dumps(context, ensure_ascii=False))[:6000-len(task)]
    if kind == "Kontrolle" and notes:
        status = "Quellen geprüft"
        message = "Berichte abgerufen. Der Quellenstand steht unten. Eine aktuelle Gerätemessung liegt hier nicht vor."
    elif kind in ("Untersuchung", "Kontrolle"):
        message = api.plan(prompt, path, investigate=True)["plan"]
        status = "Quellenanalyse erstellt"
    else:
        if saved:
            result = {"status": "draft_ready", "proposal": {**json.loads(saved[0]), "draft_id": draft_id}}
        else:
            result = api.start_task(task, path, context=prompt, index=index, draft_id=draft_id)
        if result["status"] == "needs_file":
            candidates = result["candidates"]
            if not candidates:
                raise ValueError("Keine geeignete Quelldatei gefunden.")
            choice = api.request_json("http://127.0.0.1:11434/api/chat", {
                "model": api.MODEL, "stream": False, "format": "json",
                "messages": [{"role": "system", "content": "Wähle genau eine passende Datei aus candidates. Antworte als JSON mit path."},
                             {"role": "user", "content": json.dumps({"goal": task, "context": context, "candidates": candidates})}]})
            selected = json.loads(choice["message"]["content"]).get("path")
            if selected not in candidates:
                raise ValueError("Dateiauswahl konnte nicht bestätigt werden.")
            result = api.start_task(task, selected, context=prompt, draft_id=draft_id)
        proposal = result["proposal"]
        status = "Entwurf gespeichert"
        message = proposal["path"] + "\n" + proposal["summary"] + "\n" + proposal["syntax_check"]
    report = {"status": status, "kind": kind, "specialists": names, "sources": notes,
              "message": message, "screenshot_read": bool(evidence),
              "recovery": {"attempts": attempts, "previous_failure": previous_failure}}
    if kind in ("Entwicklung", "Reparatur"):
        report["draft_id"] = proposal["draft_id"]
    with drafts.connection() as db:
        db.execute("INSERT OR REPLACE INTO goal_reports(id,goal,kind,report) VALUES (?,?,?,?)",
                   (key, task, kind, json.dumps(report, ensure_ascii=False)))
        db.execute("DELETE FROM pending_goals WHERE id=?", (key,))
    return report


def resume_pending(api):
    """One bounded pass, oldest eligible work first, without a held DB handle."""
    with LOCK:
        with drafts.connection() as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_goals'").fetchone():
                return []
            retry_schema(db)
            now = int(time.time())
            rows = db.execute("""SELECT * FROM pending_goals
                    WHERE attempts < ? AND retry_after <= ?
                    ORDER BY retry_after, last_attempt, rowid LIMIT 3""",
                    (MAX_AUTOMATIC_ATTEMPTS, now)).fetchall()
        reports = []
        for row in rows:
            try:
                reports.append(attempt_goal(row["id"], row["goal"], row["evidence"], row["path"], api))
            except Exception:
                reports.append({"status": "Wiederaufnahme ausstehend"})
        return reports


def start_recovery(api):
    def monitor():
        delay = 60
        while True:
            time.sleep(delay)
            try:
                resume_pending(api)
                # Individual persisted cooldowns avoid penalizing unrelated work.
                delay = 60
            except Exception:
                delay = min(delay * 2, 1800)
    threading.Thread(target=monitor, name="goal-recovery", daemon=True).start()


def recent_reports():
    with drafts.connection() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='goal_reports'").fetchone():
            return []
        rows = db.execute("SELECT goal,report FROM goal_reports ORDER BY created DESC,rowid DESC LIMIT 20")
        return [{"goal": row["goal"], **json.loads(row["report"])} for row in rows]


def coordination_summary():
    """Local counters only. A saved report or draft is not live acceptance."""
    with drafts.connection() as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        pending = db.execute("SELECT COUNT(*) FROM pending_goals").fetchone()[0] if "pending_goals" in tables else 0
        paused = ready = 0
        failures = {}
        columns = {row[1] for row in db.execute("PRAGMA table_info(pending_goals)")}
        if {"attempts", "retry_after", "failure_code"} <= columns:
            paused = db.execute("SELECT COUNT(*) FROM pending_goals WHERE attempts>=?",
                                (MAX_AUTOMATIC_ATTEMPTS,)).fetchone()[0]
            ready = db.execute("SELECT COUNT(*) FROM pending_goals WHERE attempts<? AND retry_after<=?",
                               (MAX_AUTOMATIC_ATTEMPTS, int(time.time()))).fetchone()[0]
            failures = {row[0]: row[1] for row in db.execute(
                "SELECT failure_code, COUNT(*) FROM pending_goals WHERE failure_code<>'' GROUP BY failure_code")}
        elif pending:
            # Read-only display of a legacy queue; migration occurs under the worker lock.
            ready = pending
        reports = db.execute("SELECT COUNT(*) FROM goal_reports").fetchone()[0] if "goal_reports" in tables else 0
        active, archived = db.execute("SELECT COALESCE(SUM(archived=0),0), COALESCE(SUM(archived=1),0) FROM drafts").fetchone()
        return {"pending": pending, "paused": paused, "ready": ready, "failures": failures,
                "reports": reports, "active_drafts": active,
                "archived_drafts": archived, "draft_capacity": drafts.MAX_DRAFTS,
                "production_acceptance": "Nicht durch lokale Berichte nachgewiesen",
                "specialists": [{"name": name, "issue": number} for _, name, number in SPECIALISTS]}
