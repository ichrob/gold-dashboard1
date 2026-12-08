import hashlib
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import paper_classic_accounts as accounts
import paper_classic_session as session
import paper_classic_writer as writer


class EightProfileTest(unittest.TestCase):
    def handoff(self, root, created='2026-12-06T00:26:05Z'):
        path=Path(root)/('handoff-'+hashlib.sha256(created.encode()).hexdigest()[:8]+'.zip'); entries=[]
        with zipfile.ZipFile(path,'w') as archive:
            index=0
            for profile in accounts.CONTINUATION_PROFILES:
                policy=writer.profiles.POLICIES[profile]
                control=dict(version='paper-four-v1',portfolio=profile,startAt=1,enabled=True,status='running',
                    initialCapital=1000.,cash=1001.,equity=1001.,currency='EUR',dayOpeningEquity=1000.,
                    dayProfit=1.,totalProfit=1.,realizedProfit=1.,endAt=policy['campaign_end'],campaign=policy['campaign_id'])
                case=dict(id=profile+'-closed',profile=profile,status='closed')
                values=[
                    (writer.profiles.names(profile)['bob_paper_control'],[['id','integer'],['payload','jsonb']],
                     ('1\t'+json.dumps(control,separators=(',',':'))+'\n').encode()),
                    (writer.profiles.names(profile)['bob_paper_cases'],[['id','text'],['day','text'],['started_at','timestamptz'],['closed_at','timestamptz'],['payload','jsonb']],
                     (case['id']+'\t2026-12-01\t2026-12-01T09:00:00+00:00\t2026-12-01T10:00:00+00:00\t'+json.dumps(case,separators=(',',':'))+'\n').encode()),
                    (writer.profiles.names(profile)['bob_paper_days'],[['day','text'],['payload','jsonb']],b'2026-12-01\t{}\n')]
                for table,columns,raw in values:
                    name=f'{index}.copy'; archive.writestr(name,raw)
                    entries.append(dict(name=table,segment=0,columns=columns,file=name,rows=1,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
                    index+=1
            manifest=dict(version='bob-paper-handoff-v1',sourceSha256=accounts.SOURCE_SHA256,
                          sourceCreatedAt=created,profiles=sorted(accounts.ACTIVE_PROFILES),tables=entries)
            archive.writestr('manifest.json',json.dumps(manifest,sort_keys=True))
        return path

    def test_exact_eight_and_policy_routes(self):
        self.assertEqual(writer.ACTIVE_PROFILES,accounts.REPEAT_PROFILES+accounts.CONTINUATION_PROFILES)
        base={'dataAt':123,'paperNoEmaEntry':{'plan':'wrong'}}
        self.assertIs(writer.account_market('trend1000dec',base,456),base)
        self.assertIs(writer.account_market('normal1000dec',base,456),base)
        with patch.object(writer.profiles,'warning_paper_market',return_value={'route':'warning'}) as warning:
            self.assertEqual(writer.account_market('early1000dec',base,456),{'route':'warning'})
            warning.assert_called_once_with(base,456)
        with patch.object(writer.profiles,'two_candle_paper_market',return_value={'route':'two'}) as two:
            self.assertEqual(writer.account_market('early5m1000nov',base,456),{'route':'two'})
            two.assert_called_once_with(base,456)

    def test_private_import_is_atomic_identity_bound_and_idempotent(self):
        with tempfile.TemporaryDirectory() as folder, sqlite3.connect(':memory:') as db:
            writer.initialize(db); first=self.handoff(folder)
            with patch.object(accounts,'SOURCE_SHA256',hashlib.sha256(first.read_bytes()).hexdigest()):
                self.assertEqual(accounts.import_handoff(db,first),accounts.CONTINUATION_PROFILES)
                accounts.assert_ready(db)
                before=db.total_changes
                self.assertEqual(accounts.import_handoff(db,first),accounts.CONTINUATION_PROFILES)
                self.assertEqual(db.total_changes,before)
            for profile in accounts.CONTINUATION_PROFILES:
                names=writer.profiles.names(profile)
                control=json.loads(db.execute(f"SELECT payload FROM {names['bob_paper_control']}").fetchone()[0])
                self.assertEqual((control['portfolio'],control['cash'],control['status']),(profile,1001.,'running'))
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {names['bob_paper_cases']}").fetchone()[0],1)
            conflict=self.handoff(folder,'2026-12-06T00:27:05Z')
            with patch.object(accounts,'SOURCE_SHA256',hashlib.sha256(first.read_bytes()).hexdigest()), self.assertRaisesRegex(ValueError,'wrong verified handoff'):
                accounts.import_handoff(db,conflict)

    def test_health_is_small_redacted_and_backoff_bounded(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(writer,'ROOT',Path(folder)):
            session.write_health('data-block','source-timeout',1000,31000)
            value=json.loads((Path(folder)/'health.json').read_text())
            self.assertEqual(value,dict(version='classic-local-health-v1',state='data-block',code='source-timeout',updatedAt=1000,nextAt=31000))
            self.assertLess((Path(folder)/'health.json').stat().st_size,512)
        self.assertEqual(session.health_state('outside-session'),'market-pause')
        self.assertEqual(session.health_state('candle-unavailable'),'data-block')
        self.assertEqual(session.health_state('unexpected-error'),'process-failure')
        self.assertEqual([session.retry_seconds('unexpected-error',x) for x in range(1,8)],[30,60,120,240,300,300,300])


if __name__=='__main__': unittest.main()
