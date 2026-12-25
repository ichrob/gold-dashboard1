import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import drafts
import app

class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patcher=patch.object(drafts,"DB_PATH",Path(self.tmp.name)/"private"/"state.sqlite3")
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.original="x = 1\n"
        self.proposal={"path":"example.py","base_sha256":hashlib.sha256(self.original.encode()).hexdigest(),"replacement":"x = 2\n","diff":"-x = 1\n+x = 2\n"}

    def test_save_and_reopen(self):
        ident=drafts.save("Beispiel verbessern",self.proposal,self.original)
        self.assertEqual(drafts.listing()[0]["id"],ident)
        record=drafts.get(ident)
        self.assertEqual(record["proposal"]["original"],self.original)
        self.assertEqual(record["events"][0]["action"],"created")

    def test_archive_restore_audit(self):
        ident=drafts.save("Beispiel",self.proposal,self.original)
        drafts.archive(ident,True)
        drafts.archive(ident,True)
        record=drafts.archive(ident,False)
        self.assertEqual(record["archived"],0)
        self.assertEqual([x["action"] for x in record["events"]],["created","archived","restored"])
        self.assertEqual(record["proposal"]["original"],self.original)

    def test_detect_changed_source(self):
        ident=drafts.save("Beispiel",self.proposal,self.original)
        self.assertTrue(drafts.check_base(ident,lambda p:self.original)["matches"])
        self.assertFalse(drafts.check_base(ident,lambda p:"x = 3\n")["matches"])

    def test_mismatched_backup(self):
        with self.assertRaises(ValueError):
            drafts.save("Beispiel",self.proposal,"wrong")
        self.assertEqual(drafts.listing(),[])

    def test_capacity_keeps_old_records(self):
        ident=drafts.save("Beispiel",self.proposal,self.original)
        with patch.object(drafts,"MAX_DRAFTS",1):
            with self.assertRaises(ValueError):
                drafts.save("Neu",self.proposal,self.original)
        self.assertEqual(drafts.listing()[0]["id"],ident)

    def test_reject_missing_and_invalid_archive(self):
        with self.assertRaises(ValueError):
            drafts.get("0"*32)
        ident=drafts.save("Beispiel",self.proposal,self.original)
        with self.assertRaises(ValueError):
            drafts.archive(ident,"false")
        self.assertEqual(drafts.get(ident)["archived"],0)

    def test_get_rejects_invalid_id_before_opening_database(self):
        invalid = (None, 123, b"a"*32, "", "a"*31, "a"*33,
                   "g"*32, "A"*32, "a"*31+"\n", "a"*31+" ", "０"*32)
        with patch.object(drafts,"connection") as connect:
            for ident in invalid:
                with self.subTest(ident=ident):
                    with self.assertRaisesRegex(ValueError,"^Ungültige Entwurfs-ID\\.$"):
                        drafts.get(ident)
            connect.assert_not_called()

    def test_get_accepts_exact_lowercase_hex_id(self):
        ident="0123456789abcdef"*2
        drafts.save("Beispiel",self.proposal,self.original,ident=ident)
        self.assertEqual(drafts.get(ident)["id"],ident)

    def test_auto_save_in_proposal_flow(self):
        response={"message":{"content":json.dumps({"replacement":"x = 2\n","summary":"Test"})}}
        with patch.object(app,"MODEL","test"),patch.object(app,"read_source",return_value=self.original),patch.object(app,"request_json",return_value=response),patch.object(app,"github") as git:
            result=app.propose_change("Beispiel","example.py",save_draft=True)
            self.assertEqual(drafts.get(result["draft_id"])["proposal"]["original"],self.original)
            git.assert_not_called()

if __name__=="__main__":
    unittest.main()

