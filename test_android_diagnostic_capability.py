"""Actual loopback HTTP boundary and paired snapshot capability receipts."""
import copy
import json
import re
import threading
import unittest
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

import android_telemetry as telemetry
import android_telemetry_http as boundary


class _Cursor:
    def __init__(self, row=None, rowcount=1):
        self.row = row
        self.rowcount = rowcount

    def fetchone(self):
        return self.row


class _SnapshotStore:
    """Only the authenticated device lookup and snapshot write, no network/DB."""
    def __init__(self):
        self.digest = telemetry.token_hash('a' * 64)
        self.reports = []

    def execute(self, query, values=()):
        if query.startswith('SELECT token_hash,workflow_reports FROM'):
            return _Cursor((self.digest, []) if values == (self.digest,) else None)
        if query.startswith('UPDATE bob_android_diagnostic_devices SET payload='):
            self.reports.append(json.loads(values[0]))
            return _Cursor()
        raise AssertionError('Unexpected test database operation')


class CapabilityHttpTests(unittest.TestCase):
    def setUp(self):
        self.store = _SnapshotStore()
        self.calls = 0
        cloud = patch.object(telemetry.handset_cloud, 'enabled', return_value=False)
        cloud.start()
        self.addCleanup(cloud.stop)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def authenticated(self):
                return False

            def do_POST(self):
                boundary.route(self, 'POST', self.path, owner.forward)

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'poll_interval': 0.01})
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.assertFalse(self.thread.is_alive())

    def forward(self, request):
        self.calls += 1
        try:
            return telemetry.handle(self.store, request)
        except (PermissionError, ValueError) as exc:
            # The private push HTTP boundary uses these fixed error statuses.
            raise HTTPError('http://synthetic.invalid', 401 if isinstance(exc, PermissionError) else 400,
                            'rejected', {}, None) from None

    def report(self, reason=False):
        at = datetime.now(timezone.utc).isoformat()
        probe = dict(runId=uuid.uuid4().hex, endedAt=at, result='LOCAL_PIN_INTERRUPTED',
                     completed=False, marketStatus='NOT_OBSERVED')
        if reason:
            probe['interruptionReason'] = 'USER_TOUCH'
        return dict(reportId=uuid.uuid4().hex, observedAt=at, appVersionCode=11668,
                    lastCode='NONE', lastEventAt=None, pinProbe=probe,
                    **{key: False for key in telemetry.BOOLS})

    def send(self, value, credential='a' * 64):
        headers = {'Content-Type': 'application/json'}
        if credential is not None:
            headers['Authorization'] = 'Bearer ' + credential
        request = Request('http://127.0.0.1:' + str(self.server.server_port) +
                          '/api/android-diagnostics/report',
                          data=json.dumps(value).encode(), headers=headers, method='POST')
        try:
            response = urlopen(request, timeout=2)
        except HTTPError as exc:
            response = exc
        with response:
            return response.code, json.loads(response.read())

    def test_old_client_snapshot_gets_bound_capability_without_an_extra_request(self):
        value = self.report()
        status, response = self.send(value)
        self.assertEqual(status, 200)
        self.assertEqual(response, dict(ok=True, saved=True, reportId=value['reportId'],
            diagnosticCapabilities={'pinProbeInterruptionReasonV1': True}))
        self.assertEqual(self.store.reports, [value])
        self.assertEqual(self.calls, 1)
        self.assertNotIn('a' * 64, json.dumps(response))

    def test_new_client_reason_survives_exact_ack_and_normal_retry(self):
        value = self.report(reason=True)
        first = self.send(value)
        retry = self.send(value)
        self.assertEqual(first, retry)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[1]['reportId'], value['reportId'])
        self.assertEqual(self.store.reports, [value, value])

    def test_unpaired_invalid_or_unknown_fields_never_receive_capability(self):
        value = self.report(reason=True)
        cases = [(value, None, 401), (value, 'b' * 64, 401)]
        for key, invalid in (('interruptionReason', 'private free text'),
                             ('unexpectedField', True)):
            bad = copy.deepcopy(value)
            bad['pinProbe'][key] = invalid
            cases.append((bad, 'a' * 64, 400))
        for report, credential, expected in cases:
            with self.subTest(credential_present=credential is not None, expected=expected):
                status, response = self.send(report, credential)
                self.assertEqual(status, expected)
                self.assertNotIn('diagnosticCapabilities', response)
                self.assertNotIn('private free text', json.dumps(response))
        self.assertEqual(self.store.reports, [])

    def test_existing_handler_preserves_old_server_ack_without_inventing_capability(self):
        value = self.report()
        legacy = dict(ok=True, saved=True, reportId=value['reportId'])
        with patch.object(self, 'forward', return_value=legacy) as forwarded:
            self.assertEqual(self.send(value), (200, legacy))
        self.assertEqual(forwarded.call_count, 1)

    def test_device_package_identifier_is_bounded_before_ack(self):
        value = self.report()
        value['pinProbe']['result'] = 'LOCAL_PIN_DIALOG_UNRECOGNIZED'
        context = dict(rootKind='OTHER', focusedKind='UNAVAILABLE', sameWindow=True,
                       fingerprintProgress='RETURNED')
        check = dict(phase='BEFORE_PIN', owner='OTHER', stage='OWNER_CHECK',
                     **{key: False for key in telemetry.PIN_DIALOG_BOOLS})
        value['pinProbe']['dialogCheck'] = check
        for name in ('A' * 200, 'A' * 201, '.'.join(['a'] * 17)):
            check['ownerContext'] = context | {'packageEvidence':dict(name=name, resolution='NOT_RESOLVED')}
            status, response = self.send(value)
            self.assertEqual(status, 400)
            self.assertNotIn('diagnosticCapabilities', response)
        self.assertEqual(self.store.reports, [])
        check['ownerContext'] = context | {'packageEvidence':
            dict(name='a.' + 'A' * 198, resolution='NOT_RESOLVED')}
        self.assertEqual(self.send(value)[0], 200)
        self.assertEqual(self.store.reports, [value])

    def test_capability_name_matches_android_protocol(self):
        source = (Path(__file__).parent / 'android_companion/app/src/main/java/'
                  'ch/bob/degirocompanion/DiagnosticCapabilityPolicy.kt').read_text()
        name = re.search(r'const val INTERRUPTION_REASON = "([A-Za-z0-9]+)"', source).group(1)
        self.assertEqual(name, telemetry.PIN_INTERRUPTION_CAPABILITY)


if __name__ == '__main__':
    unittest.main()
