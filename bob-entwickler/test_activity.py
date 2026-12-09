import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import activity
import drafts


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "private" / "state.sqlite3"
        self.patch = patch.object(drafts, "DB_PATH", self.path)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(Path(activity.__file__).resolve()), *args],
            env={"PATH": os.defpath, "BOB_DEV_STATE": str(self.path), "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, timeout=8)

    def fingerprint(self):
        return {str(path.relative_to(self.tmp.name)): (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_mode)
                for path in Path(self.tmp.name).rglob("*") if path.is_file()}

    def test_committed_start_and_result_survive_separate_process(self):
        ident = activity.begin("plan", "Projekt prüfen", "bob-entwickler/android/settings.gradle", "local-test")
        receipt = activity.get(ident)
        self.assertEqual(receipt["status"], "started")
        self.assertIsNone(receipt["result"])
        self.assertEqual(len(ident), 32)
        activity.finish(ident, result={"plan": "Projekt BobEntwickler; Modul :app. ✓"})
        run = self.cli("--id", ident)
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        result = json.loads(run.stdout)
        self.assertEqual(result["entry"]["id"], ident)
        self.assertEqual(result["entry"]["status"], "succeeded")
        self.assertEqual(result["entry"]["result"]["plan"], "Projekt BobEntwickler; Modul :app. ✓")
        self.assertFalse(result["truncated"])

    def test_failed_receipt_and_terminal_receipt_are_durable(self):
        ident = activity.begin("plan", "Aufgabe")
        activity.finish(ident, error_code="MODEL_TIMEOUT", error_message="Lokale KI antwortete nicht rechtzeitig.")
        expected = activity.get(ident)
        self.assertEqual(expected["status"], "failed")
        self.assertEqual(expected["error_code"], "MODEL_TIMEOUT")
        with self.assertRaises(ValueError):
            activity.finish(ident, result={"plan": "Falscher späterer Erfolg"})
        self.assertEqual(activity.get(ident), expected)

    def test_unfinished_start_is_not_promoted_to_live_or_failed(self):
        ident = activity.begin("goal", "Abgebrochener Browser")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE activity_journal SET created=?,updated=? WHERE id=?", ("2000-01-01", "2000-01-01", ident))
        run = self.cli()
        result = json.loads(run.stdout)
        self.assertEqual(result["entries"][0]["status"], "started")
        self.assertIn("keinen laufenden Prozess", result["status_note"])
        self.assertEqual(activity.get(ident)["status"], "started")

    def test_missing_database_is_not_created_by_readers_or_cli(self):
        self.assertEqual(activity.listing(), [])
        self.assertFalse(activity.diagnostic_snapshot()["available"])
        with self.assertRaises(ValueError):
            activity.get("0" * 32)
        run = self.cli()
        self.assertEqual(run.returncode, 0)
        self.assertFalse(json.loads(run.stdout)["available"])
        self.assertFalse(self.path.parent.exists())

    def test_existing_database_without_journal_is_not_migrated_by_cli(self):
        with drafts.connection() as db:
            db.execute("CREATE TABLE existing_record (value TEXT)")
            db.execute("INSERT INTO existing_record VALUES ('keep')")
        before = self.fingerprint()
        run = self.cli()
        self.assertEqual(run.returncode, 0)
        self.assertFalse(json.loads(run.stdout)["available"])
        self.assertEqual(self.fingerprint(), before)
        with sqlite3.connect(self.path) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='activity_journal'").fetchone())

    def test_all_status_reads_leave_database_bytes_and_permissions_unchanged(self):
        ident = activity.begin("plan", "Aufgabe")
        activity.finish(ident, result={"plan": "Gespeicherte Antwort"})
        self.path.chmod(0o440)
        before = self.fingerprint()
        activity.listing()
        activity.get(ident)
        activity.diagnostic_snapshot()
        activity.diagnostic_snapshot(ident=ident)
        run = self.cli("--id", ident)
        self.assertEqual(run.returncode, 0)
        self.assertEqual(self.fingerprint(), before)

    def test_default_diagnostic_excludes_task_path_model_answers_and_error_text(self):
        ident = activity.begin("goal", "PRIVATE_TASK_438", "private/path_439", "private-model-440")
        activity.finish(ident, result={"message": "PRIVATE_RESULT_441"},
                        error_code="MODEL_FAILED", error_message="PRIVATE_ERROR_442")
        result = activity.diagnostic_snapshot()
        output = json.dumps(result)
        for value in ("PRIVATE_TASK_438", "private/path_439", "private-model-440", "PRIVATE_RESULT_441", "PRIVATE_ERROR_442"):
            self.assertNotIn(value, output)
        self.assertEqual(result["entries"][0]["id"], ident)
        self.assertEqual(result["entries"][0]["error_code"], "MODEL_FAILED")
        self.assertFalse(result["content_included"])
        listing = activity.listing()[0]
        self.assertEqual(listing["task"], "PRIVATE_TASK_438")
        self.assertNotIn("result", listing)
        self.assertNotIn("error_message", listing)

    def test_explicit_id_reads_exactly_one_record(self):
        first = activity.begin("plan", "FIRST_TASK")
        activity.finish(first, result={"plan": "FIRST_RESULT"})
        second = activity.begin("plan", "SECOND_TASK")
        activity.finish(second, result={"plan": "SECOND_RESULT"})
        result = activity.diagnostic_snapshot(ident=first)
        self.assertEqual(result["entry"]["id"], first)
        self.assertIn("FIRST_RESULT", json.dumps(result))
        self.assertNotIn("SECOND", json.dumps(result))

    def test_utf8_result_and_cli_limits_include_markers_and_newline(self):
        ident = activity.begin("plan", "Aufgabe")
        text = ('🧪 Ä漢字 "Zitat"\n' * 20000)
        activity.finish(ident, result={"plan": text, "test": "weiteres Feld"})
        record = activity.get(ident)
        self.assertTrue(record["truncated"])
        self.assertIn("result", record["truncation"])
        self.assertLessEqual(len(json.dumps(record["result"], ensure_ascii=False, sort_keys=True).encode()), activity.MAX_RESULT_BYTES)
        run = self.cli("--id", ident)
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        self.assertLessEqual(len(run.stdout), 7000)
        self.assertLess(len(run.stdout), 8192)
        output = json.loads(run.stdout)
        self.assertTrue(output["truncated"])
        self.assertEqual(output["entry"]["id"], ident)
        self.assertEqual(output["entry"]["status"], "succeeded")
        self.assertIn("gekürzt", output["entry"]["result"]["plan"])

    def test_smaller_diagnostic_budget_remains_valid_json(self):
        ident = activity.begin("plan", "🧪" * 3000)
        activity.finish(ident, result={"plan": "漢字" * 50000})
        for budget in (256, 512, 1024, 7000, 50000):
            with self.subTest(budget=budget):
                result = activity.diagnostic_snapshot(ident=ident, max_bytes=budget)
                encoded = (json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode()
                self.assertLessEqual(len(encoded), min(budget, 7000))
                self.assertTrue(result["truncated"])
                if "entry" in result:
                    self.assertEqual(result["entry"]["id"], ident)
                    self.assertEqual(result["entry"]["status"], "succeeded")

    def test_large_listing_is_bounded_without_including_content(self):
        for index in range(50):
            activity.begin("plan", "Private Aufgabe " + str(index))
        result = activity.diagnostic_snapshot(limit=50, max_bytes=1000)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len((json.dumps(result, ensure_ascii=False, sort_keys=True) + "\n").encode()), 1000)
        self.assertGreater(len(result["entries"]), 0)
        self.assertLess(len(result["entries"]), 50)
        self.assertNotIn("Private Aufgabe", json.dumps(result))

    def test_text_truncation_metadata_is_visible(self):
        ident = activity.begin("plan", "🧪" * 6000, "x" * 2000, "model" * 100)
        record = activity.get(ident)
        self.assertTrue(record["truncated"])
        self.assertEqual(set(record["truncation"]), {"task", "path", "model"})
        self.assertLessEqual(len(record["task"].encode()), 6000)
        self.assertLessEqual(len(record["path"].encode()), 960)
        self.assertLessEqual(len(record["model"].encode()), 256)

    def test_retention_preserves_started_and_other_tables(self):
        original = "x = 1\n"
        draft = drafts.save("Vorhandener Entwurf", {"path": "sample.py", "base_sha256": hashlib.sha256(original.encode()).hexdigest()}, original)
        with drafts.connection() as db:
            db.execute("CREATE TABLE goal_reports (id TEXT PRIMARY KEY, report TEXT)")
            db.execute("CREATE TABLE pending_goals (id TEXT PRIMARY KEY, goal TEXT)")
            db.execute("INSERT INTO goal_reports VALUES ('r1', 'original report')")
            db.execute("INSERT INTO pending_goals VALUES ('p1', 'original pending')")
        previous_draft = drafts.get(draft)
        with patch.object(activity, "MAX_ENTRIES", 3):
            started = activity.begin("goal", "Beginn ohne Abschluss")
            oldest = activity.begin("plan", "Alt")
            activity.finish(oldest, result={"plan": "Alt"})
            newer = activity.begin("plan", "Neu")
            activity.finish(newer, error_code="TEST_FAILED")
            replacement = activity.begin("plan", "Ersetzt nur alten Abschluss")
            self.assertEqual({item["id"] for item in activity.listing()}, {started, newer, replacement})
            with self.assertRaises(ValueError):
                activity.get(oldest)
        self.assertEqual(drafts.get(draft), previous_draft)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT * FROM goal_reports").fetchall(), [("r1", "original report")])
            self.assertEqual(db.execute("SELECT * FROM pending_goals").fetchall(), [("p1", "original pending")])

    def test_one_hundred_open_receipts_are_preserved_at_capacity(self):
        ids = {activity.begin("plan", "Offen " + str(index)) for index in range(100)}
        with self.assertRaisesRegex(ValueError, "voll"):
            activity.begin("plan", "Darf nichts verdrängen")
        self.assertEqual({row["id"] for row in activity.listing(100)}, ids)
        self.assertTrue(all(row["status"] == "started" for row in activity.listing(100)))

    def test_concurrent_begin_finish_are_unique_and_complete(self):
        def run(index):
            ident = activity.begin("plan", "Parallel " + str(index))
            activity.finish(ident, result={"plan": "Antwort " + str(index)})
            return ident
        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(run, range(24)))
        records = activity.listing(100)
        self.assertEqual(len(set(ids)), 24)
        self.assertEqual({row["id"] for row in records}, set(ids))
        self.assertTrue(all(row["status"] == "succeeded" for row in records))
        for ident in ids:
            self.assertIn("Antwort", activity.get(ident)["result"]["plan"])

    def test_local_writers_complete_without_competing_sqlite_busy_waits(self):
        # Model short filesystem commits without SQLite's retry backoff. Local
        # HTTP threads must coordinate their own writes, not race for DB locks.
        ids = [activity.begin("plan", "Parallel " + str(index)) for index in range(8)]
        connect = sqlite3.connect
        barrier = threading.Barrier(8)

        class BriefCommit(sqlite3.Connection):
            def commit(self):
                time.sleep(0.01)
                return super().commit()

        def connection(*args, **kwargs):
            kwargs["factory"] = BriefCommit
            db = connect(*args, **kwargs)
            db.execute("PRAGMA busy_timeout=0")
            return db

        def finish(ident):
            barrier.wait()
            activity.finish(ident, result={"plan": "Antwort"})

        with patch.object(activity.sqlite3, "connect", side_effect=connection):
            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(finish, ids))
        self.assertTrue(all(activity.get(ident)["status"] == "succeeded" for ident in ids))

    def test_concurrent_capacity_and_terminal_receipts_cannot_race(self):
        barrier = threading.Barrier(8)
        def begin(index):
            barrier.wait()
            try:
                return activity.begin("plan", "Parallel " + str(index))
            except ValueError:
                return None
        with patch.object(activity, "MAX_ENTRIES", 4), ThreadPoolExecutor(max_workers=8) as pool:
            ids = [ident for ident in pool.map(begin, range(8)) if ident is not None]
        self.assertEqual(len(ids), 4)
        self.assertEqual(len(activity.listing()), 4)
        barrier = threading.Barrier(2)
        def finish(value):
            barrier.wait()
            try:
                activity.finish(ids[0], result={"plan": value})
                return value
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = [value for value in pool.map(finish, ("A", "B")) if value is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(activity.get(ids[0])["result"]["plan"], winners[0])

    def test_locked_database_fails_quickly_without_raw_details(self):
        ident = activity.begin("plan", "Vorhanden")
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        db.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError, "kurzzeitig belegt") as error:
            activity.finish(ident, result={"plan": "Darf nicht teilweise geschrieben werden"})
        self.assertLess(time.monotonic() - started, 2)
        self.assertNotIn(str(self.path), str(error.exception))
        db.rollback()
        self.assertEqual(activity.get(ident)["status"], "started")
        activity.finish(ident, result={"plan": "Nach Freigabe gespeichert"})
        self.assertEqual(activity.get(ident)["status"], "succeeded")

    def test_local_writer_wait_is_bounded_and_does_not_start_work(self):
        with activity._WRITE_LOCK:
            started = time.monotonic()
            with self.assertRaisesRegex(ValueError, "kurzzeitig belegt"):
                activity.begin("plan", "Nicht begonnen")
            self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(self.path.exists())
        ident = activity.begin("plan", "Danach begonnen")
        self.assertEqual(activity.get(ident)["status"], "started")

    def test_commit_uses_only_remaining_lock_wait_budget(self):
        ident = activity.begin("plan", "Vorhanden")
        connect = sqlite3.connect
        commit_timeouts = []

        class CaptureCommit(sqlite3.Connection):
            def commit(self):
                commit_timeouts.append(self.execute("PRAGMA busy_timeout").fetchone()[0])
                return super().commit()

        def connection(*args, **kwargs):
            kwargs["factory"] = CaptureCommit
            return connect(*args, **kwargs)

        for elapsed, expected_ms in ((0.375, 125), (0.75, 0)):
            with self.subTest(elapsed=elapsed):
                with patch.object(activity.sqlite3, "connect", side_effect=connection), \
                        patch.object(activity.time, "monotonic", side_effect=(100., 100.125, 100. + elapsed)):
                    with activity._database(write=True) as db:
                        db.execute("UPDATE activity_journal SET task=? WHERE id=?", ("Geprüft", ident))
                self.assertEqual(commit_timeouts[-1], expected_ms)
        self.assertEqual(activity.get(ident)["task"], "Geprüft")

    def test_credentials_are_masked_before_storage(self):
        known = "private-runtime-value-9988"
        gh = "ghp_" + "Z" * 36
        bearer = "secretBearerValue123456"
        pem_value = "PRIVATEKEYMATERIAL9988"
        text = (f"Known {known}\nAuthorization: Bearer {bearer}\nCookie: id=secretCookie9988\n"
                f"password=secretPassword9988\n{gh}\nhttps://user:secretUrlPassword9988@example.invalid/"
                "?api_key=secretQueryValue9988&sig=secretSignature9988\n"
                f"-----BEGIN PRIVATE KEY-----\n{pem_value}\n-----END PRIVATE KEY-----")
        ident = activity.begin("plan", text, model=known, secrets=(known,))
        activity.finish(ident, result={"plan": text, "headers": {"odd_header": "rawHeader9988"},
                                      "environment": {"odd_env": "rawEnv9988"}, "apiKey": "rawApiKey9988"},
                        secrets=(known,))
        raw = self.path.read_bytes()
        for value in (known, gh, bearer, pem_value, "secretCookie9988", "secretPassword9988", "secretUrlPassword9988",
                      "secretQueryValue9988", "secretSignature9988", "rawHeader9988", "rawEnv9988", "rawApiKey9988"):
            self.assertNotIn(value.encode(), raw)
        record = activity.get(ident)
        self.assertIn(activity.MASK, record["task"])
        self.assertEqual(record["result"]["headers"], activity.MASK)
        self.assertEqual(record["result"]["environment"], activity.MASK)

    def test_secret_keys_truncated_token_and_error_are_not_persisted(self):
        secret = "knownsecretfield9988"
        ident = activity.begin("plan", "x" * 5980 + " Bearer tokenAcrossTheBoundary99889988")
        activity.finish(ident, result={secret: "value"}, error_code=secret,
                        error_message="safe " + secret, secrets=(secret,))
        raw = self.path.read_bytes()
        self.assertNotIn(secret.encode(), raw)
        self.assertNotIn(b"tokenAcrossTheBoundary", raw)
        self.assertEqual(activity.get(ident)["error_code"], "REDACTED_ERROR")

    def test_unterminated_private_key_and_traceback_are_not_retained(self):
        ident = activity.begin("plan", "Aufgabe")
        activity.finish(ident, result={"plan": "-----BEGIN RSA PRIVATE KEY-----\nUNTERMINATEDSECRET9988"},
                        error_message="Traceback (most recent call last):\n PRIVATE_EXCEPTION9988")
        raw = self.path.read_bytes()
        self.assertNotIn(b"UNTERMINATEDSECRET9988", raw)
        self.assertNotIn(b"PRIVATE_EXCEPTION9988", raw)

    def test_long_separator_text_does_not_stall_credential_masking(self):
        script = ("import activity; ident=activity.begin('plan','Aufgabe'); "
                  "activity.finish(ident,result={'plan':'a-'*30000+'\\n'*30000}); "
                  "print(activity.get(ident)['status'])")
        run = subprocess.run([sys.executable, "-B", "-c", script], cwd=Path(activity.__file__).resolve().parent,
                             env={"PATH": os.defpath, "BOB_DEV_STATE": str(self.path)},
                             capture_output=True, timeout=8)
        self.assertEqual((run.returncode, run.stdout, run.stderr), (0, b"succeeded\n", b""))

    def test_unsupported_values_do_not_close_receipt_or_call_repr(self):
        class Unsafe:
            def __str__(self):
                raise AssertionError("must never render object")
            __repr__ = __str__
        ident = activity.begin("plan", "Aufgabe")
        for value in (Unsafe(), float("nan"), float("inf"), 2 ** 100, b"raw", {"nested": Unsafe()}):
            with self.subTest(type=type(value).__name__):
                with self.assertRaises(ValueError):
                    activity.finish(ident, result=value)
                self.assertEqual(activity.get(ident)["status"], "started")
        cyclic = []
        cyclic.append(cyclic)
        with self.assertRaises(ValueError):
            activity.finish(ident, result=cyclic)

    def test_collection_limits_are_visible(self):
        ident = activity.begin("plan", "Aufgabe")
        activity.finish(ident, result={"items": list(range(100))})
        record = activity.get(ident)
        self.assertEqual(len(record["result"]["items"]), 50)
        self.assertTrue(record["truncation"]["result"]["content_omitted"])

    def test_corrupt_record_and_invalid_cli_input_only_return_bounded_safe_error(self):
        ident = activity.begin("plan", "Aufgabe")
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE activity_journal SET result=? WHERE id=?", ("PRIVATE_BROKEN_JSON9988", ident))
        before = self.fingerprint()
        for args in (("--id", ident), ("--id", "INVALID_PRIVATE_ID9988"), ("--limit", "100000"),
                     ("--bad-argument", "PRIVATE_ARGUMENT9988" * 1000)):
            run = self.cli(*args)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stderr, b"")
            self.assertLessEqual(len(run.stdout), 7000)
            self.assertEqual(json.loads(run.stdout)["error_code"], "ACTIVITY_DIAGNOSTIC_UNAVAILABLE")
            self.assertNotIn(b"PRIVATE_", run.stdout)
        self.assertEqual(self.fingerprint(), before)

    def test_corrupt_stored_types_and_deep_json_never_emit_tracebacks(self):
        ident = activity.begin("plan", "Aufgabe")
        cases = (
            ("result", sqlite3.Binary(b"PRIVATE_BLOB9988")),
            ("result", "[" * 25000 + "0" + "]" * 25000),
            ("truncation", sqlite3.Binary(b"PRIVATE_TRUNCATION9988")),
            ("truncation", '{"result":{"stored_bytes":"PRIVATE_VALUE9988"}}'),
            ("task", sqlite3.Binary(b"PRIVATE_TASK9988")),
        )
        for column, value in cases:
            with self.subTest(column=column, value_type=type(value).__name__):
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute("UPDATE activity_journal SET result='null',truncation='{}',task='Aufgabe' WHERE id=?", (ident,))
                    # Only fixed test-owned column names, never caller input.
                    db.execute("UPDATE activity_journal SET " + column + "=? WHERE id=?", (value, ident))
                before = self.fingerprint()
                with self.assertRaises(ValueError):
                    activity.get(ident)
                run = self.cli("--id", ident)
                self.assertEqual((run.returncode, run.stderr), (1, b""))
                self.assertLessEqual(len(run.stdout), 7000)
                self.assertEqual(json.loads(run.stdout)["error_code"], "ACTIVITY_DIAGNOSTIC_UNAVAILABLE")
                self.assertNotIn(b"PRIVATE_", run.stdout)
                self.assertEqual(self.fingerprint(), before)

    def test_stored_depth_guard_does_not_depend_on_decoder_recursion(self):
        ident = activity.begin("plan", "Aufgabe")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE activity_journal SET result='0' WHERE id=?", (ident,))
        deep = 0
        for _ in range(25000):
            deep = [deep]
        original_loads = json.loads

        def decoded(text):
            return deep if text == "0" else original_loads(text)

        before = self.fingerprint()
        # Simulate a decoder that successfully returns a deeply nested object,
        # independent of the Python version running this regression.
        with patch.object(activity.json, "loads", side_effect=decoded):
            with self.assertRaisesRegex(ValueError, "Strukturgrenze"):
                activity.get(ident)
            output = io.StringIO()
            with redirect_stdout(output):
                code = activity.main(["--id", ident])
        self.assertEqual(code, 1)
        self.assertEqual(original_loads(output.getvalue())["error_code"], "ACTIVITY_DIAGNOSTIC_UNAVAILABLE")
        self.assertLessEqual(len(output.getvalue().encode("utf-8")), 7000)
        self.assertEqual(self.fingerprint(), before)

    def test_stored_container_and_node_limits_reject_oversized_shapes(self):
        ident = activity.begin("plan", "Aufgabe")
        cases = (
            [0] * (activity.MAX_RESULT_ITEMS + 1),
            [[[0] * 10 for _ in range(50)] for _ in range(50)],
        )
        for value in cases:
            encoded = json.dumps(value, separators=(",", ":"))
            self.assertLess(len(encoded.encode("utf-8")), activity.MAX_RESULT_BYTES)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE activity_journal SET result=? WHERE id=?", (encoded, ident))
            before = self.fingerprint()
            with self.assertRaisesRegex(ValueError, "Strukturgrenze"):
                activity.get(ident)
            run = self.cli("--id", ident)
            self.assertEqual((run.returncode, run.stderr), (1, b""))
            self.assertEqual(json.loads(run.stdout)["error_code"], "ACTIVITY_DIAGNOSTIC_UNAVAILABLE")
            self.assertEqual(self.fingerprint(), before)

    def test_valid_writer_markers_and_many_masked_nodes_remain_readable(self):
        deep = "Ende"
        for _ in range(20):
            deep = [deep]
        ident = activity.begin("plan", "Tiefe Eingabe wird vor Speicherung gekürzt")
        activity.finish(ident, result=deep)
        record = activity.get(ident)
        self.assertEqual(record["status"], "succeeded")
        self.assertTrue(record["truncated"])
        self.assertIn(activity.SHORTENED, json.dumps(record["result"], ensure_ascii=False))

        # Masked values bypass the cleaner's visit counter. A valid writer
        # result can therefore have more than 500 output nodes.
        ident = activity.begin("plan", "Viele maskierte Felder")
        activity.finish(ident, result={"items": [
            {"token_" + str(index): "DO_NOT_KEEP" for index in range(50)}
            for _ in range(40)
        ]})
        record = activity.get(ident)
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual(len(record["result"]["items"]), 40)
        self.assertTrue(all(value == activity.MASK for item in record["result"]["items"] for value in item.values()))

    def test_wal_after_crash_without_shm_is_refused_without_side_effects(self):
        ident = activity.begin("plan", "OLD_MAIN_COPY9988")
        activity.finish(ident, result={"plan": "Antwort"})
        script = (
            "import os,sqlite3,sys; db=sqlite3.connect(sys.argv[1]); "
            "db.execute('PRAGMA journal_mode=WAL'); "
            "db.execute(\"UPDATE activity_journal SET task='NEWEST_WAL_COPY9988'\"); "
            "db.commit(); os._exit(0)"
        )
        run = subprocess.run([sys.executable, "-c", script, str(self.path)], capture_output=True, timeout=8)
        self.assertEqual((run.returncode, run.stderr), (0, b""))
        wal = Path(str(self.path) + "-wal")
        shm = Path(str(self.path) + "-shm")
        self.assertTrue(wal.is_file())
        shm.unlink(missing_ok=True)
        before = self.fingerprint()
        run = self.cli("--id", ident)
        self.assertEqual((run.returncode, run.stderr), (1, b""))
        self.assertEqual(json.loads(run.stdout)["error_code"], "ACTIVITY_DIAGNOSTIC_UNAVAILABLE")
        self.assertNotIn(b"OLD_MAIN_COPY9988", run.stdout)
        self.assertNotIn(b"NEWEST_WAL_COPY9988", run.stdout)
        self.assertFalse(shm.exists())
        self.assertEqual(self.fingerprint(), before)

    def test_wal_header_without_sidecars_is_also_explicitly_refused(self):
        activity.begin("plan", "Aufgabe")
        db = sqlite3.connect(self.path)
        self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        db.close()
        self.assertFalse(Path(str(self.path) + "-wal").exists())
        self.assertFalse(Path(str(self.path) + "-shm").exists())
        before = self.fingerprint()
        with self.assertRaisesRegex(ValueError, "WAL"):
            activity.listing()
        run = self.cli()
        self.assertEqual((run.returncode, run.stderr), (1, b""))
        self.assertEqual(self.fingerprint(), before)

    def test_invalid_arguments_do_not_create_database(self):
        for limit in (0, -1, 101, True, "5"):
            with self.assertRaises(ValueError):
                activity.listing(limit)
        for ident in ("", "0" * 31, "A" * 32, "' OR 1=1 --", None):
            with self.assertRaises(ValueError):
                activity.get(ident)
        with self.assertRaises(ValueError):
            activity.begin("plan", "Aufgabe", secrets="not-a-sequence-of-values")
        self.assertFalse(self.path.parent.exists())


if __name__ == "__main__":
    unittest.main()
