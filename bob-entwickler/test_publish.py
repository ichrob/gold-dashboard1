import base64
import hashlib
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
import publish

class PublishTests(unittest.TestCase):
    def setUp(self):
        self.raw=b"Old\n"
        self.d={"id":"a"*32,"path":"docs/example.md","archived":0,
                "proposal":{"replacement":"New\n","base_sha256":hashlib.sha256(self.raw).hexdigest()}}
        self.branch="bob-entwickler/draft-"+self.d["id"]

    def test_scope(self):
        for path in ("README.md","docs/a.md","bob-entwickler/README.md"):
            self.assertTrue(publish.eligible(path))
        for path in ("app.py","docs/../README.md","docs//a.md","docs/token.md",".github/a.md","docs/x.sh"):
            self.assertFalse(publish.eligible(path))

    def test_unapproved_archived_or_code_never_writes(self):
        for changes,ack in (({},False),({"archived":1},True),({"path":"auth.py"},True)):
            git=Mock()
            with self.assertRaises(ValueError):
                publish.publish({**self.d,**changes},ack,git)
            git.assert_not_called()

    def test_existing_pr_no_duplicate(self):
        git=Mock(return_value=[{"number":10,"html_url":"url","state":"open"}])
        self.assertEqual(publish.publish(self.d,True,git)["status"],"existing_pr")
        self.assertEqual(git.call_count,1)

    def test_changed_source_rejected_before_writes(self):
        git=Mock(side_effect=[[],{"object":{"sha":"base"}},{"type":"file","encoding":"base64","content":base64.b64encode(b"Changed").decode()}])
        with self.assertRaisesRegex(ValueError,"Ausgangsversion verändert"):
            publish.publish(self.d,True,git)
        self.assertTrue(all(len(c.args)==1 for c in git.call_args_list))

    def test_create_only_branch_and_draft_pr(self):
        git=Mock(side_effect=[[],{"object":{"sha":"base"}},{"type":"file","encoding":"base64","content":base64.b64encode(self.raw).decode()},HTTPError("url",404,"missing",None,None),
                              {"tree":{"sha":"base-tree"}},{"sha":"blob"},{"sha":"tree"},{"sha":"commit"},{},{"number":42,"html_url":"url","state":"open"}])
        result=publish.publish(self.d,True,git)
        self.assertEqual(result["number"],42)
        self.assertEqual(git.call_args_list[-2].args,("/git/refs",{"ref":"refs/heads/"+self.branch,"sha":"commit"}))
        pr=git.call_args.args[1]
        self.assertEqual(pr["base"],"main")
        self.assertTrue(pr["draft"])
        self.assertEqual(pr["head"],self.branch)
        self.assertFalse(any("merge" in c.args[0] for c in git.call_args_list))

    def test_conflicting_branch_never_overwritten(self):
        git=Mock(side_effect=[[],{"object":{"sha":"base"}},{"type":"file","encoding":"base64","content":base64.b64encode(self.raw).decode()},{"object":{"sha":"other"}},
                              {"parents":[{"sha":"wrong"}]},{"files":[{"filename":"docs/example.md"}]},{"content":base64.b64encode(b"New\n").decode()}])
        with self.assertRaisesRegex(ValueError,"Entwicklungszweig"):
            publish.publish(self.d,True,git)
        self.assertTrue(all(len(c.args)==1 for c in git.call_args_list))

if __name__=="__main__":
    unittest.main()
