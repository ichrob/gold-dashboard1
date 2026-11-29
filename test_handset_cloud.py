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
