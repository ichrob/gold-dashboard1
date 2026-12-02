import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import termux_maintenance as t
import bob_termux_runner as runner

NOW=10000
SID='b'*32
RID='c'*32

def state():
    return t.exchange({},dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=None),NOW)[0]

def job(script='printf ok'):
    return dict(deviceId='a'*12,sessionId=SID,requestId=RID,script=script)

class Policy(unittest.TestCase):
    def test_duplicate_cannot_execute_twice_and_changed_script_rejected(self):
        s=state();t.enqueue(s,job(),NOW)
        s,response=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=None),NOW+1)
        self.assertEqual(response['command']['requestId'],RID)
        self.assertEqual(t.enqueue(s,job(),NOW+2)['status'],'delivered')
        s,response=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=None),NOW+2)
        self.assertIsNone(response['command'])
        with self.assertRaises(ValueError):t.enqueue(s,job('different'),NOW+2)
        self.assertNotIn('script',t.public_job(s['jobs'][0]))
    def test_stopped_expired_wrong_session_and_busy_fail_closed(self):
        s=state();self.assertEqual(t.enqueue(s,{**job(),'sessionId':'d'*32},NOW)['status'],'session-missing')
        self.assertEqual(t.enqueue(s,job(),NOW+31)['status'],'session-offline')
        t.enqueue(s,job(),NOW)
        self.assertEqual(t.enqueue(s,{**job(),'requestId':'d'*32},NOW)['status'],'busy')
        s,reply=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=False,result=None),NOW+1)
        self.assertIsNone(reply['command']);self.assertEqual(s['jobs'][0]['status'],'expired')
        self.assertEqual(t.enqueue(s,{**job(),'requestId':'e'*32},NOW+1)['status'],'session-offline')
    def test_stopped_session_cannot_reopen_from_delayed_heartbeat(self):
        s=state()
        s,_=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=False,result=None),NOW+1)
        s,_=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=None),NOW+2)
        self.assertFalse(s['active'])

    def test_two_hour_handset_window_and_hard_server_cap(self):
        self.assertEqual(t.MAX_SESSION_SECONDS, 7200)
        two_hours=dict(sessionId=SID,expiresAt=NOW+7200,active=True,result=None)
        state2,reply=t.exchange({},two_hours,NOW)
        self.assertEqual(state2['expiresAt'],NOW+7200)
        self.assertEqual(reply['sessionId'],SID)
        state2,_=t.exchange(state2,{**two_hours,'expiresAt':NOW+7300},NOW+100)
        self.assertEqual(state2['expiresAt'],NOW+7200)  # no heartbeat extension
        state2,reply=t.exchange(state2,dict(sessionId=SID,expiresAt=NOW+7200,active=False,result=None),NOW+101)
        self.assertFalse(state2['active'])
        self.assertIsNone(reply['command'])
        state2,_=t.exchange(state2,two_hours,NOW+102)
        self.assertFalse(state2['active'])  # STOP is irreversible
        with self.assertRaises(ValueError):
            t.exchange({},dict(sessionId=SID,expiresAt=NOW+7206,active=True,result=None),NOW)
        # Existing APKs may still send 30-minute sessions while users update.
        self.assertEqual(state()['expiresAt'],NOW+1800)

    def test_android_duration_contract_and_owner_consent_text(self):
        root=Path('android_companion/app/src/main/java/ch/bob/degirocompanion')
        handset=(root/'TermuxMaintenance.kt').read_text()
        ui=(root/'MainActivity.kt').read_text()
        self.assertIn('SESSION_DURATION_MILLIS = 7_200_000L',handset)
        self.assertIn('SESSION_DURATION_SECONDS = 7_200L',handset)
        self.assertIn('SystemClock.elapsedRealtime()+SESSION_DURATION_MILLIS',handset)
        self.assertIn('System.currentTimeMillis()/1000+SESSION_DURATION_SECONDS',handset)
        self.assertIn('handler.postDelayed({if(session==id)stop(c)},SESSION_DURATION_MILLIS)',handset)
        self.assertIn('Termux-Wartung für ChatGPT · 2 Stunden',ui)
        self.assertIn('Während 2 Stunden darf',ui)
        self.assertIn('button("Termux-Wartung stoppen")',ui)

    def test_deadline_cannot_be_extended(self):
        s=state();s,_=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1810,active=True,result=None),NOW+10)
        self.assertEqual(s['expiresAt'],NOW+1800)
    def test_results_need_delivered_job_and_size_bound(self):
        s=state();t.enqueue(s,job(),NOW)
        result=dict(requestId=RID,status='completed',output='ok',exitCode=0)
        s,_=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=result),NOW+1)
        self.assertEqual(s['jobs'][0]['status'],'delivered')
        s,_=t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=result),NOW+2)
        self.assertEqual(s['jobs'][0]['status'],'completed')
        self.assertNotIn('script',s['jobs'][0])
        bad={**result,'output':'x'*8193}
        with self.assertRaises(ValueError):t.exchange(s,dict(sessionId=SID,expiresAt=NOW+1800,active=True,result=bad),NOW+3)
    def test_no_phone_scope_upgrade(self):
        import bob_mcp
        request=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='bob_termux_execute',arguments=job()))
        _,reply=bob_mcp.handle(request,lambda:{},remote_termux=True,remote_phone=True,phone_handler=lambda *_:self.fail('phone scope upgraded'))
        self.assertIn(t.SCOPE,json.dumps(reply))
        calls=[]
        _,reply=bob_mcp.handle(request,lambda:{},remote_termux=True,termux_handler=lambda n,a:calls.append(a) or {'status':'queued'})
        self.assertEqual(calls,[job()])
        self.assertFalse(reply['result']['isError'])
    def test_schema_and_unknown_arguments(self):
        self.assertEqual(t.arguments(t.TOOLS[1],job()),job())
        for extra in ({'password':'x'},{'timeout':999}):
            with self.assertRaises(ValueError):t.arguments(t.TOOLS[1],{**job(),**extra})
        import bob_oauth_store as oauth
        self.assertTrue(oauth.valid_scope(t.SCOPE))
        self.assertNotEqual(oauth.PHONE_SCOPE,t.SCOPE)
        tools=__import__('bob_mcp').tool_definitions(remote_termux=True)
        self.assertEqual(next(x for x in tools if x['name']==t.TOOLS[1])['securitySchemes'][0]['scopes'],[t.SCOPE])
    def test_signed_asset_matches(self):
        self.assertEqual(Path('bob_termux_runner.py').read_bytes(),Path('android_companion/app/src/main/assets/bob_termux_runner.py').read_bytes())

