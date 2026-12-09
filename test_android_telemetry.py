import copy
import io
import json
import os
import unittest
import uuid
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
import android_telemetry as a
import android_telemetry_http as http

NOW=datetime.now(timezone.utc)
def report(at=None):
    return dict(reportId=uuid.uuid4().hex,observedAt=(at or datetime.now(timezone.utc)).isoformat(),
        appVersionCode=10213,lastCode='UNRECOGNIZED_INPUT',lastEventAt=None,
        **{k:False for k in a.BOOLS})

def technical_report(**changes):
    return dict(dict(schemaVersion=1, reportId=uuid.uuid4().hex, appVersionCode=11329,
        finishedAtMs=int(datetime.now(timezone.utc).timestamp()*1000), outcome='STOPPED', failureCode='TIMEOUT',
        clickAttempts=None, clicksAccepted=None, clicksRejected=None, confirmed=0, total=1), **changes)

class Boundary(unittest.TestCase):
    def test_local_interruption_reason_is_optional_closed_and_failure_only(self):
        now = datetime.now(timezone.utc)
        probe = dict(runId=uuid.uuid4().hex, endedAt=now.isoformat(),
                     result='LOCAL_PIN_INTERRUPTED', completed=False, marketStatus='NOT_OBSERVED')
        self.assertEqual(a.validate_pin_probe(probe, now), probe)
        for reason in ('USER_TOUCH', 'WINDOW_EVENT', 'SCREEN_LOCKED', 'ACCESS_DISABLED',
                       'SERVICE_STOPPED', 'EXCEPTION', 'STOPPED', 'OTHER'):
            value = dict(probe, interruptionReason=reason)
            self.assertEqual(a.validate_report(dict(report(now), pinProbe=value), now)['pinProbe'], value)
        for reason in ('private screen text', '', 123, None, ['USER_TOUCH']):
            with self.assertRaises(ValueError):
                a.validate_pin_probe(dict(probe, interruptionReason=reason), now)
        for result in ('LOCAL_PIN_HOME_VISIBLE', 'LOCAL_PIN_TIMEOUT'):
            with self.assertRaises(ValueError):
                a.validate_pin_probe(dict(probe, result=result, interruptionReason='USER_TOUCH'), now)

    def test_native_research_receipt_is_only_bounded_scheduler_evidence(self):
        now = datetime(2026, 12, 2, 20, 0, tzinfo=timezone.utc)
        p = report(now)
        window = int(datetime(2026, 12, 2, 19, 15, tzinfo=timezone.utc).timestamp()*1000)
        start = int(datetime(2026, 12, 2, 19, 45, tzinfo=timezone.utc).timestamp()*1000)
        valid = dict(enabled=True, scheduled=True, lastStartMs=start, lastWindowMs=window)
        self.assertEqual(a.validate_report(dict(p, nativeResearch=valid), now)['nativeResearch'], valid)
        a.validate_report(p, now)  # Installed older apps remain compatible.
        for bad in (dict(valid, enabled=False), dict(valid, scheduled=1),
                    dict(valid, lastStartMs=None), dict(valid, lastWindowMs=start+1),
                    dict(valid, lastStartMs=True), dict(valid, lastStartMs=10**30),
                    dict(valid, lastWindowMs=window-3600000),
                    dict(valid, lastWindowMs=window-4*86400000),
                    dict(valid, computed=True), dict(valid, token='private')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                a.validate_report(dict(p, nativeResearch=bad), now)
        stopped = dict(valid, enabled=False, scheduled=False)
        self.assertEqual(a.validate_report(dict(p, nativeResearch=stopped), now)['nativeResearch'], stopped)
        empty = dict(enabled=True, scheduled=True, lastStartMs=None, lastWindowMs=None)
        self.assertEqual(a.validate_report(dict(p, nativeResearch=empty), now)['nativeResearch'], empty)

    def test_technical_report_validation_is_strict(self):
        valid=technical_report(failureCode='APP_CHANGED')
        self.assertEqual(a.validate_workflow_report(valid),valid)
        for change in (dict(task='private text'), dict(schemaVersion=True), dict(failureCode='private text'),
                       dict(clickAttempts=True), dict(clickAttempts=1,clicksAccepted=2),
                       dict(clickAttempts=1,clicksAccepted=1,clicksRejected=1),
                       dict(confirmed=2), dict(outcome='VERIFIED',failureCode='NONE'),
                       dict(finishedAtMs=10**30)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                a.validate_workflow_report(dict(valid,**change))
        self.assertEqual(a.validate_workflow_report(dict(valid,clickAttempts=0))['clickAttempts'],0)
        self.assertIsNone(a.validate_workflow_report(valid)['clickAttempts'])
    def test_workflow_repair_evidence(self):
        data = report()
        case = dict(id=str(uuid.uuid4()), state='OPEN', firstReason='UNKNOWN_EDITOR',
                    lastReason='LOGIN_TIMEOUT', firstVersion=0, lastVersion=data['appVersionCode'])
        self.assertEqual(a.validate_report(dict(data, workflowRepair=case))['workflowRepair'], case)
        a.validate_report(dict(data, workflowRepair=dict(case, state='DEVICE_CONFIRMED', lastReason='NONE')))
        for change in [dict(state='DEVICE_CONFIRMED'), dict(label='private'), dict(firstVersion=True),
                       dict(id='private'), dict(lastVersion=0), dict(lastReason='NONE')]:
            with self.assertRaises(ValueError):
                a.validate_report(dict(data, workflowRepair=dict(case, **change)))
    def test_held_sale_lab_receipt_cannot_claim_execution_or_carry_private_values(self):
        value=report()
        event=dict(id=str(uuid.uuid4()), at=value['observedAt'], side='SELL', click='NONE',
                   stage='DONE', code='LAB_ORDER_READY_NOT_SENT',
                   trace=['SUBMIT_ORDER/ENTERED', 'DONE/LAB_ORDER_READY_NOT_SENT'])
        value['formTest']=event
        self.assertEqual(a.validate_report(value)['formTest']['code'],'LAB_ORDER_READY_NOT_SENT')
        for key, bad in (('code','ORDER_EXECUTED'), ('trace',['DONE/private broker value'])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                a.validate_report({**value,'formTest':{**event,key:bad}})

    def test_form_trace_distinguishes_tab_image_and_colour_failures(self):
        value=report()
        event=dict(id=str(uuid.uuid4()),at=value['observedAt'],side='BUY',click='ACCEPTED',
                   stage='VERIFY_FORM',code='KAUF_NICHT_BESTAETIGT')
        value['formTest']=event
        a.validate_report(value)
        for reason in ('BUY_TAB_AMBIGUOUS','IMAGE_SECURE_WINDOW','BUY_GREEN_MISSING','TREE_CHANGED','TYPE_LABEL_MISSING','BUY_TOUCH_COMPLETED'):
            event['trace']=['OPEN_FORM/ACCEPTED','VERIFY_FORM/'+reason,'VERIFY_FORM/'+event['code']]
            self.assertEqual(a.validate_report(value)['formTest']['trace'],event['trace'])
        for trace in ([],['VERIFY_FORM/private text'],['VERIFY_FORM/ENTERED']*41):
            event['trace']=trace
            with self.assertRaises(ValueError):a.validate_report(value)

    def test_current_receipt_is_independent_of_legacy_pending_archive(self):
        p=report();p['pendingRun']=True
        p['runDelivery']={'currentPending':False,'currentConfirmed':True,'archivedPending':2}
        p['detailTransfer']={'state':'DEFERRED','saved':1,'deferred':2,'at':NOW.isoformat()}
        self.assertTrue(a.validate_report(p)['runDelivery']['currentConfirmed'])
        valid=p['runDelivery'].copy()
        for bad in [dict(valid,currentPending=True),dict(valid,currentConfirmed=1),
                    dict(valid,archivedPending=True),dict(valid,archivedPending=-1),
                    dict(valid,archivedPending=100001),dict(valid,batchId='private'),
                    dict(valid,archivedPending=0)]:
            p['runDelivery']=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):a.validate_report(p)
        p['runDelivery']=dict(valid,archivedPending=0);p['pendingRun']=False
        self.assertTrue(a.validate_report(p)['runDelivery']['currentConfirmed'])
        p['runDelivery']={'currentPending':True,'currentConfirmed':False,'archivedPending':0}
        p['pendingRun']=True
        self.assertFalse(a.validate_report(p)['runDelivery']['currentConfirmed'])
        # Older installed clients do not need to send the new summary.
        del p['runDelivery'];a.validate_report(p)

    def test_workflow_report_contains_only_bounded_technical_result(self):
        valid={'state':'SUCCEEDED','source':'LOCAL','confirmed':2,'total':2,'at':NOW.isoformat()}
        p=report();p['workflow']=valid
        self.assertEqual(a.validate_report(p)['workflow'],valid)
        p['workflow'] = dict(valid, favoritesObservations={'LABEL_PASSIVE': 16, 'TARGET_READY': 1, 'WORD_ORDER': 7, 'NO_NAV_ANCHOR': 5})
        self.assertEqual(a.validate_report(p)['workflow'], p['workflow'])
        p['workflow'] = dict(valid, favoritesObservations={
            'SEMANTIC_CLICK_ATTEMPT': 2, 'VISUAL_READY': 3,
            'VISUAL_CAPTURE_REQUESTED': 1, 'VISUAL_CLICK_ATTEMPT': 1,
            'VISUAL_GESTURE_COMPLETED': 1, 'VISUAL_TARGET_AMBIGUOUS': 2,
            'VISUAL_INPUT_BLOCK': 1, 'VISUAL_FORM_BLOCK': 1, 'VISUAL_METHOD_PAUSED': 4,
            'VISUAL_ACTION_TRADE': 1, 'VISUAL_ACTION_REGION_OUTSIDE': 1,
            'RETRY_REEVALUATE': 3, 'RETRY_SEMANTIC': 2, 'RETRY_CONTEXT_WAIT': 1,
            'FOCUSED_VISUAL_READY': 3, 'FOCUSED_VISUAL_TEXT': 1, 'FOCUSED_VISUAL_CLICK': 1,
            'FAVORITES_TAP_LABEL': 1, 'FAVORITES_TAP_CENTER': 1, 'FAVORITES_TAP_UPPER_INTERIOR': 1,
            'FOCUSED_METHOD_READY': 3, 'FOCUSED_METHOD_EXHAUSTED': 1,
            'FAVORITES_PREVIOUS_UNCONFIRMED': 2, 'FAVORITES_CONFIRMED_UPPER_INTERIOR': 1,
            'FOCUSED_BLOCK_ANCESTOR': 1, 'FOCUSED_LAYOUT_ALLOWED': 1, 'FOCUSED_ADJACENT_ALLOWED': 1,
            'FOCUSED_DISJOINT_CLIPPED': 1, 'FOCUSED_CLEAR_CROP': 1, 'FAVORITES_WINDOW_RETURNED': 1, 'FIRST_TAP_WINDOW_DEGIRO': 1,
            'FIRST_SELECT_ABSENT': 1, 'FIRST_SELECT_CONTEXT_READY': 1, 'OCR_CROP_NO_TAB': 1,
            'FOCUSED_ANCHOR_LEFT_MISSING': 1,
            'FOCUSED_ANCHOR_RIGHT_MISSING': 1,
            'FOCUSED_ANCHOR_LEFT_AMBIGUOUS': 1,
            'FOCUSED_ANCHOR_RIGHT_AMBIGUOUS': 1,
            'FOCUSED_ANCHOR_NESTED': 1,
            'FOCUSED_BLOCK_KIND_WEB': 1, 'FOCUSED_BLOCK_PARENT_UNKNOWN': 1,
            'FOCUSED_MULTIPLE_BLOCKERS': 1, 'FOCUSED_BLOCK_NO_CLICK': 1,
            'ACTION_TARGET_MISSING': 1, 'ACTION_ROOT_MISSING': 1, 'ACTION_APP_CHANGED': 1, 'ACTION_WINDOW_CHANGED': 1, 'FOCUSED_PARTIAL_CLICK_NEIGHBOR': 1, 'FOCUSED_PARTIAL_CLICK_LAUNCHER': 1, 'FOCUSED_PARTIAL_CLICK_OTHER_NAMED': 1, 'FOCUSED_PARTIAL_CLICK_UNNAMED': 1})
        self.assertEqual(a.validate_report(p)['workflow'], p['workflow'])
        p['workflow'] = dict(valid, favoritesObservations={code: 1 for code in ('POST_CLICK_ROOT_MISSING', 'POST_CLICK_APP_CHANGED', 'POST_CLICK_WINDOW_CHANGED', 'POST_CLICK_WINDOW_SAME', 'POST_CLICK_TARGET_SELECTED', 'POST_CLICK_TARGET_UNSELECTED', 'POST_CLICK_DESTINATION_VISIBLE', 'POST_CLICK_DESTINATION_MISSING')})
        self.assertEqual(a.validate_report(p)['workflow'], p['workflow'])
        with self.assertRaises(ValueError):
            a.validate_report(dict(p, workflow=dict(valid, favoritesObservations={'POST_CLICK_PRIVATE_TEXT': 1})))
        for counts in ({'VISUAL_PRIVATE_TEXT': 1}, {'VISUAL_READY': 65536},
                       {'private screen text': 1}, {'LABEL_PASSIVE': True}, {'NO_WINDOW': -1}):
            with self.assertRaises(ValueError):
                a.validate_report(dict(p, workflow=dict(valid, favoritesObservations=counts)))
        for count in (0, 1, 60):
            p['workflow'] = dict(valid, favoritesClickAttempts=count)
            self.assertEqual(a.validate_report(p)['workflow']['favoritesClickAttempts'], count)
        for bad in [dict(valid,favoritesClickAttempts=True),dict(valid,favoritesClickAttempts=-1),
                    dict(valid,favoritesClickAttempts=1001),dict(valid,goal='private goal'),dict(valid,app='private.app'),
                    dict(valid,state='raw error'),dict(valid,source='provider key'),
                    dict(valid,confirmed=True),dict(valid,confirmed=1),dict(valid,total=49,confirmed=49),
                    dict(valid,confirmed=0,total=0),dict(valid,at=(NOW+timedelta(minutes=5)).isoformat())]:
            p['workflow']=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):a.validate_report(p)
        p['workflow']=dict(valid,confirmed=48,total=48)
        self.assertEqual(a.validate_report(p)['workflow']['total'],48)
        # Old last-event timestamps are retained, while observedAt records report freshness.
        p['workflow']=dict(valid,at=(NOW-timedelta(days=3)).isoformat())
        a.validate_report(p)

    def test_fixed_workflow_reason_and_connection_error(self):
        value=report(); value['lastCode']='CONNECTION_ERROR'
        value['workflow']={'state':'STOPPED','source':'LOCAL','confirmed':0,'total':2,
                           'reason':'CONNECTION_ERROR','at':NOW.isoformat()}
        self.assertEqual(a.validate_report(value)['workflow']['reason'],'CONNECTION_ERROR')
        value['workflow']['reason']='private screen text'
        with self.assertRaises(ValueError): a.validate_report(value)

    def test_search_diagnostics_use_fixed_codes_without_screen_content(self):
        for code in ('SEARCH_TREE_EMPTY','SEARCH_NOT_ACTIONABLE','SEARCH_NO_PROGRESS','SEARCH_TRANSITION_PENDING','SEARCH_RETRY_PARENT'):
            value=report();value['lastCode']=code
            self.assertEqual(a.validate_report(value)['lastCode'],code)
            value['screenText']='Mit Namen, ISIN oder Symbol suchen'
            with self.assertRaises(ValueError):a.validate_report(value)
    def test_report_rejects_extra_content_and_invalid_states(self):
        self.assertEqual(a.validate_report(report())['lastCode'],'UNRECOGNIZED_INPUT')
        for key,value in [('screenText','account'),('token','secret'),('appVersionCode',True),('lastCode','raw screen text'),('running',1),('observedAt',(NOW-timedelta(days=2)).isoformat()),('lastEventAt','bad')]:
            p=report();p[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):a.validate_report(p)
    def test_paired_detail_transfer_aggregate_is_read_only_and_bounded(self):
        for state in a.DETAIL_STATES:
            p=report()
            p['detailTransfer']={'state':state,'saved':0,'deferred':8,
                                  'at':datetime.now(timezone.utc).isoformat()}
            self.assertEqual(a.validate_report(p)['detailTransfer']['state'],state)
            self.assertFalse('listBatchId' in json.dumps(p))
        p=report()
        valid={'state':'DEFERRED','saved':0,'deferred':8,
               'at':datetime.now(timezone.utc).isoformat()}
        for bad in [
            dict(valid,screenText='account information'),
            dict(valid,state='Raw error: Token 123'),
            dict(valid,saved=True),
            dict(valid,deferred=121),
            dict(valid,deferred=-1),
            dict(valid,saved=1.5),
            dict(valid,at=(datetime.now(timezone.utc)-timedelta(days=2)).isoformat())
        ]:
            p['detailTransfer']=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                a.validate_report(p)
        p['detailTransfer']=valid
        p['detailTransfer']['batchId']='a'*32
        with self.assertRaises(ValueError):
            a.validate_report(p)
        p=report()
        p['pinProbe']='not a valid probe'
        p['detailTransfer']=valid
        with self.assertRaises(ValueError):
            a.validate_report(p)


    def test_bounded_degiro_process_ram_without_phone_content(self):
        end=datetime.now(timezone.utc)
        good=dict(phase='GOLD_LIST',startedAt=(end-timedelta(seconds=21)).isoformat(),
                  finishedAt=end.isoformat(),durationSec=21,endReason='STOPPED',
                  sampleIntervalSec=3,sampleCount=8,startPssMiB=100.0,
                  sampledPeakPssMiB=130.5,endPssMiB=110.2,
                  sampledPeakJavaHeapMiB=49.1)
        p=report();p['degiroRam']=good
        self.assertEqual(a.validate_report(p)['degiroRam']['sampledPeakPssMiB'],130.5)
        self.assertNotIn('isin',json.dumps(p).lower())
        for bad in [
            dict(good,screenText='account'),
            dict(good,session='remote token'),
            dict(good,phase='private-app'),
            dict(good,sampleIntervalSec=0),
            dict(good,sampleCount=True),
            dict(good,peakPssMiB='13.5'),
            dict(good,sampledPeakPssMiB=90.0),
            dict(good,endPssMiB=-1),
            dict(good,startedAt=(end+timedelta(minutes=1)).isoformat()),
            dict(good,finishedAt=(end-timedelta(days=2)).isoformat()),
        ]:
            p['degiroRam']=bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                a.validate_report(p)
        zero=dict(good,sampleCount=0,startPssMiB=None,
                  sampledPeakPssMiB=None,endPssMiB=None,
                  sampledPeakJavaHeapMiB=None)
        p['degiroRam']=zero
        a.validate_report(p)

    def test_token_must_be_high_entropy_shape(self):
        for token in ['',None,'password','a'*63,'A'*64]:
            with self.assertRaises(PermissionError):a.token_hash(token)
        self.assertNotEqual(a.token_hash('a'*64),'a'*64)

class Handler:
    def __init__(self,body,auth=False,headers=None):
        raw=json.dumps(body).encode();self.headers={'Content-Length':str(len(raw)),'Content-Type':'application/json',**(headers or {})}
        self.rfile=io.BytesIO(raw);self.wfile=io.BytesIO();self.auth=auth;self.code=None
    def authenticated(self):return self.auth
    def send_response(self,code):self.code=code
    def send_header(self,*args):pass
    def end_headers(self):pass

class HttpBoundary(unittest.TestCase):
    def test_pairing_needs_login_and_same_origin(self):
        for auth,origin,expected in [(False,True,401),(True,False,403)]:
            h=Handler({'action':'register','tokenHash':'a'*64},auth)
            with patch('bob_auth.same_origin',return_value=origin):
                http.route(h,'POST','/api/android-diagnostics/pair',lambda _:self.fail('forwarded'))
            self.assertEqual(h.code,expected)
    def test_report_credential_never_grants_pairing_or_read(self):
        h=Handler(report(),headers={'Authorization':'Bearer '+'a'*64})
        sent=[]
        http.route(h,'POST','/api/android-diagnostics/report',lambda p:sent.append(p) or {'ok':True})
        self.assertEqual(h.code,200);self.assertEqual(sent[0]['action'],'report')
        h=Handler({'action':'register'},headers={'Authorization':'Bearer '+'a'*64})
        http.route(h,'POST','/api/android-diagnostics/pair',lambda _:self.fail('paired'))
        self.assertEqual(h.code,401)
        h=Handler({})
        http.route(h,'GET','/api/android-diagnostics/report',lambda _:self.fail('read'))
        self.assertEqual(h.code,405)
    def test_cookie_alone_cannot_submit_phone_report(self):
        h=Handler(report(),auth=True)
        http.route(h,'POST','/api/android-diagnostics/report',lambda _:self.fail('forwarded'))
        self.assertEqual(h.code,401)
    def test_errors_do_not_expose_credentials(self):
        h=Handler(report(),headers={'Authorization':'Bearer '+'a'*64})
        def fail(_):raise RuntimeError('secret '+('a'*64))
        http.route(h,'POST','/api/android-diagnostics/report',fail)
        self.assertEqual(h.code,503);self.assertNotIn(b'a'*64,h.wfile.getvalue())

class Database(unittest.TestCase):
    def test_technical_report_exact_receipt_deduplication_and_revoke(self):
        url=os.environ.get('BOB_TEST_DATABASE_URL')
        if not url:self.skipTest('CI PostgreSQL not configured')
        import psycopg
        with psycopg.connect(url) as conn:
            try:
                schema='android_diag_'+uuid.uuid4().hex
                conn.execute('CREATE SCHEMA '+schema);conn.execute('SET LOCAL search_path TO '+schema);a.init(conn)
                token='a'*64
                def submit(value, key=token):
                    return a.handle(conn,{'action':'report','token':key,'report':{'workflowReport':value}})
                first=technical_report()
                with self.assertRaises(PermissionError):submit(first)
                a.handle(conn,{'action':'register','tokenHash':a.token_hash(token)})
                self.assertEqual(submit(first),{'ok':True,'saved':True,'reportId':first['reportId']})
                self.assertEqual(submit(first)['reportId'],first['reportId'])
                self.assertEqual(a.status(conn)['devices'][0]['technicalWorkflowReportCount'],1)
                with self.assertRaises(ValueError):submit(dict(first,total=2))
                for _ in range(a.WORKFLOW_REPORT_CAPACITY):submit(technical_report())
                state=a.status(conn)['devices'][0]
                self.assertEqual(state['technicalWorkflowReportCount'],a.WORKFLOW_REPORT_CAPACITY)
                self.assertIsNone(state['report'])
                a.handle(conn,{'action':'revokeAll'})
                self.assertIsNone(a.status(conn)['devices'][0]['technicalWorkflowReport'])
                with self.assertRaises(PermissionError):submit(first)
            finally:conn.rollback()

    def test_pair_report_retry_reorder_revoke_and_private_status(self):
        url=os.environ.get('BOB_TEST_DATABASE_URL')
        if not url:self.skipTest('CI PostgreSQL not configured')
        import psycopg
        with psycopg.connect(url) as conn:
            try:
                schema='android_diag_'+uuid.uuid4().hex
                conn.execute('CREATE SCHEMA '+schema);conn.execute('SET LOCAL search_path TO '+schema);a.init(conn)
                import bob_repair_store
                bob_repair_store.init(conn)
                token='a'*64;digest=a.token_hash(token);p=report()
                p['workflow'] = dict(state='STOPPED', source='LOCAL', total=1, confirmed=0,
                                     reason='TIMEOUT', at=p['observedAt'])
                with self.assertRaises(PermissionError):a.handle(conn,{'action':'report','token':token,'report':p})
                a.handle(conn,{'action':'register','tokenHash':digest})
                self.assertTrue(a.handle(conn,{'action':'report','token':token,'report':p})['saved'])
                self.assertTrue(a.handle(conn,{'action':'report','token':token,'report':p})['saved'])
                counter = bob_repair_store.handle(conn, 'read', {})
                self.assertEqual(counter['detected'], 1)
                self.assertEqual(counter['events'][0]['code'], 'handset-workflow-failed')
                older=report(datetime.now(timezone.utc)-timedelta(minutes=5))
                a.handle(conn,{'action':'report','token':token,'report':older})
                state=a.status(conn);self.assertEqual(state['devices'][0]['report']['reportId'],p['reportId'])
                self.assertNotIn(digest,json.dumps(state));self.assertNotIn(token,json.dumps(state))
                self.assertTrue(state['devices'][0]['fresh'])
                self.assertIsNotNone(state['devices'][0]['expiresAt'])
                a.handle(conn,{'action':'register','tokenHash':digest,'untilRevoked':True})
                self.assertIsNone(a.status(conn)['devices'][0]['expiresAt'])
                self.assertTrue(a.status(conn)['devices'][0]['fresh'])
                with self.assertRaises(PermissionError):a.handle(conn,{'action':'report','token':'b'*64,'report':p})
                a.handle(conn,{'action':'revokeAll'})
                self.assertIsNone(a.status(conn)['devices'][0]['report'])
                with self.assertRaises(PermissionError):a.handle(conn,{'action':'report','token':token,'report':p})
                a.handle(conn,{'action':'register','tokenHash':a.token_hash('c'*64)})
                conn.execute("UPDATE bob_android_diagnostic_devices SET expires_at=now()-interval '1 minute'")
                with self.assertRaises(PermissionError):a.handle(conn,{'action':'report','token':'c'*64,'report':p})
            finally:conn.rollback()
