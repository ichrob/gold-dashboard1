import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import sqlite3

import history_turso_index as index


class HistoryIndexTests(unittest.TestCase):
    def test_retries_and_changed_original(self):
        with sqlite3.connect(':memory:') as db, patch.object(index,'execute',db.execute):
            db.execute(index.DDL)
            when=datetime(2026,11,30,tzinfo=timezone.utc)
            rows=[('a',when,'same'),('b',when,'same')]
            index.write(rows,'first',0,'2026-11-30')
            index.write(rows,'next',1,'2026-12-01')
            index.write([('a',when,'changed')],'next',1,'2026-12-01')
            index.write(rows,'first',0,'2026-11-30')
            actual=db.execute(f'SELECT event_id,archive_hash FROM {index.TABLE} ORDER BY event_id').fetchall()
            self.assertEqual(actual,[('a','next'),('b','first')])
