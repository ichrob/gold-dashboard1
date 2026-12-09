import base64
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import activity
import app
import drafts


class QuietHandler(app.Handler):
    def log_message(self, *args):
        pass


class ActivityHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "private" / "drafts.sqlite3"
        self.db_patch = patch.object(drafts, "DB_PATH", self.database)
        self.db_patch.start()
        self.model_patch = patch.object(app, "MODEL", "test-model")
        self.model_patch.start()
        self.start_server()

    def start_server(self):
        self.server = app.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        self.port_patch = patch.object(app, "PORT", self.server.server_port)
        self.port_patch.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.port_patch.stop()

    def tearDown(self):
        self.stop_server()
        self.model_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def request(self, path, data=None, *, key=True, host=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        headers = {"Content-Type": "application/json"}
        if key:
            headers["X-Bob-Key"] = app.LOCAL_KEY
        if host is not None:
            headers["Host"] = host
        body = json.dumps(data) if data is not None else None
        try:
            connection.request("POST" if data is not None else "GET", path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            value = payload.decode() if response.getheader("Content-Type", "").startswith("text/html") else json.loads(payload)
            return response.status, value, dict(response.getheaders())
        finally:
            connection.close()

    def test_real_plan_route_retains_reply_after_server_and_browser_restart(self):
        source = "rootProject.name = 'BobEntwickler'\ninclude ':app'\n"
        reply = "Projekt BobEntwickler enthält das Modul :app. Prüfe die Gradle-Konfiguration."
        def remote(url, payload=None, headers=None, timeout=90):
            if url.startswith("https://api.github.com/"):
                return {"type": "file", "encoding": "base64", "size": len(source),
                        "content": base64.b64encode(source.encode()).decode()}
            self.assertEqual(url, "http://127.0.0.1:11434/api/chat")
            self.assertIn(source, payload["messages"][1]["content"])
            self.assertFalse(payload["stream"])
            started = activity.listing()
            self.assertEqual(len(started), 1)
            self.assertEqual(started[0]["status"], "started")
            return {"message": {"content": reply}}
        with patch.object(app, "request_json", side_effect=remote) as calls:
            status, result, _ = self.request("/api/plan", {"task": "Erstelle einen Prüfplan", "path": "bob-entwickler/android/settings.gradle"})
            self.assertEqual(calls.call_count, 2)
        self.assertEqual(status, 200)
        self.assertTrue(result["journal_saved"])
        self.assertEqual(result["plan"], reply)
        ident = result["request_id"]
        self.stop_server()
        self.start_server()
        status, page, headers = self.request("/")
        self.assertEqual(status, 200)
        self.assertEqual(headers["X-Bob-Console"], "activity-v1")
        self.assertIn("Auftragsverlauf", page)
        status, rows, _ = self.request("/api/activity")
        self.assertEqual(status, 200)
        self.assertEqual(rows[0]["id"], ident)
        self.assertNotIn("result", rows[0])
        status, saved, _ = self.request("/api/activity/get", {"id": ident})
        self.assertEqual(status, 200)
        self.assertEqual(saved["result"], {"plan": reply})
        self.assertEqual(saved["status"], "succeeded")

    def test_client_disconnect_before_reply_still_retains_exactly_one_result(self):
        entered, release, persisted = threading.Event(), threading.Event(), threading.Event()
        reply = "Antwort bleibt nach dem Schließen des Browsers erhalten."
        real_finish = activity.finish

        def operation(*args, **kwargs):
            entered.set()
            if not release.wait(3):
                raise TimeoutError("Synthetic client-disconnect fixture was not released")
            return {"plan": reply}

        def finish(*args, **kwargs):
            real_finish(*args, **kwargs)
            persisted.set()

        with patch.object(app, "plan", side_effect=operation) as plan, \
             patch.object(activity, "finish", side_effect=finish), \
             patch.object(self.server, "handle_error"):
            connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
            try:
                connection.request("POST", "/api/plan", body=json.dumps({"task": "Prüfe nach Browserabbruch"}),
                                   headers={"X-Bob-Key": app.LOCAL_KEY, "Content-Type": "application/json"})
                self.assertTrue(entered.wait(2))
                rows = activity.listing()
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["status"], "started")
                ident = rows[0]["id"]
            finally:
                # Close the real client socket before the operation can return.
                connection.close()
                release.set()
            self.assertTrue(persisted.wait(3))
            plan.assert_called_once()
            status, saved, _ = self.request("/api/activity/get", {"id": ident})
            self.assertEqual(status, 200)
            self.assertEqual(saved["status"], "succeeded")
            self.assertEqual(saved["result"], {"plan": reply})
            self.assertEqual(len(activity.listing()), 1)

    def test_new_history_routes_keep_host_and_key_guards(self):
        for path, body in (("/api/activity", None), ("/api/activity/get", {"id": "a" * 32})):
            with self.subTest(path=path):
                self.assertEqual(self.request(path, body, key=False)[0], 403)
                self.assertEqual(self.request(path, body, host="attacker.invalid")[0], 403)
        self.assertFalse(self.database.exists())

    def test_empty_history_read_does_not_create_private_state(self):
        self.assertEqual(self.request("/api/activity")[1], [])
        self.assertFalse(self.database.parent.exists())

    def test_public_ack_failure_is_recorded_without_creating_issue(self):
        with patch.object(app, "github") as github:
            status, body, _ = self.request("/api/tasks", {"task": "Prüfplan", "public_ack": False})
            github.assert_not_called()
        self.assertEqual(status, 400)
        self.assertTrue(body["journal_saved"])
        saved = activity.get(body["request_id"])
        self.assertEqual(saved["status"], "failed")
        self.assertEqual(saved["error_code"], "PUBLIC_ACK_REQUIRED")

    def test_timeout_records_safe_error_not_exception_text(self):
        with patch.object(app, "plan", side_effect=TimeoutError("Authorization: Bearer PRIVATE_VALUE")):
            status, body, _ = self.request("/api/plan", {"task": "Prüfplan"})
        self.assertEqual(status, 504)
        saved = activity.get(body["request_id"])
        self.assertEqual(saved["error_code"], "TIMEOUT")
        self.assertNotIn("PRIVATE_VALUE", json.dumps(saved))
        self.assertNotIn("PRIVATE_VALUE", json.dumps(body))

    def test_upstream_failure_identifies_the_service(self):
        with patch.object(app, "find_sources", return_value={"files": []}), patch.object(app, "urlopen", side_effect=TimeoutError("private")):
            status, body, _ = self.request("/api/plan", {"task": "Prüfplan"})
        self.assertEqual(status, 504)
        self.assertEqual(activity.get(body["request_id"])["error_code"], "OLLAMA_TIMEOUT")
        self.assertIsNone(app.CURRENT_REQUEST.get())

    def test_unwritable_journal_does_not_start_operation(self):
        with patch.object(activity, "begin", side_effect=ValueError("locked")), patch.object(app, "plan") as plan:
            status, body, _ = self.request("/api/plan", {"task": "Prüfplan"})
            plan.assert_not_called()
        self.assertEqual(status, 503)
        self.assertIn("nicht gestartet", body["error"])

    def test_receipt_failure_preserves_successful_external_result_without_retry(self):
        issue = {"number": 123, "html_url": "https://github.com/ichrob/gold-dashboard1/issues/123", "state": "open"}
        with patch.object(app, "github", return_value=issue) as github, patch.object(activity, "finish", side_effect=ValueError("disk error")):
            status, body, _ = self.request("/api/tasks", {"task": "Testauftrag", "public_ack": True})
            github.assert_called_once()
        self.assertEqual(status, 201)
        self.assertEqual(body["number"], 123)
        self.assertFalse(body["journal_saved"])
        self.assertIn("nicht allein deshalb erneut", body["journal_warning"])
        self.assertEqual(activity.get(body["request_id"])["status"], "started")

    def test_error_receipt_failure_is_explicit_without_reexecuting_operation(self):
        with patch.object(app, "plan", side_effect=TimeoutError()) as operation, patch.object(activity, "finish", side_effect=ValueError()):
            status, body, _ = self.request("/api/plan", {"task": "Prüfplan"})
            operation.assert_called_once()
        self.assertEqual(status, 504)
        self.assertFalse(body["journal_saved"])
        self.assertIn("journal_warning", body)

    def test_validated_empty_input_does_not_create_journal(self):
        with patch.object(app, "plan") as operation:
            self.assertEqual(self.request("/api/plan", {"task": ""})[0], 400)
            operation.assert_not_called()
        self.assertFalse(self.database.exists())

    def test_untrusted_draft_code_and_headers_are_not_duplicated_in_receipt(self):
        proposal = {"path": "sample.py", "summary": "Beispiel", "replacement": "PRIVATE_SOURCE",
                    "original": "PRIVATE_ORIGINAL", "diff": "PRIVATE_DIFF",
                    "headers": {"Authorization": "PRIVATE_HEADER"}, "draft_id": "b" * 32,
                    "status": "Vorschlag"}
        with patch.object(app, "start_task", return_value={"status": "draft_ready", "proposal": proposal}):
            status, body, _ = self.request("/api/start", {"task": "Erstelle Beispiel"})
        self.assertEqual(status, 200)
        saved = activity.get(body["request_id"])
        self.assertEqual(saved["result"]["proposal"]["draft_id"], "b" * 32)
        self.assertNotIn("PRIVATE_", json.dumps(saved))

    def test_known_runtime_secrets_are_redacted_before_receipt_storage(self):
        token = "runtime-value-used-only-in-test"
        local_key = "test-local-session-value"
        values = token + " " + local_key
        with patch.object(app, "TOKEN", token), patch.object(app, "LOCAL_KEY", local_key), patch.object(app, "plan", return_value={"plan": "Antwort " + values}):
            _, body, _ = self.request("/api/plan", {"task": "Prüfe " + values})
        saved = activity.get(body["request_id"])
        self.assertNotIn(token, json.dumps(saved))
        self.assertNotIn(local_key, json.dumps(saved))
        self.assertIn("[REDACTED]", saved["result"]["plan"])

    def test_history_read_does_not_add_receipts_or_modify_database(self):
        ident = activity.begin("plan", "Test")
        activity.finish(ident, result={"plan": "Antwort"})
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        self.request("/api/activity")
        self.request("/api/activity/get", {"id": ident})
        self.assertEqual(len(activity.listing()), 1)
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), before)

    def test_journal_shape_for_each_supported_request_kind(self):
        for route, kind, function, reply in (
            ("/api/plan", "plan", "plan", {"plan": "Antwort"}),
            ("/api/proposal", "proposal", "propose_change", {"path": "x.py", "summary": "Test"}),
            ("/api/start", "start", "start_task", {"status": "needs_file", "candidates": ["x.py"]}),
            ("/api/goal", "goal", None, {"kind": "Kontrolle", "status": "checked", "message": "Beleg", "sources": ["x.py"]}),
        ):
            target = patch.object(app.goals, "handle", return_value=reply) if function is None else patch.object(app, function, return_value=reply)
            with self.subTest(route=route), target:
                status, response, _ = self.request(route, {"task": "Prüfe Beispiel"})
                self.assertEqual(status, 200)
                saved = activity.get(response["request_id"])
                self.assertEqual(saved["kind"], kind)
                self.assertEqual(saved["status"], "succeeded")


if __name__ == "__main__":
    unittest.main()

