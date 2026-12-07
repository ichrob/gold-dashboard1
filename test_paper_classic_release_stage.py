import fcntl
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import paper_classic_release_stage as stage


class LocalStageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / 'registered'
        self.root.mkdir()
        (self.root / 'releases').mkdir()
        for name in ('session.lock', 'writer.lock'):
            (self.root / name).touch()
        for name, content in [('owner','synthetic-owner'), ('start-classic','unchanged-launcher'),
                              ('policy.json','unchanged-policy'), ('products.json','unchanged-list')]:
            (self.root / name).write_text(content)
        with closing(sqlite3.connect(self.root / 'ledger.sqlite3')) as db:
            with db:
                db.execute('CREATE TABLE writer_identity(cohort,owner)')
                db.execute('INSERT INTO writer_identity VALUES(?,?)', (stage.COHORT,'synthetic-owner'))
        self.original = {p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        self.source = base / 'source'
        self.source.mkdir()
        for name in stage.REQUIRED:
            (self.source / name).write_text('# synthetic source\n')
        (self.source / 'nested').mkdir()
        (self.source / 'nested' / 'ü.txt').write_text('original\n')
        self.tree = stage.tree_hash(self.source)[0]
        self.target = self.root / 'releases' / stage.COMMIT

    def assert_original(self):
        self.assertEqual({p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()}, self.original)

    def test_git_tree_reference(self):
        # Git is an independent local reference, not a network or device call.
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d)
            subprocess.run(['git','init','-q',str(repo)],check=True)
            for p in self.source.rglob('*'):
                rel = p.relative_to(self.source); target = repo / rel
                if p.is_dir(): target.mkdir(exist_ok=True)
                else: target.write_bytes(p.read_bytes())
            subprocess.run(['git','-C',str(repo),'add','.'],check=True)
            expected=subprocess.check_output(['git','-C',str(repo),'write-tree'],text=True).strip()
            self.assertEqual(self.tree,expected)

    def test_stage_and_idempotent_repeat_preserve_all_live_files(self):
        with patch.object(stage,'TREE',self.tree):
            self.assertEqual(stage.stage(self.source,self.root)['status'],'staged-not-activated')
            self.assertEqual(stage.tree_hash(self.target)[0],self.tree)
            self.assertEqual(stage.stage(self.source,self.root)['status'],'already-staged-not-activated')
        self.assert_original()

    def test_mismatch_rolls_back_stage(self):
        with patch.object(stage,'TREE','0'*40), self.assertRaises(ValueError):
            stage.stage(self.source,self.root)
        self.assertEqual(list((self.root/'releases').iterdir()),[])
        self.assert_original()

    def test_busy_session_refuses_without_changes(self):
        with (self.root/'session.lock').open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(stage,'TREE',self.tree), self.assertRaises(BlockingIOError):
                stage.stage(self.source,self.root)
        self.assertFalse(self.target.exists())
        self.assert_original()

    def test_busy_writer_refuses_without_changes(self):
        with (self.root/'writer.lock').open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(stage,'TREE',self.tree), self.assertRaises(BlockingIOError):
                stage.stage(self.source,self.root)
        self.assertFalse(self.target.exists())
        self.assert_original()

    def test_wrong_owner_refused(self):
        (self.root/'owner').write_text('other-owner')
        with patch.object(stage,'TREE',self.tree), self.assertRaises(ValueError):
            stage.stage(self.source,self.root)
        self.assertFalse(self.target.exists())

    def test_symlink_source_rejected(self):
        (self.source/'unexpected').symlink_to(self.root/'ledger.sqlite3')
        with patch.object(stage,'TREE',self.tree), self.assertRaises(ValueError):
            stage.stage(self.source,self.root)
        self.assertFalse(self.target.exists())
        self.assert_original()

    def test_existing_candidate_cannot_be_overwritten(self):
        self.target.mkdir()
        (self.target/'different').write_text('preserve')
        with patch.object(stage,'TREE',self.tree), self.assertRaises(ValueError):
            stage.stage(self.source,self.root)
        self.assertEqual((self.target/'different').read_text(),'preserve')
        self.assert_original()


if __name__ == '__main__': unittest.main()
