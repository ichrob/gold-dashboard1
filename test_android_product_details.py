import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import android_list as a
import android_telemetry_http as http
from test_android_observations import MemoryDb, run, ISIN
from test_android_telemetry import Handler

NOW=1793271600

class DetailsTest(unittest.TestCase):
    def test_missing_audit_table_does_not_abort_read_planning(self):
        class EmptyDb:
            def execute(self,sql,params=()):
                if not sql.startswith("SELECT to_regclass("):
                    raise AssertionError('Missing audit table must not be queried')
                return self
            def fetchone(self):return (None,)
        ended=a.reader_terminal_isins(EmptyDb(),[dict(isin=ISIN)],NOW)
        self.assertEqual(ended,set())
        self.assertEqual(len(a.detail_plan([dict(isin=ISIN)],[],NOW,ended)),1)

    def test_server_terminal_audit_drives_new_list_and_selected_plan(self):
        active='DE000FE2JJ20'
        proof=dict(issuerVerified=True,issuerTerminal=True,issuerStatus=2,issuerRawStatus=8)
        audit=dict(lastCheckedAt=datetime.fromtimestamp(NOW-60,timezone.utc).isoformat(),
                   listUploadedAt='previous-list',items=[dict(isin=ISIN,state='terminated',sourceStatusEvidence=proof)])
        products=[dict(isin=ISIN),dict(isin=active)]
        class Db:
            def execute(self,sql,params=()):
                self.sql=sql
                return self
            def fetchone(self):return (audit,)
        db=Db()
        ended=a.reader_terminal_isins(db,products,NOW)
        self.assertEqual(ended,{ISIN})
        self.assertTrue(db.sql.startswith('SELECT '))
        rows=[dict(isin=ISIN),dict(isin=active)]
        self.assertEqual([p['isin'] for p in a.detail_plan(rows,products,NOW,ended)],[active])
        self.assertEqual(a.refresh_plan(rows,products,[ISIN],ended),[])
        original=copy.deepcopy(audit)
        for change in [dict(issuerVerified=False),dict(issuerTerminal=False),
                       dict(issuerRawStatus=True),dict(issuerRawStatus=1),dict(issuerStatus=True)]:
            audit['items'][0]['sourceStatusEvidence']={**proof,**change}
            self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        audit.clear();audit.update(copy.deepcopy(original))
        # A newer verified active issuer observation overrides the cached terminal proof.
        products[0]['quote']=dict(isin=ISIN,productVerified=True,metadata={'status':1})
        self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        del products[0]['quote']
        for at in [NOW+1,NOW-14*3600-1]:
            audit['lastCheckedAt']=datetime.fromtimestamp(at,timezone.utc).isoformat()
            self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        audit.clear();audit.update(original)
        self.assertEqual(a.reader_terminal_isins(db,[dict(isin=active)],NOW),set())
        self.assertNotIn('quote',products[0])

    def test_dynamic_bnp_terminal_read_plan_requires_exact_fresh_issuer_proof(self):
        active='DE000FE2JJ20'
        proof=dict(issuerVerified=True, issuerTerminal=True, issuerStatus=2,
                   issuerRawStatus=None, issuerQuoteFailureProvider='BNP',
                   secondaryInactive=False)
        row=dict(isin=ISIN,state='terminated',identityEvidence='source-matched',
                 source='BNP Paribas · offizielle Produktdaten',sourceStatusEvidence=proof)
        audit=dict(lastCheckedAt=datetime.fromtimestamp(NOW-60,timezone.utc).isoformat(),
                   items=[row])
        products=[dict(isin=ISIN),dict(isin=active)]
        class Db:
            def execute(self,sql,params=()):
                self.sql=sql
                return self
            def fetchone(self):
                return ('bob_degiro_product_audit',) if self.sql.startswith('SELECT to_regclass(') else (audit,)
        db=Db()
        ended=a.reader_terminal_isins(db,products,NOW)
        self.assertEqual(ended,{ISIN})
        self.assertEqual([p['isin'] for p in a.detail_plan(products,products,NOW,ended)],[active])
        self.assertEqual(a.refresh_plan(products,products,[ISIN],ended),[])
        for change in [dict(issuerVerified=False),dict(issuerTerminal=False),
                       dict(issuerStatus=1),dict(issuerStatus=True),
                       dict(issuerRawStatus=1),dict(issuerQuoteFailureProvider='SG'),
                       dict(secondaryInactive=True)]:
            row['sourceStatusEvidence']={**proof,**change}
            self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        row['sourceStatusEvidence']=proof
        for key,value in [('state','incomplete'),('identityEvidence','list-confirmed'),
                          ('source','comdirect Informer · öffentliche Produktdaten')]:
            old=row[key]
            row[key]=value
            self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
            row[key]=old
        for at in [NOW+1,NOW-14*3600-1]:
            audit['lastCheckedAt']=datetime.fromtimestamp(at,timezone.utc).isoformat()
            self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        audit['lastCheckedAt']=datetime.fromtimestamp(NOW-60,timezone.utc).isoformat()
        products[0]['quote']=dict(isin=ISIN,productVerified=True,metadata={'status':1})
        self.assertEqual(a.reader_terminal_isins(db,products,NOW),set())
        del products[0]['quote']
        self.assertEqual(a.reader_terminal_isins(db,[dict(isin=active)],NOW),set())

    def test_exact_dated_bnp_knockouts_skip_futile_sunday_detail_reads(self):
        from public_product_terms import TERMINAL
        now = datetime(2026,11,22,6,0,tzinfo=timezone.utc).timestamp()
        ended = ['DE000PJ74D83','DE000PJ77NE7']
        active = 'DE000SX7PE74'
        proofs=[]
        for isin in ended:
            official=TERMINAL[isin]
            proofs.append(dict(isin=isin,state='terminated',sourceStatusEvidence=dict(
                issuerVerified=True,issuerTerminal=True,issuerStatus=2,
                issuerRawStatus=None,terminalKind='knocked_out',
                terminalDate=official['confirmedOn'],
                terminalSourceUrl=official['sourceUrl'])))
        audit=dict(lastCheckedAt=datetime.fromtimestamp(now-60,timezone.utc).isoformat(),
            items=proofs)
        products=[dict(isin=isin) for isin in ended+[active]]
        class Db:
            def execute(self,sql,params=()):
                self.sql=sql
                return self
            def fetchone(self):
                return ('bob_degiro_product_audit',) if self.sql.startswith('SELECT to_regclass(') else (audit,)
        db=Db()
        self.assertEqual(a.reader_terminal_isins(db,products,now),set(ended))
        list_rows=[dict(isin=x) for x in ended+[active]]
        self.assertEqual([x['isin'] for x in a.detail_plan(list_rows,products,now,set(ended))],[active])
        self.assertEqual(a.refresh_plan(list_rows,products,ended,set(ended)),[])
        # The irreversible official record also prevents futile reads if an
        # older audit was rotated out before the next morning's import.
        self.assertEqual([x['isin'] for x in a.detail_plan(list_rows,products,now)],[active])
        self.assertEqual(a.refresh_plan(list_rows,products,ended),[])
        # Reject a spoofed terminal reason, wrong event date or unrelated URL.
        original=copy.deepcopy(audit['items'][0]['sourceStatusEvidence'])
        for change in ({'terminalKind':None},{'terminalDate':'2026-11-20'},
                       {'terminalSourceUrl':'https://example.invalid/'},
                       {'issuerVerified':False},{'issuerStatus':1}):
            audit['items'][0]['sourceStatusEvidence']={**original,**change}
            self.assertEqual(a.reader_terminal_isins(db,products,now),{ended[1]})
        audit['items'][0]['sourceStatusEvidence']=original
        # A newer contradictory exactly-identified issuer observation requires
        # review; it cannot be silently hidden as a terminated read.
        products[0]['quote']=dict(isin=ended[0],productVerified=True,
                                  metadata={'status':1})
        self.assertEqual(a.reader_terminal_isins(db,products,now),{ended[1]})
        self.assertIn(ended[0],[x['isin'] for x in a.detail_plan(list_rows,products,now)])
        products[0]['quote']=dict(isin=active,productVerified=True,
                                  metadata={'status':2})
        self.assertIn(ended[0],[x['isin'] for x in a.detail_plan(list_rows,products,now)])
        del products[0]['quote']
        audit['items'].append(dict(isin=active,state='terminated',sourceStatusEvidence=dict(
            original,terminalKind='knocked_out')))
        self.assertEqual(a.reader_terminal_isins(db,products,now),set(ended))
        audit['lastCheckedAt']=datetime.fromtimestamp(now-14*3600-1,timezone.utc).isoformat()
        self.assertEqual(a.reader_terminal_isins(db,products,now),set())

    def test_new_dated_official_bnp_knockout_is_not_scheduled_for_read(self):
        from public_product_terms import get_product, TERMINAL
        ended='DE000BY8XE44'
        other='DE000FE2JJ20'
        now=datetime(2026,12,16,13,0,tzinfo=timezone.utc).timestamp()
        with patch('public_product_terms.open_public_page') as external:
            record=get_product(ended)
            external.assert_not_called()
        self.assertEqual(TERMINAL[ended]['confirmedOn'],'2026-12-16')
        self.assertEqual(record['metadata']['ko'],3652.1276)
        self.assertEqual(record['terminalEvidence']['originalEventDate'],'2026-12-16')
        self.assertFalse(record['eligible'])
        self.assertFalse(record['terminalEvidence']['tradeApproved'])
        self.assertNotIn('bid',record)
        self.assertNotIn('ask',record)
        rows=[dict(isin=ended),dict(isin=other)]
        products=[dict(isin=ended),dict(isin=other)]
        self.assertEqual([x['isin'] for x in a.detail_plan(rows,products,now)],[other])
        self.assertEqual(a.refresh_plan(rows,products,[ended,other]),
                         [dict(isin=other,missingFields=['Geld','Brief','Anzeigezeit','Hebel'])])
        products[0]['quote']=dict(isin=ended,productVerified=True,metadata={'status':1})
        self.assertIn(ended,[x['isin'] for x in a.detail_plan(rows,products,now)])

    def test_list_status_uses_server_audit_not_screenshot_quote_metadata(self):
        active='DE000FE2JJ20'
        audit=dict(lastCheckedAt=datetime.fromtimestamp(NOW-60,timezone.utc).isoformat(),
            items=[dict(isin=ISIN,state='terminated',sourceStatusEvidence=dict(
                issuerVerified=True,issuerTerminal=True,issuerStatus=2,issuerRawStatus=8))])
        age = 30
        original = '2026-10-01T08:00:00Z'
        current = '2026-10-01T08:00:00+00:00'
        class Db(MemoryDb):
            def execute(self,sql,params=()):
                if sql.startswith('SELECT token_hash FROM'):self.result=('device',)
                elif sql.startswith('SELECT import_receipt, parsed_items'):
                    self.result=({'stage':'synced'},[dict(isin=ISIN),dict(isin=active)],datetime.fromtimestamp(NOW-age,timezone.utc),original)
                elif sql.startswith('SELECT payload FROM bob_paper_products'):
                    self.result=({'listUploadedAt':current,'products':[dict(isin=ISIN),dict(isin=active)]},)
                elif sql.startswith("SELECT to_regclass("):self.result=('bob_degiro_product_audit',)
                elif 'FROM bob_degiro_product_audit' in sql:self.result=(audit,)
                else:return super().execute(sql,params)
                return self
        request=dict(action='list-status',token='a'*64,
                     value=dict(batchId='b'*32,refreshIsins=[ISIN,active]))
        for age in [30, 15*3600, 7*86400, 30*86400]:
            with self.subTest(age=age):
                answer=a.handle(Db(),request,NOW)
                self.assertEqual(answer['detailIsins'],[active])
                self.assertEqual(answer['refreshIsins'],[active])
        current = '2026-10-02T08:00:00Z'
        with self.assertRaisesRegex(ValueError, 'revision no longer current'):
            a.handle(Db(),request,NOW)

    def test_terminal_requires_exact_verified_issuer_status(self):
        terminal={'isin':ISIN,'quote':{'isin':ISIN,'productVerified':True,'metadata':{'status':2}}}
        self.assertEqual(a.detail_plan([{'isin':ISIN}],[terminal],NOW),[])
        self.assertEqual(a.refresh_plan([{'isin':ISIN}],[terminal],[ISIN]),[])
        for q in [dict(terminal['quote'],productVerified=False),
                  dict(terminal['quote'],isin='DE000FE2JJ20'),
                  dict(terminal['quote'],metadata={'status':1,'tradingHalted':True}),
                  dict(terminal['quote'],metadata={'status':True})]:
            self.assertTrue(a.detail_plan([{'isin':ISIN}],[dict(terminal,quote=q)],NOW))

    def test_targeted_refresh_is_small_owned_and_quote_only(self):
        rows=[{'isin':ISIN},{'isin':'DE000FE2JJ20','listRow':{'excluded':True}}]
        plan=a.refresh_plan(rows,[],[ISIN])
        self.assertEqual(plan,[{'isin':ISIN,'missingFields':['Geld','Brief','Anzeigezeit','Hebel']}])
        for ids in [[],[ISIN,ISIN],['DE000FE2JJ20'],['DE000FB0A490'],['bad']]:
            with self.assertRaises(ValueError):a.refresh_plan(rows,[],ids)

    def test_complete_skipped_but_each_missing_field_and_expired_quote_requested(self):
        items=[{'isin':ISIN}]
        p=dict(isin=ISIN,price=10,leverage=20,ko=4000,basisPrice=3999,ratio=.1,currency='EUR',
               quote=dict(bid=10,ask=11,quoteAt=datetime.fromtimestamp(NOW,timezone.utc).isoformat()))
        self.assertEqual(a.detail_plan(items,[p],NOW),[])
        for field in ('leverage','ko','basisPrice','ratio','currency'):
            x=copy.deepcopy(p);x.pop(field)
            self.assertEqual(len(a.detail_plan(items,[x],NOW)),1)
        for change in ({'bid':None},{'ask':float('nan')},{'bid':12},{'quoteAt':'2020-01-01T00:00:00Z'},{'quoteAt':'2030-01-01T00:00:00Z'}):
            x=copy.deepcopy(p);x['quote'].update(change)
            self.assertTrue(a.detail_plan(items,[x],NOW))
        # Missing products must not disappear from the detail queue.
        self.assertEqual(a.detail_plan(items*2,[],NOW)[0]['isin'],ISIN)
        self.assertEqual(len(a.detail_plan(items*2,[],NOW)),1)
        self.assertEqual(a.detail_plan([{'isin':ISIN,'listRow':{'excluded':True}}],[],NOW),[])

    def test_only_actual_missing_values_are_in_detail_plan(self):
        p=dict(isin=ISIN,leverage=20,ko=4000,basisPrice=3999,ratio=.1,
               currency='EUR',quote=dict(bid=10,ask=11,
               quoteAt=datetime.fromtimestamp(NOW,timezone.utc).isoformat()))
        items=[{'isin':ISIN}]
        self.assertEqual(a.detail_plan(items,[p],NOW),[])
        missing=copy.deepcopy(p);missing['ko']=None
        self.assertEqual(a.detail_plan(items,[missing],NOW),
                         [{'isin':ISIN,'missingFields':['KO-Schwelle']}])
        missing=copy.deepcopy(p);missing['quote']['bid']=None
        self.assertEqual(a.detail_plan(items,[missing],NOW),
                         [{'isin':ISIN,'missingFields':['Geld']}])
        missing=copy.deepcopy(p);missing['quote']['bid']=12
        self.assertEqual(a.detail_plan(items,[missing],NOW),
                         [{'isin':ISIN,'missingFields':['Geld','Brief']}])
        missing=copy.deepcopy(p);missing['quote']['bidAt']='2020-01-01T00:00:00Z'
        self.assertEqual(a.detail_plan(items,[missing],NOW),
                         [{'isin':ISIN,'missingFields':['Anzeigezeit']}])
        missing=copy.deepcopy(p);missing['quote']['quoteAt']=datetime.fromtimestamp(NOW-10,timezone.utc).isoformat()
        self.assertEqual(a.detail_plan(items,[missing],NOW),[])
        self.assertEqual(a.detail_plan(items,[p],NOW+14*3600+1),
                         [{'isin':ISIN,'missingFields':['Anzeigezeit']}])
        self.assertTrue(all(set(x['missingFields'])<=set(a.DETAIL_FIELDS)
                        for x in a.detail_plan(items,[{}],NOW)))

    def test_detail_rejection_logs_fixed_code_without_payload_or_raw_error(self):
        import android_remote as remote
        import io
        from contextlib import redirect_stdout
        for error, expected in [
                (ValueError('Ungültiger Fehlereintrag'), 'DETAIL_EVENT'),
                (ValueError('Details outside imported list'), 'DETAIL_LIST_MISMATCH'),
                (ValueError('private-screen-token'), 'DETAIL_VALIDATION_OTHER')]:
            output=io.StringIO()
            with patch.object(a,'handle',side_effect=error), redirect_stdout(output):
                with self.assertRaises(ValueError):
                    remote.handle(None, {'action':'list-details','token':'private-token'})
            self.assertEqual(output.getvalue().strip(), 'BOB_ANDROID_DETAIL_REJECT code='+expected)
            self.assertNotIn('private', output.getvalue())
        with patch.object(a,'handle',side_effect=PermissionError('private-token')):
            with self.assertRaises(PermissionError):
                remote.handle(None, {'action':'list-details'})

    def test_invalid_detail_event_only_reads_device_credential(self):
        class CredentialOnly:
            def execute(self, sql, params):
                if not sql.startswith('SELECT token_hash FROM bob_android_diagnostic_devices'):
                    raise AssertionError('unexpected database read: ' + sql)
                return self

            def fetchone(self):
                return ('paired-device',)

        for bad_fields in ({'isin': 'outside-list'}, {'code': 'UNKNOWN'}, {'attempt': True}):
            with self.subTest(bad_fields=bad_fields):
                details = run()
                details['events'] = [dict({'isin': ISIN, 'code': 'READ_TIMEOUT', 'attempt': 1}, **bad_fields)]
                payload = {'action': 'list-details', 'token': 'a' * 64,
                           'value': {'batchId': 'b' * 32, 'run': details}}
                with self.assertRaisesRegex(ValueError, 'Ungültiger Fehlereintrag'):
                    a.handle(CredentialOnly(), payload, NOW)

    def test_details_require_device_credential(self):
        h=Handler({},auth=True)
        http.route(h,'POST','/api/android-list/details',lambda *_:self.fail('cookie cannot upload'))
        self.assertEqual(h.code,401)
        sent=[];h=Handler({},headers={'Authorization':'Bearer '+'a'*64})
        http.route(h,'POST','/api/android-list/details',lambda p,remote=False:sent.append((p,remote)) or {'ok':True})
        self.assertEqual(sent[0][0]['action'],'list-details');self.assertTrue(sent[0][1])

    def test_fail_closed_return_report_from_imported_list_is_accepted_read_only(self):
        class Db(MemoryDb):
            def execute(self,sql,params=()):
                if sql.startswith('DELETE FROM bob_android_list_images'):return self
                if sql.startswith('SELECT token_hash FROM'):self.result=('device',);return self
                if sql.startswith('SELECT import_receipt, parsed_items'):
                    self.result=({'stage':'synced'},[{'isin':ISIN}],'2026-10-28T10:00:00Z')
                    return self
                return super().execute(sql,params)
        payload=run()
        payload['listSource']='degiro-gold-search'
        payload['appVersionCode']=10429
        payload['events']=[dict(isin=ISIN,attempt=2,
            code='RETURN_NOT_CONFIRMED',at=datetime.fromtimestamp(NOW,timezone.utc).isoformat())]
        db=Db()
        original=__import__('android_observations').prepare
        with patch('android_observations.prepare',
                   side_effect=lambda r,f,**kw:original(r,f,datetime.fromtimestamp(NOW,timezone.utc),**kw)):
            saved=a.handle(db,{'action':'list-details','token':'a'*64,
                               'value':{'batchId':'b'*32,'run':payload}},NOW)
        self.assertTrue(saved['saved'])
        self.assertFalse(saved['tradeApproved'])
        self.assertEqual(len(db.rows),1)
        stored=next(iter(db.rows.values()))
        self.assertEqual(stored['originalList'],{'batchId':'b'*32,
            'uploadedAt':'2026-10-28T10:00:00+00:00'})
        self.assertEqual(stored['listUploadedAt'],payload['listUploadedAt'])
        run_saved=next(iter(db.rows.values()))
        self.assertEqual(run_saved['events'][0]['code'],'RETURN_NOT_CONFIRMED')
        self.assertFalse(run_saved['verified'])
        self.assertFalse(run_saved['tradeApproved'])

    def test_owned_list_only_idempotent_saved_run_and_no_live_session_required(self):
        class Db(MemoryDb):
            owned=True
            def execute(self,sql,params=()):
                if sql.startswith('DELETE FROM bob_android_list_images'):return self
                if sql.startswith('SELECT token_hash FROM'):self.result=('device',);return self
                if sql.startswith('SELECT import_receipt, parsed_items'):
                    self.result=({'stage':'synced'},[{'isin':ISIN}],'2026-10-28T10:00:00Z') if self.owned else None
                    return self
                return super().execute(sql,params)
        db=Db();payload={'action':'list-details','token':'a'*64,'value':{'batchId':'b'*32,'run':run()}}
        # The Android result-tap event used to reject the whole saved run with HTTP 400.
        payload['value']['run']['events'].insert(0,dict(isin=ISIN,attempt=1,code='RESULT_TAP_SENT',at=datetime.fromtimestamp(NOW,timezone.utc).isoformat()))
        original=__import__('android_observations').prepare
        with patch('android_observations.prepare',side_effect=lambda r,f,**kw:original(r,f,datetime.fromtimestamp(NOW,timezone.utc),**kw)):
            answer=a.handle(db,payload,NOW)
            self.assertTrue(answer['saved']);self.assertFalse(answer['verified'])
            self.assertTrue(a.handle(db,payload,NOW)['duplicate'])
            db.owned=False
            with self.assertRaises(PermissionError):a.handle(db,payload,NOW)
            db.owned=True
            payload['value']['run']['isins']=['DE000FG77MY4']
            with self.assertRaises(ValueError):a.handle(db,payload,NOW)
        self.assertFalse(any('UPDATE bob_paper' in s for s in db.sql))

if __name__=='__main__':unittest.main()
