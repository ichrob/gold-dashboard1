import os
import unittest
import uuid

import android_telemetry


@unittest.skipUnless(os.environ.get("BOB_TEST_DATABASE_URL"), "requires CI PostgreSQL")
class AndroidStartupLockTests(unittest.TestCase):
    def test_migrates_legacy_then_starts_while_device_table_is_read(self):
        import psycopg
        from psycopg import sql
        dsn = os.environ["BOB_TEST_DATABASE_URL"]
        schema = sql.Identifier("android_start_ci_" + uuid.uuid4().hex)
        use = sql.SQL("SET search_path TO {}").format(schema)
        with psycopg.connect(dsn, autocommit=True) as setup:
            setup.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            try:
                setup.execute(use)
                setup.execute("CREATE TABLE bob_android_diagnostic_devices(token_hash text primary key)")
                setup.execute("INSERT INTO bob_android_diagnostic_devices VALUES ('ci')")
                android_telemetry.init(setup)
                self.assertEqual(setup.execute("SELECT workflow_reports FROM bob_android_diagnostic_devices").fetchone(), ([],))
                with psycopg.connect(dsn) as active_reader:
                    active_reader.execute(use)
                    active_reader.execute("SELECT token_hash FROM bob_android_diagnostic_devices")
                    setup.execute("SET lock_timeout = '500ms'")
                    android_telemetry.init(setup)
            finally:
                setup.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
