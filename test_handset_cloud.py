import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

import android_observations
import handset_cloud as cloud


class HandsetArchive(unittest.TestCase):
    def test_batch_read_preserves_legacy_order_and_checks_each_pointer(self):
        objects = {}
        def exchange(op, **args):
            if op == 'run-put':
                objects[args['digest']] = args['payload']
                return True
            return {k:objects[k] for k in args['keys']}
        sample = {'transferHash':'abc','results':['original'],'receivedAt':'original time'}
        with patch.object(cloud,'enabled',return_value=True), patch.object(cloud,'exchange',exchange):
            pointer = cloud.store_run(sample)
            old = {'results':[]}
            self.assertEqual(cloud.resolve([(old,),(pointer,),(pointer,)]),[(old,),(sample,),(sample,)])
            objects[pointer['d1Digest']] = json.dumps(old)
            with self.assertRaises(OSError):
                cloud.resolve([(pointer,)])
        with patch.object(cloud,'exchange',side_effect=TimeoutError), patch.object(cloud,'enabled',return_value=True):
            with self.assertRaises(TimeoutError):
                cloud.store_run(sample)

    def test_android_event_codes_match_importer(self):
        kt = next(Path('android_companion').rglob('DetailRunPreflight.kt')).read_text()
        self.assertEqual(set(re.search('eventCodes = """(.*?)"""',kt,re.S)[1].split()),android_observations.CODES)


class PostgresOffload(unittest.TestCase):
    def test_private_snapshot_and_run_archive_with_real_postgres_receipts(self):
        import os
        import uuid
        import android_telemetry as telemetry
        from test_android_observations import run
        from test_android_telemetry import report

        url = os.environ.get('BOB_TEST_DATABASE_URL')
        if not url:
            self.skipTest('CI PostgreSQL not configured')
        import psycopg
        objects = {}
        snapshots = {}
        def exchange(op, **args):
            if op == 'snapshot':
                snapshots[args['scope']] = {'received':json.loads(args['payload'])['observedAt'],
                                            'payload':args['payload']}
                return True
            if op == 'status':
                return {'snapshot':snapshots.get(args['scope']), 'workflows':[]}
            if op == 'run-put':
                objects[args['digest']] = args['payload']
                return True
            if op == 'run-get':
                return {key:objects[key] for key in args['keys']}
            raise AssertionError(op)

        with psycopg.connect(url) as conn, patch.object(cloud,'enabled',return_value=True), patch.object(cloud,'exchange',exchange):
            try:
                schema = 'handset_offload_' + uuid.uuid4().hex
                conn.execute('CREATE SCHEMA ' + schema)
                conn.execute('SET LOCAL search_path TO ' + schema)
                telemetry.init(conn)
                android_observations.init(conn)
                conn.execute('CREATE TABLE bob_paper_products(id integer PRIMARY KEY,payload jsonb)')
                token = 'b'*64
                telemetry.handle(conn,{'action':'register','tokenHash':telemetry.token_hash(token)})
                observation = report()
                device_request = {'action':'report','token':token,'report':observation}
                telemetry.handle(conn,device_request)
                self.assertIsNone(conn.execute('SELECT payload FROM bob_android_diagnostic_devices').fetchone()[0])
                self.assertEqual(telemetry.status(conn)['devices'][0]['report']['reportId'],observation['reportId'])
                telemetry.handle(conn,{'action':'revokeAll'})
                with self.assertRaises(PermissionError):
                    telemetry.handle(conn,device_request)
                self.assertIsNone(telemetry.status(conn)['devices'][0]['report'])
                self.assertEqual(conn.execute('SELECT scope FROM bob_handset_cleanup').fetchone()[0],next(iter(snapshots)))
                request = {'action':'save','run':run()}
                android_observations.handle(conn,request)
                self.assertTrue(android_observations.handle(conn,request)['duplicate'])
                pointer = conn.execute('SELECT payload FROM bob_android_read_runs').fetchone()[0]
                self.assertEqual(set(pointer),{'transferHash','d1Digest'})
                restored = android_observations.handle(conn,{'action':'read'})['runs'][0]
                self.assertEqual(restored['batchId'], request['run']['batchId'])
                self.assertEqual(restored['results'][0]['observation']['raw'],request['run']['results'][0]['draft'])
            finally:
                conn.rollback()
