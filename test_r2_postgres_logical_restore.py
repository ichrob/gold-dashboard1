"""Real isolated PostgreSQL logical recovery with simulated archive transport.

Runs only against the exact disposable localhost PostgreSQL service in Bob CI.
No Render access, no Cloudflare credentials/network, no production tables.
Not a full pg_dump/pg_restore or proof of live R2-to-PostgreSQL recovery.
"""
import hashlib
import os
import secrets
import shutil
import tempfile
import unittest
from datetime import timezone
from pathlib import Path

from r2_archive_admission import R2Budget
from r2_budget_ledger import _calendar_period,init_ledger,reserve
from r2_archive_keyring import key_id
from r2_versioned_archive import upload,recover

CI_DSN="postgresql://postgres:ci-test-only@localhost:5432/bob_auth_test"


@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS")=="true" and
                     os.environ.get("BOB_TEST_DATABASE_URL")==CI_DSN,
                     "requires disposable Bob CI PostgreSQL service")
class PostgreSQLArchiveRecovery(unittest.TestCase):
    def test_encrypted_logical_restore_and_durable_budget(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        source="bob_r2_src_"+secrets.token_hex(8)
        target="bob_r2_dst_"+secrets.token_hex(8)
        admin=psycopg.connect(CI_DSN,autocommit=True)
        self.addCleanup(admin.close)
        for db in (source,target):
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db)))
            self.addCleanup(lambda n=db:admin.execute(
                sql.SQL("DROP DATABASE {}").format(sql.Identifier(n))))
        src=psycopg.connect(make_conninfo(CI_DSN,dbname=source),autocommit=True)
        dst=psycopg.connect(make_conninfo(CI_DSN,dbname=target),autocommit=True)
        self.addCleanup(src.close)
        self.addCleanup(dst.close)
        fixture=[(1,"synthetic-candle",100),(2,"synthetic-study",200),(3,"synthetic-result",300)]
        schema="CREATE TABLE evidence (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, value INTEGER NOT NULL CHECK(value>=0))"
        src.execute(schema)
        with src.cursor() as cur:
            cur.executemany("INSERT INTO evidence VALUES (%s,%s,%s)",fixture)
        init_ledger(src)
        now=src.execute("SELECT clock_timestamp()").fetchone()[0].astimezone(timezone.utc)
        start,end=_calendar_period(now)
        if (end-now).total_seconds()<120:
            self.skipTest("billing-period rollover guard")
        snapshot=R2Budget(now,start,end,0,0,0,True,True)
        def reserve_once(identifier,**cost):
            return reserve(src,snapshot,identifier,**cost)
        with tempfile.TemporaryDirectory(prefix="bob-r2-pg-test-") as tmp:
            root=Path(tmp)
            dump=root/"evidence.copy"
            with dump.open("wb") as out, src.cursor() as cur:
                with cur.copy("COPY (SELECT id,kind,value FROM evidence ORDER BY id) TO STDOUT WITH (FORMAT binary)") as copy:
                    for chunk in copy:
                        out.write(chunk)
            original_sha=hashlib.sha256(dump.read_bytes()).hexdigest()
            remote=root/"simulated-object-store"
            remote.mkdir()
            class Writer:
                def put_once(self,key,source,size,checksum):
                    path=remote/key.rsplit("/",1)[-1]
                    with path.open("xb") as out,Path(source).open("rb") as inp:
                        shutil.copyfileobj(inp,out)
                def get_once(self,key,destination,size):
                    shutil.copyfile(remote/key.rsplit("/",1)[-1],destination)
            class Reader:
                def get_once(self,key,destination,size):
                    shutil.copyfile(remote/key.rsplit("/",1)[-1],destination)
            archive_key=secrets.token_bytes(32)
            keyring={key_id(archive_key):archive_key}
            proof=upload(dump,original_sha,"fixture-upload",transport=Writer(),
                         reserve=reserve_once,archive_key=archive_key,
                         private_standard_verified=True,independent_key_backup_verified=True)
            self.assertFalse(proof["deletionPermitted"])
            restored=root/"restored.copy"
            receipt=recover(proof,restored,"fixture-recover",read_transport=Reader(),
                            reserve=reserve_once,recovery_key_lookup=keyring.__getitem__,
                            private_standard_verified=True)
            self.assertTrue(receipt["byteRecoveryVerified"])
            self.assertFalse(receipt["databaseRestoreVerified"])
            self.assertFalse(receipt["deletionPermitted"])
            dst.execute(schema)
            with restored.open("rb") as inp,dst.cursor() as cur:
                with cur.copy("COPY evidence(id,kind,value) FROM STDIN WITH (FORMAT binary)") as copy:
                    while chunk:=inp.read(1024*1024):
                        copy.write(chunk)
            self.assertEqual(dst.execute("SELECT id,kind,value FROM evidence ORDER BY id").fetchall(),fixture)
            self.assertEqual(src.execute("SELECT id,kind,value FROM evidence ORDER BY id").fetchall(),fixture)
            self.assertEqual(src.execute("SELECT count(*),sum(bytes),sum(class_a),sum(class_b) FROM bob_r2_budget_reservations").fetchone(),
                             (2,proof["ciphertextBytes"],1,2))
            self.assertEqual(reserve_once("fixture-recover",class_b=1),"reservation-already-consumed")
            with self.assertRaises(psycopg.errors.CheckViolation):
                dst.execute("INSERT INTO evidence VALUES (4,'invalid',-1)")


if __name__=="__main__":
    unittest.main()
