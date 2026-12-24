"""Offline release scope tests. No deployment calls."""
import unittest
from unittest.mock import patch
import handy_display_v2_release as release

class DisplayScope(unittest.TestCase):
    def test_release(self):
        check = release.check
        pins = check.RENDER_MARKED_PINNED_BLOBS
        old, new = '1'*40, '2'*40
        files = [dict(filename=k, sha=v, status='modified') for k,v in release.PINS.items()]
        files.append(dict(filename='android_companion/app/src/main/java/ch/bob/degirocompanion/MainActivity.kt',status='modified'))
        data = dict(status='ahead', ahead_by=1, base_commit=dict(sha=old),
                    merge_base_commit=dict(sha=old), files=files,
                    commits=[dict(sha=new, commit=dict(message='Bob Handy [skip render]'))])
        def exercise(github_actions):
            def probe(**changes):
                with patch.object(check, 'github_json', return_value={**data, **changes}):
                    return check.render_neutral_evidence(new,dict(build=old,status='ok'),dict(build=old,ok=True))
            self.assertTrue(github_actions)
            self.assertTrue(probe())
            self.assertFalse(probe(commits=[dict(sha=new,commit=dict(message='regular'))]))
            self.assertFalse(probe(files=files+[dict(filename='server.py',status='modified')]))
            for i in range(len(release.PINS)):
                for change in [dict(sha='0'*40),dict(status='removed'),dict(status='renamed',previous_filename='server.py')]:
                    self.assertFalse(probe(files=files[:i]+[{**files[i],**change}]+files[i+1:]))
            return 0
        with patch.object(check, 'run', side_effect=exercise):
            self.assertEqual(release.run(True),0)
        self.assertIs(check.RENDER_MARKED_PINNED_BLOBS,pins)

if __name__ == '__main__':
    unittest.main()