@unittest.skipUnless(os.getenv("BOB_TEST_DATABASE_URL"), "requires isolated PostgreSQL")
class HeartbeatPersistence(unittest.TestCase):
    def test_legacy_state_idle_poll_and_stop(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(os.environ["BOB_TEST_DATABASE_URL"]) as conn:
            import uuid
            schema = sql.Identifier("termux_heartbeat_" + uuid.uuid4().hex)
            conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
            token = "a" * 64
            digest = t.token_hash(token)
            conn.execute("""CREATE TABLE bob_android_diagnostic_devices
                (token_hash text PRIMARY KEY, revoked boolean, expires_at timestamptz, created_at timestamptz)""")
            conn.execute("INSERT INTO bob_android_diagnostic_devices VALUES (%s,false,now()+interval '1 day',now())", (digest,))
            conn.execute("CREATE TABLE bob_termux_maintenance(token_hash text PRIMARY KEY, state jsonb NOT NULL)")
            conn.execute("INSERT INTO bob_termux_maintenance VALUES (%s,%s::jsonb)", (digest,json.dumps(state())))
            t.init(conn)
            t.init(conn)
            value = dict(sessionId=SID, expiresAt=NOW+1800, active=True, result=None)
            payload = dict(action="termux-exchange", token=token, value=value)
            with patch.dict(os.environ, {"BOB_TERMUX_SCALAR_HEARTBEAT":"1"}), patch("time.time",return_value=NOW+40) as clock:
                t.handle(conn, payload)
                saved, seen = conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone()
                self.assertEqual((saved["seenAt"],seen),(NOW,NOW+40))
                # Idle polls inside ten seconds retain the true persisted
                # clock; at the boundary refresh without rewriting JSONB.
                for elapsed in (3, 6, 9):
                    clock.return_value = NOW+40+elapsed
                    self.assertIsNone(t.handle(conn,payload)["command"])
                    after, seen = conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone()
                    self.assertEqual((after,seen),(saved,NOW+40))
                clock.return_value = NOW+50
                t.handle(conn,payload)
                after, seen = conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone()
                self.assertEqual((after,seen),(saved,NOW+50))
                device=t.handle(conn,dict(action="termux-mcp",name=t.TOOLS[0],arguments={}))["devices"][0]
                self.assertTrue(device["online"])
                queued=t.handle(conn,dict(action="termux-mcp",name=t.TOOLS[1],arguments={**job(),"deviceId":digest[:12]}))
                self.assertEqual(queued["status"],"queued")
                self.assertEqual(t.handle(conn,payload)["command"]["requestId"],RID)
                self.assertIsNone(t.handle(conn,payload)["command"])
                clock.return_value = NOW+51
                value["result"] = dict(requestId=RID,status="completed",output="ok",exitCode=0)
                t.handle(conn,payload)
                saved, seen = conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone()
                self.assertEqual(seen,NOW+51)
                self.assertEqual(saved["jobs"][0]["status"],"completed")
                # Android repeats the exact receipt until a new job starts.
                # No UPDATE for the already durable result within 10 seconds.
                for elapsed in (3, 6, 9):
                    clock.return_value = NOW+51+elapsed
                    self.assertIsNone(t.handle(conn,payload)["command"])
                    self.assertEqual(conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone(), (saved,NOW+51))
                clock.return_value = NOW+61
                t.handle(conn,payload)
                self.assertEqual(conn.execute("SELECT state,seen_at FROM bob_termux_maintenance").fetchone(), (saved,NOW+61))
                status=t.handle(conn,dict(action="termux-mcp",name=t.TOOLS[0],arguments={}))
                self.assertTrue(status["scalarHeartbeatEnabled"])
                # STOP must bypass coalescing even when the old result repeats.
                clock.return_value = NOW+62
                value["active"]=False
                t.handle(conn,payload)
                self.assertFalse(conn.execute("SELECT state FROM bob_termux_maintenance").fetchone()[0]["active"])
            conn.rollback()

class Runner(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.env=patch.dict(os.environ,{'HOME':self.tmp.name,'PREFIX':'/usr','BOB_TEST_PRIVATE_SECRET':'do-not-inherit'})
        self.env.start();self.addCleanup(self.env.stop)
    def test_output_exit_workdir_and_no_inherited_secret(self):
        result=runner.execute('printf "%s" "${BOB_TEST_PRIVATE_SECRET-unset}"; pwd; exit 7')
        self.assertEqual(result['status'],'completed');self.assertEqual(result['exitCode'],7)
        self.assertIn('unset',result['output']);self.assertIn('/bob-work',result['output'])
    def test_timeout_output_limit_and_no_stdin(self):
        self.assertEqual(runner.execute('sleep 5',timeout=.05)['status'],'timeout')
        r=runner.execute('yes x',output_limit=100)
        self.assertEqual(r['status'],'output-limit');self.assertLessEqual(len(r['output'].encode()),100)
        self.assertNotEqual(runner.execute('read secret')['exitCode'],0)
    def test_launch_failures_are_fixed_codes_without_exception_details(self):
        for error, code in [
            (FileNotFoundError('private path'), 'TERMUX_RUNNER_SHELL_MISSING'),
            (PermissionError('private path'), 'TERMUX_RUNNER_SHELL_DENIED'),
            (OSError('private path'), 'TERMUX_RUNNER_SHELL_START_FAILED'),
        ]:
            with patch.object(runner.subprocess, 'Popen', side_effect=error):
                self.assertEqual(runner.execute('printf ok'),
                                 dict(status='launch-failed', output=code, exitCode=-999))
        with patch.object(runner.Path, 'home', side_effect=RuntimeError('private path')):
            self.assertEqual(runner.execute('printf ok')['output'], 'TERMUX_RUNNER_WORKDIR_FAILED')

    def test_background_pipe_does_not_block_return_forever(self):
        self.assertEqual(runner.execute('sleep 5 & wait',timeout=.05)['status'],'timeout')


    def test_runtime_metadata_is_preserved_without_widening_secret_inheritance(self):
        with patch.dict(os.environ, {
            'PREFIX': '/data/data/com.termux/files/usr',
            'TERMUX_APP__AM_SOCKET_SERVER_ENABLED': 'true',
            'TERMUX_APP__PACKAGE_NAME': 'com.termux',
            'TERMUX__PREFIX': '/data/data/com.termux/files/usr',
            'LD_PRELOAD': '/data/data/com.termux/files/usr/lib/libtermux-exec.so',
            'TERMUX_APP__FAKE_TOKEN': 'private',
        }), patch.object(runner.subprocess, 'Popen', side_effect=OSError) as spawn:
            runner.execute('printf ok')
            env = spawn.call_args.kwargs['env']
            self.assertEqual(env['TERMUX_APP__AM_SOCKET_SERVER_ENABLED'], 'true')
            self.assertEqual(env['TERMUX_APP__PACKAGE_NAME'], 'com.termux')
            self.assertEqual(env['LD_PRELOAD'], '/data/data/com.termux/files/usr/lib/libtermux-exec.so')
            self.assertNotIn('TERMUX_APP__FAKE_TOKEN', env)
            self.assertNotIn('BOB_TEST_PRIVATE_SECRET', env)
        with patch.dict(os.environ, {'LD_PRELOAD': '/tmp/untrusted.so'}), \
                patch.object(runner.subprocess, 'Popen', side_effect=OSError) as spawn:
            runner.execute('printf ok')
            self.assertNotIn('LD_PRELOAD', spawn.call_args.kwargs['env'])

if __name__=='__main__':unittest.main()
