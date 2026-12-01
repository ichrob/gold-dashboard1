import unittest
from unittest.mock import MagicMock, patch

import archive_legacy_prepare_cli as cli


class LegacyPrepareCliTests(unittest.TestCase):
    def setUp(self):
        self.old = dict(stamp="20261031T185402Z", archiveId="archive-old-001",
                        receiptId="receipt-old-001", sha256="a"*64)
        self.base = dict(stamp="20261031T190512Z", archiveId="archive-base-001",
                         receiptId="receipt-base-001", sha256="b"*64)
        self.db = MagicMock()
        self.connection = self.db.return_value.__enter__.return_value
        self.drive = MagicMock()
        self.factory = MagicMock(return_value=self.drive)

    def test_busy_lock_never_opens_drive(self):
        self.connection.execute.return_value.fetchone.return_value = (False,)
        with patch.object(cli.legacy, "prepare") as prepare:
            result = cli.execute(self.db, self.factory, self.old, self.base, ".")
        self.assertEqual(result["status"], "busy")
        self.assertFalse(result["deletionPermitted"])
        self.factory.assert_not_called()
        prepare.assert_not_called()

    def test_reservation_and_final_status_use_same_locked_connection(self):
        result = dict(status="legacy-replacement-prepared-originals-retained",
                      recipeDriveFileId="reserved-recipe-001", original=self.old,
                      protectedBase=self.base, deletionPermitted=False,
                      evidenceDeleted=False, physicalBytesFreed=0)
        self.connection.execute.return_value.fetchone.side_effect = [(True,), None]
        self.connection.execute.return_value.rowcount = 1
        self.drive.api.files.return_value.generateIds.return_value.execute.return_value = {
            "ids": [result["recipeDriveFileId"]]}

        def prepare(drive, old, base, reserve, *, work_directory):
            self.assertEqual(reserve(old, base), result["recipeDriveFileId"])
            return result

        with patch.object(cli.legacy, "prepare", side_effect=prepare):
            self.assertEqual(cli.execute(self.db, self.factory, self.old, self.base, "."), result)
        self.db.assert_called_once_with()
        self.factory.assert_called_once_with(self.connection)
        sql = [call.args[0] for call in self.connection.execute.call_args_list]
        self.assertTrue(any("pg_try_advisory_lock" in line for line in sql))
        self.assertTrue(any("INSERT INTO bob_archive_attempts" in line for line in sql))
        self.assertTrue(any("legacy-replacement-prepared" in line for line in sql))
        self.assertFalse(any("DELETE" in line.upper() for line in sql))
        self.drive.api.files.return_value.delete.assert_not_called()
