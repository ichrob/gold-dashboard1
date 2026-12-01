import sqlite3
from contextlib import closing, contextmanager
import tempfile
import unittest
from pathlib import Path

from twelve_research_erasure import erase_local_research


@contextmanager
def managed_db(path):
    # sqlite3.Connection.__exit__ commits/rolls back but does NOT close.
    # Explicit closing avoids Python 3.14 ResourceWarnings and stale locks.
    with closing(sqlite3.connect(path)) as db:
        with db:
            yield db


class ResearchErasureTests(unittest.TestCase):
    def test_explicit_erasure_only_and_other_tables_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            dbfile = root / "research.sqlite"
            with managed_db(dbfile) as db:
                db.execute("CREATE TABLE td_research_bars (x TEXT)")
                db.execute("INSERT INTO td_research_bars VALUES ('synthetic')")
                db.execute("CREATE TABLE td_research_depth (x TEXT)")
                db.execute("INSERT INTO td_research_depth VALUES ('synthetic')")
                db.execute("CREATE TABLE td_credit_ledger (x INTEGER)")
                db.execute("INSERT INTO td_credit_ledger VALUES (1)")
            dbfile.chmod(0o600)
            self.assertEqual(erase_local_research(str(dbfile))["code"], "ERASURE_NOT_AUTHORIZED")
            with managed_db(dbfile) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM td_research_bars").fetchone()[0], 1)
            result = erase_local_research(str(dbfile), confirmed=True)
            self.assertEqual(result["code"], "LOCAL_RESEARCH_ERASED")
            self.assertFalse(result["remoteCopiesErased"])
            with managed_db(dbfile) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM td_research_bars").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM td_research_depth").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM td_credit_ledger").fetchone()[0], 1)

    def test_basic_originals_block_erasure_of_shared_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            dbfile = Path(folder) / "research.sqlite"
            with managed_db(dbfile) as db:
                db.execute("CREATE TABLE td_research_bars (x TEXT)")
                db.execute("INSERT INTO td_research_bars VALUES ('synthetic')")
                db.execute("CREATE TABLE twelve_research_originals (x TEXT)")
                db.execute("INSERT INTO twelve_research_originals VALUES ('synthetic')")
            dbfile.chmod(0o600)
            self.assertEqual(erase_local_research(str(dbfile), confirmed=True)["code"],
                             "BASIC_ORIGINALS_REQUIRE_RETENTION_REVIEW")
            with managed_db(dbfile) as db:
                for table in ("td_research_bars", "twelve_research_originals"):
                    self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 1)

    def test_dedicated_basic_erasure_preserves_credit_ledger(self):
        with tempfile.TemporaryDirectory() as folder:
            # private_database intentionally rejects ephemeral production paths;
            # build its exact synthetic schema here without using a real archive.
            from twelve_data_basic_manual_research import SCHEMA
            dbfile = Path(folder) / "research.sqlite"
            with managed_db(dbfile) as db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO twelve_research_originals VALUES (?,?,?,?,?,?,?,?,?,?)",
                           ("synthetic-digest", 123, "bars", "XAU/USD", "1h",
                            "start", "end", "synthetic payload", "synthetic", 1))
                db.execute("INSERT INTO twelve_requests VALUES (123,2,'bars')")
            dbfile.chmod(0o600)
            self.assertEqual(erase_local_research(str(dbfile), basic_only=True)["code"],
                             "ERASURE_NOT_AUTHORIZED")
            self.assertEqual(erase_local_research(str(dbfile), confirmed=True)["code"],
                             "RESEARCH_ARCHIVE_NOT_IDENTIFIED")
            result = erase_local_research(str(dbfile), confirmed=True, basic_only=True)
            self.assertEqual(result["code"], "LOCAL_RESEARCH_ERASED")
            self.assertFalse(result["remoteCopiesErased"])
            self.assertFalse(result["backupCopiesErased"])
            with managed_db(dbfile) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM twelve_research_originals").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM twelve_requests").fetchone()[0], 1)

    def test_basic_erasure_rejects_mixed_or_unrecognized_archive(self):
        from twelve_data_basic_manual_research import SCHEMA
        with tempfile.TemporaryDirectory() as folder:
            dbfile = Path(folder) / "research.sqlite"
            with managed_db(dbfile) as db:
                db.executescript(SCHEMA)
                db.execute("INSERT INTO twelve_research_originals VALUES (?,?,?,?,?,?,?,?,?,?)",
                           ("synthetic-digest", 123, "bars", "XAU/USD", "1h",
                            "start", "end", "synthetic payload", "synthetic", 1))
                db.execute("CREATE TABLE unrelated (x TEXT)")
                db.execute("INSERT INTO unrelated VALUES ('preserve')")
            dbfile.chmod(0o600)
            result = erase_local_research(str(dbfile), confirmed=True, basic_only=True)
            self.assertEqual(result["code"], "BASIC_ARCHIVE_SCHEMA_REVIEW_REQUIRED")
            with managed_db(dbfile) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM twelve_research_originals").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT x FROM unrelated").fetchone()[0], "preserve")

    def test_wal_mode_is_not_mistaken_for_verified_erasure(self):
        # The WAL mode persists even after the last connection closes.
        # A separate checkpoint/retention review must occur before erasure.
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            dbfile = root / "research.sqlite"
            db = sqlite3.connect(dbfile)
            try:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                db.execute("CREATE TABLE td_research_bars (x TEXT)")
                db.execute("INSERT INTO td_research_bars VALUES ('synthetic secret')")
                db.commit()
            finally:
                db.close()
            dbfile.chmod(0o600)
            result = erase_local_research(str(dbfile), confirmed=True)
            self.assertEqual(result["code"], "ERASURE_REQUIRES_OFFLINE_JOURNAL_REVIEW")
            self.assertFalse(result["backupCopiesErased"])
            with managed_db(dbfile) as check:
                self.assertEqual(check.execute(
                    "SELECT COUNT(*) FROM td_research_bars").fetchone()[0], 1)

    def test_sidecars_block_erasure_without_unlinking_or_data_loss(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            dbfile = root / "research.sqlite"
            with managed_db(dbfile) as db:
                db.execute("CREATE TABLE td_research_bars (x TEXT)")
                db.execute("INSERT INTO td_research_bars VALUES ('synthetic')")
            dbfile.chmod(0o600)
            sidecar = Path(str(dbfile) + "-journal")
            sidecar.write_bytes(b"synthetic sidecar - not a valid SQLite journal")
            result = erase_local_research(str(dbfile), confirmed=True)
            self.assertEqual(result["code"], "ERASURE_REQUIRES_OFFLINE_JOURNAL_REVIEW")
            self.assertTrue(sidecar.exists())  # the routine never blindly unlinks
            with managed_db(dbfile) as check:
                self.assertEqual(check.execute(
                    "SELECT COUNT(*) FROM td_research_bars").fetchone()[0], 1)

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            root.chmod(0o700)
            target = root / "target.sqlite"
            sqlite3.connect(target).close()
            target.chmod(0o600)
            link = root / "link.sqlite"
            link.symlink_to(target)
            self.assertEqual(erase_local_research(str(link), confirmed=True)["code"],
                             "INVALID_PRIVATE_ARCHIVE")


if __name__ == "__main__":
    unittest.main()
