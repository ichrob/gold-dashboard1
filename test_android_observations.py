import copy
import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import android_observations as a

NOW=datetime(2026,10,28,11,tzinfo=timezone.utc)
ISIN='DE000FD0S0G4'
DRAFT='\n'.join(['BOB APP-LESEENTWURF – NICHT VERIFIZIERT',f'ISIN: {ISIN}','Quelle: DEGIRO-App','Erfasst: 2026-10-28T10:59:00Z','Währung (Anzeige ungeprüft): EUR','Geld (Anzeige ungeprüft): 13,06','Brief (Anzeige ungeprüft): 13,07','Hinweis (Anzeige ungeprüft): Keine Aussage zur Handelbarkeit','Kein automatischer Handelsnachweis, keine Freigabe, keine Order.'])
def run():
    return dict(batchId='a'*32,revision=5,listUploadedAt=NOW.isoformat(),isins=[ISIN],results=[dict(isin=ISIN,attempts=2,draft=DRAFT,code='COMPLETE')],events=[dict(isin=ISIN,attempt=2,code='PARTIAL',at=NOW.isoformat())])

class MemoryDb:
    def __init__(self): self.rows={};self.sql=[];self.result=None
    def execute(self,sql,params=()):
        self.sql.append(sql)
        if 'SELECT payload FROM bob_android_read_runs WHERE' in sql:self.result=(self.rows[params[0]],) if params[0] in self.rows else None
        elif 'SELECT payload FROM bob_paper_products' in sql:self.result=({'products':[{'isin':ISIN}]},)
        elif sql.startswith('SELECT state FROM bob_android_remote'):self.result=None
        elif 'INSERT INTO bob_android_read_runs' in sql:self.rows.setdefault(params[0],json.loads(params[1]))
        else: raise AssertionError(sql)
        return self
    def fetchone(self):return self.result

class AndroidObservations(unittest.TestCase):
    def test_draft_field_delimiters_are_exact_and_bounded(self):
        accepted = a.parse_draft(DRAFT + '\nHandelsplatz (Anzeige ungeprüft): SIX Swiss Exchange', ISIN, NOW)
        self.assertEqual(accepted['fields']['Handelsplatz'], 'SIX Swiss Exchange')
        self.assertFalse(accepted['executable'])
        for line in ('Geld (Anzeige ungeprüft): ',
                     'Geld (Anzeige ungeprüft): 1 (Anzeige ungeprüft): 2',
                     'Geld (Anzeige ungeprüft): 1 (Anzeige ungeprüft): ',
                     'Währung (Anzeige ungeprüft): EUR',
                     'Geld (Anzeige ungeprüft): ' + '1' * 61,
                     'A' * 7000 + ' (Anzeige ungeprüft): 1',
                     'Geld (Anzeige ungeprüft): 1\x00'):
            with self.subTest(line=line[:80]), self.assertRaises(ValueError):
                a.parse_draft(DRAFT + '\n' + line, ISIN, NOW)

    def test_product_header_change_and_last_price_survive_transfer(self):
        raw = DRAFT + '\nProduktkopf (Anzeige ungeprüft): CHF 11,31 −0,10 (−0,88%)\nTagesänderung (%) (Anzeige ungeprüft): -0,88\nZuletzt (Anzeige ungeprüft): 11,31'
        fields = a.parse_draft(raw, ISIN, NOW)['fields']
        self.assertEqual(fields['Produktkopf'], 'CHF 11,31 −0,10 (−0,88%)')
        self.assertEqual(fields['Tagesänderung (%)'], '-0,88')
        self.assertEqual(fields['Zuletzt'], '11,31')
        with self.assertRaises(ValueError):
            a.parse_draft(raw.replace('−0,88%', 'unbekannt'), ISIN, NOW)

    def test_owned_list_preserves_labelled_terms_when_quotes_are_missing(self):
        payload=run()
        payload['results'][0]['draft']=DRAFT.replace('Geld (Anzeige ungeprüft): 13,06','Bv (Anzeige ungeprüft): 0,1').replace(
            'Brief (Anzeige ungeprüft): 13,07',"Kursstatus (Anzeige ungeprüft): Ansicht zeigt 'No data available'; kein beschriftetes Geld/Brief-Paar sichtbar")
        with self.assertRaises(ValueError):
            a.prepare(payload,{},NOW)
        item=a.prepare(payload,{},NOW,owned_list=True)['results'][0]
        self.assertEqual(item['code'],'PARTIAL')
        self.assertIn('Brief',item['observation']['missingFields'])
        self.assertFalse(item['observation']['executable'])

    def test_latest_run_reader_materializes_keys_before_payload(self):
        sql=a._LATEST_RUNS_50_SQL
        self.assertIn('WITH latest_run_keys AS MATERIALIZED',sql)
        key_page=sql.split(')\nSELECT runs.payload',1)[0]
        self.assertNotIn('payload',key_page)
        self.assertIn('LIMIT 50',key_page)
        self.assertIn('JOIN bob_android_read_runs AS runs USING(batch_id)',sql)
        self.assertNotIn('SELECT *',sql.upper())
        self.assertIn('LIMIT 20',a._LATEST_RUNS_20_SQL)
        with self.assertRaises(ValueError):a._latest_runs_sql(500)

    def test_explicit_source_absence_keeps_missing_fields_and_no_approval(self):
        payload=run()
        raw=DRAFT.replace('Geld (Anzeige ungeprüft): 13,06', 'Zuletzt (Anzeige ungeprüft): 4,98').replace(
            'Brief (Anzeige ungeprüft): 13,07', 'Kursstatus (Anzeige ungeprüft): Geld/Brief nicht angezeigt')
        payload['results'][0]['draft']=raw
        result=a.prepare(payload,{},NOW)['results'][0]
        self.assertEqual(result['code'],'QUOTES_UNAVAILABLE')
        self.assertTrue({'Geld','Brief','Anzeigezeit','Hebel'} <= set(result['observation']['missingFields']))
        self.assertFalse(result['observation']['tradeApproved'])
        self.assertFalse(result['observation']['executable'])
        self.assertIsNone(result['observation']['sourceTime'])
        for extra in ('Geld (Anzeige ungeprüft): 4,97', 'Brief (Anzeige ungeprüft): 4,99'):
            payload['results'][0]['draft']=raw+'\n'+extra
            with self.assertRaises(ValueError):a.prepare(payload,{},NOW)
        payload['results'][0].update(draft='',code='QUOTES_UNAVAILABLE')
        with self.assertRaises(ValueError):a.prepare(payload,{},NOW)

    def test_gold_discovery_is_saved_as_unverified_candidates(self):
        payload=run();payload['listSource']='degiro-gold-search'
        saved=a.prepare(payload,{},NOW)
        self.assertEqual(saved['listSource'],'degiro-gold-search')
        self.assertFalse(saved['results'][0]['matchedCurrentList'])
        self.assertFalse(saved['tradeApproved'])
        self.assertFalse(saved['results'][0]['observation']['verified'])
        self.assertEqual(a.prepare(run(),{},NOW)['listSource'],'bob-saved-list')
        payload['listSource']='broker-approved'
        with self.assertRaises(ValueError):a.prepare(payload,{},NOW)
    def test_app_version_is_optional_bounded_and_survives_private_status(self):
        self.assertIsNone(a.prepare(run(),{},NOW)['appVersionCode'])
        payload=run();payload['appVersionCode']=10210
        saved=a.prepare(payload,{},NOW)
        class StatusDb:
            def execute(self,*args):return self
            def fetchall(self):return [(saved,)]
        self.assertEqual(a.status(StatusDb())['runs'][0]['appVersionCode'],10210)
        for bad in [True,0,-1,2100000001,'10210',{}]:
            payload['appVersionCode']=bad
            with self.subTest(bad=bad),self.assertRaises(ValueError):a.prepare(payload,{},NOW)
    def test_protection_causes_roundtrip_without_screen_text(self):
        for code in ('PROTECTED_PASSWORD','PROTECTED_LOGIN','PROTECTED_ORDER','PROTECTED_ORDER_CONFIRM','PROTECTED_ORDER_TYPE','PROTECTED_ORDER_PRICE','PROTECTED_ORDER_QUANTITY','PROTECTED_SENSITIVE_INPUT','PROTECTED_SENSITIVE_CONTENT','UNRECOGNIZED_INPUT'):
            payload=run();payload['results']=[];payload['events'][0]['code']=code
            payload['events'][0]['screenText']='must not be retained'
            saved=a.prepare(payload,{},NOW)
            class StatusDb:
                def execute(self,*args):return self
                def fetchall(self):return [(saved,)]
            status=a.status(StatusDb())
            self.assertEqual(status['runs'][0]['events'][0]['code'],code)
            self.assertNotIn('must not be retained',json.dumps(saved))
            self.assertNotIn('screenText',json.dumps(status))
    def test_navigation_events_preserve_drafts_but_do_not_approve_them(self):
        for code in ('RESULT_TAP_SENT','RESULT_TAP_REJECTED','LIST_RESTORE_LIMIT','SESSION_EXPIRED'):
            payload=run();payload['events'][0]['code']=code
            saved=a.prepare(payload,{},NOW)
            self.assertEqual(saved['results'][0]['observation']['raw'],DRAFT)
            self.assertEqual(saved['results'][0]['code'],'PARTIAL')
            self.assertFalse(saved['tradeApproved'])
        payload=run();payload['events'][0]['code']='UNTRUSTED_EVENT'
        with self.assertRaises(ValueError):a.prepare(payload,{},NOW)
        payload=run();payload['events'][0]['code']='RESULT_TAP_SENT'
        payload['results'][0]['draft']=DRAFT.replace('13,06','99,99')
        with self.assertRaises(ValueError):a.prepare(payload,{},NOW)

    def test_fail_closed_return_does_not_reject_saved_prior_observations(self):
        # PR #1230 sends this fixed stop reason after failed/unsafe BACK.
        # Save earlier readable results, never convert the stop into an approval.
        payload=run()
        payload['listSource']='degiro-gold-search'
        payload['appVersionCode']=10429
        payload['events'].append(dict(isin=ISIN,attempt=2,
                                      code='RETURN_NOT_CONFIRMED',at=NOW.isoformat()))
        saved=a.prepare(payload,{'products':[{'isin':ISIN}]},NOW)
        self.assertEqual(saved['events'][-1]['code'],'RETURN_NOT_CONFIRMED')
        self.assertEqual(saved['results'][0]['code'],'PARTIAL')
        self.assertFalse(saved['tradeApproved'])
        self.assertFalse(saved['results'][0]['observation']['verified'])
        # A product may have no draft when the return verification aborts.
        payload['results']=[dict(isin=ISIN,attempts=2,draft='',
                                 code='RETURN_NOT_CONFIRMED')]
        stopped=a.prepare(payload,{},NOW)
        self.assertEqual(stopped['results'][0]['code'],'RETURN_NOT_CONFIRMED')
        self.assertIsNone(stopped['results'][0]['observation'])
        self.assertFalse(stopped['tradeApproved'])
        payload['events'][-1]['code']='UNSAFE_UNRECOGNIZED_ACTION'
        with self.assertRaises(ValueError):a.prepare(payload,{},NOW)

    def test_missing_only_plan_is_kept_as_unverified_reader_metadata(self):
        payload=run()
        payload['requestedFields']={ISIN:['Geld']}
        result=a.prepare(payload,{'products':[{'isin':ISIN}]},NOW)
        entry=result['results'][0]
        self.assertEqual(entry['code'],'COMPLETE')
        self.assertEqual(entry['requestedFields'],['Geld'])
        self.assertEqual(entry['observation']['missingFields'],[])
        self.assertFalse(entry['observation']['verified'])
        self.assertFalse(result['tradeApproved'])
        self.assertIsNone(entry['observation']['sourceTime'])
        payload['requestedFields']={ISIN:['KO-Schwelle']}
        entry=a.prepare(payload,{},NOW)['results'][0]
        self.assertEqual(entry['code'],'PARTIAL')
        self.assertEqual(entry['observation']['missingFields'],['KO-Schwelle'])
        for invalid in [{ISIN:[]},{ISIN:['Geld','Geld']},{ISIN:['Order platzieren']},
                        {'DE000FG77MY4':['Geld']},{ISIN:'Geld'}]:
            payload['requestedFields']=invalid
            with self.assertRaises(ValueError):
                a.prepare(payload,{},NOW)
        payload['requestedFields']={ISIN:['Geld']}
        entry=a.prepare(payload,{},NOW)['results'][0]
        self.assertEqual(entry['observation']['raw'],DRAFT)

    def test_missing_terms_can_be_recorded_without_displayed_quotes_only_by_plan(self):
        draft='\n'.join(['BOB APP-LESEENTWURF – NICHT VERIFIZIERT',
            f'ISIN: {ISIN}', 'Quelle: DEGIRO-App',
            'Erfasst: 2026-10-28T10:59:00Z',
            'Währung (Anzeige ungeprüft): EUR',
            'KO-Schwelle (Anzeige ungeprüft): 3942',
            'Hinweis (Anzeige ungeprüft): Keine Aussage zur Handelbarkeit',
            'Kein automatischer Handelsnachweis, keine Freigabe, keine Order.'])
        with self.assertRaises(ValueError):
            a.parse_draft(draft,ISIN,NOW)
        observation=a.parse_draft(draft,ISIN,NOW,['KO-Schwelle'])
        self.assertFalse(observation['verified'])
        self.assertFalse(observation['executable'])
        self.assertIsNone(observation['sourceTime'])
        payload=run()
        payload['requestedFields']={ISIN:['KO-Schwelle']}
        payload['results'][0]['draft']=draft
        saved=a.prepare(payload,{},NOW)
        assert saved['results'][0]['code']=='COMPLETE'
        assert saved['results'][0]['observation']['missingFields']==[]
        assert not saved['tradeApproved']
        payload['requestedFields']={ISIN:['Geld']}
        with self.assertRaises(ValueError):
            a.prepare(payload,{},NOW)
        payload['requestedFields']={ISIN:['KO-Schwelle']}
        payload['results'][0]['draft']=draft.replace('KO-Schwelle','Orderart')
        with self.assertRaises(ValueError):
            a.prepare(payload,{},NOW)

    def test_unpriced_requested_leverage_is_preserved_without_quote_or_currency_proof(self):
        draft='\n'.join(['BOB APP-LESEENTWURF – NICHT VERIFIZIERT',
            f'ISIN: {ISIN}', 'Quelle: DEGIRO-App',
            'Erfasst: 2026-10-28T10:59:00Z',
            'Produktwährung nicht nachgewiesen; nur ausdrücklich beschriftete Produktparameter, keine Kurse.',
            'Hebel (Anzeige ungeprüft): 17,45',
            'Hinweis (Anzeige ungeprüft): Keine Aussage zur Handelbarkeit',
            'Kein automatischer Handelsnachweis, keine Freigabe, keine Order.'])
        saved=a.parse_draft(draft,ISIN,NOW,['Hebel'])
        self.assertFalse(saved['currencyVerified'])
        self.assertFalse(saved['tradeApproved'])
        self.assertEqual(saved['fields']['Hebel'],'17,45')
        self.assertNotIn('Währung',saved['fields'])
        for bad in (None,['Geld'],['Geld','Brief'],['Währung']):
            if bad is None:
                with self.assertRaises(ValueError):a.parse_draft(draft,ISIN,NOW)
                continue
            with self.assertRaises(ValueError):
                a.parse_draft(draft,ISIN,NOW,bad)
        with self.assertRaises(ValueError):
            a.parse_draft(draft+'\nWährung (Anzeige ungeprüft): EUR',ISIN,NOW,['Hebel'])
        with self.assertRaises(ValueError):
            a.parse_draft(draft.replace('Hebel (','Geld ('),ISIN,NOW,['Hebel'])

    def test_streamed_and_targeted_reads_merge_without_late_revision_rollback(self):
        import copy
        first=a.prepare({**run(),'listSource':'degiro-gold-search',
                         'listUploadedAt':'2026-10-28T11:00:30Z'}, {}, NOW)
        first['receivedAt']=NOW.isoformat()
        other=copy.deepcopy(first)
        other['isins']=['DE000FE2JJ20']
        other['results'][0]['isin']='DE000FE2JJ20'
        other['results'][0]['observation']['isin']='DE000FE2JJ20'
        newer=copy.deepcopy(first)
        newer['results'][0]['observation']['observedAt']='2026-10-28T11:59:30+00:00'
        newer['results'][0]['observation']['fields']['Geld']='14,00'
        class DB:
            def execute(self,sql):return self
            def fetchall(self):return [(first,),(other,),(newer,)]
        result=a.research_summary(DB(),'2026-10-28T11:00:00Z',[ISIN,'DE000FE2JJ20'],NOW)
        self.assertEqual(set(result),{ISIN,'DE000FE2JJ20'})
        self.assertEqual(result[ISIN]['fields']['Geld'],'14,00')

    def test_historical_sg_extreme_spread_is_display_warning_not_issuer_status(self):
        payload={**run(),'listSource':'degiro-gold-search',
                 'listUploadedAt':'2026-10-28T11:00:30Z'}
        saved=a.prepare(payload,{},NOW)
        saved['receivedAt']=NOW.isoformat()
        original_observation=saved['results'][0]['observation']
        original_observation['fields'].update(
            Geld='0,62',Brief='3,49',Anzeigezeit='20/11/2026 19:28')
        original=copy.deepcopy(saved)
        class Db:
            def execute(self,sql):
                assert 'bob_android_read_runs' in sql
                return self
            def fetchall(self):return [(saved,)]
        report=a.research_summary(Db(),'2026-10-28T11:00:00Z',[ISIN],NOW)
        q=report[ISIN]['quoteQuality']
        self.assertEqual(q['code'],'EXTREME_DISPLAY_SPREAD')
        self.assertEqual(q['percentOfBid'],462.9)
        self.assertFalse(q['knockoutVerified'])
        self.assertFalse(q['tradeApproved'])
        self.assertFalse(report[ISIN]['verified'])
        self.assertIsNone(report[ISIN]['sourceTime'])
        self.assertEqual(report[ISIN]['fields']['Geld'],'0,62')
        self.assertEqual(report[ISIN]['fields']['Brief'],'3,49')
        self.assertEqual(saved,original)
        # No warning for a regular pair or an incomplete quote.
        original_observation['fields']['Brief']='0,63'
        report=a.research_summary(Db(),'2026-10-28T11:00:00Z',[ISIN],NOW)
        self.assertIsNone(report[ISIN]['quoteQuality'])
        original_observation['fields'].pop('Brief')
        report=a.research_summary(Db(),'2026-10-28T11:00:00Z',[ISIN],NOW)
        self.assertIsNone(report[ISIN]['quoteQuality'])

    def test_research_summary_is_generation_matched_and_never_promotes_market_data(self):
        run_data=a.prepare({**run(),'listSource':'degiro-gold-search',
                            'listUploadedAt': '2026-10-28T11:00:30Z'}, {}, NOW)
        run_data['receivedAt']=NOW.isoformat()
        run_data['results'][0]['observation']['fields']['Handelsplatz']='Test venue'
        run_data['results'][0]['observation']['fields']['Anzeigezeit']='28/10/2026 12:59'
        class ReadDb:
            def execute(self,sql):
                assert 'bob_android_read_runs' in sql
                return self
            def fetchall(self): return [(run_data,)]
        matches=a.research_summary(ReadDb(),'2026-10-28T11:00:00Z',[ISIN],NOW)
        self.assertEqual(matches[ISIN]['code'],'PARTIAL')
        self.assertEqual(matches[ISIN]['fields']['Geld'],'13,06')
        self.assertEqual(matches[ISIN]['fields']['Handelsplatz'],'Test venue')
        self.assertEqual(matches[ISIN]['fields']['Hinweis'],'Keine Aussage zur Handelbarkeit')
        self.assertTrue(matches[ISIN]['researchOnly'])
        self.assertFalse(matches[ISIN]['verified'])
        self.assertFalse(matches[ISIN]['tradeApproved'])
        self.assertIsNone(matches[ISIN]['sourceTime'])
        self.assertIsNone(matches[ISIN]['displayTimezone'])
        self.assertEqual(matches[ISIN]['displayTimePrecision'],'minute')
        self.assertEqual(matches[ISIN]['receivedAt'],NOW.isoformat())
        self.assertEqual(a.research_summary(ReadDb(),'2026-10-28T10:00:00Z',[ISIN],NOW),{})
        self.assertEqual(a.research_summary(ReadDb(),'2026-10-28T11:00:00Z',
                                            ['DE000FE2JJ20'],NOW),{})
        self.assertEqual(a.research_summary(ReadDb(),'2026-10-28T11:00:00Z',
                                            [ISIN],NOW.replace(day=30)),{})

    def test_failed_refresh_keeps_old_values_but_exposes_latest_receipt(self):
        old=a.prepare({**run(),'listSource':'degiro-gold-search'}, {}, NOW)
        failed=copy.deepcopy(old)
        failed['revision']+=1
        failed['receivedAt']='2026-10-28T11:01:00+00:00'
        failed['results'][0].update(code='READ_TIMEOUT',observation=None)
        originals=copy.deepcopy([old,failed])
        class Db:
            def execute(self,sql):
                assert sql.startswith(('SELECT','WITH'))
                return self
            def fetchall(self):return [(x,) for x in ordered]
        for ordered in ([failed,old],[old,failed]):
            shown=a.research_summary(Db(),old['listUploadedAt'],[ISIN],NOW.replace(minute=2))[ISIN]
            self.assertEqual(shown['fields']['Geld'],'13,06')
            self.assertEqual(shown['observedAt'],old['results'][0]['observation']['observedAt'])
            self.assertEqual(shown['latestReadReceipt']['code'],'READ_TIMEOUT')
            self.assertEqual(shown['latestReadReceipt']['receivedAt'],failed['receivedAt'])
            self.assertFalse(shown['latestReadReceipt']['hasObservation'])
            self.assertIsNone(shown['sourceTime'])
            self.assertFalse(shown['tradeApproved'])
        self.assertEqual([old,failed],originals)

    def test_server_binding_allows_later_read_but_not_other_generation(self):
        data=a.prepare({**run(),'listSource':'degiro-gold-search'}, {}, NOW)
        class Db:
            def execute(self,sql):return self
            def fetchall(self):return [(data,)]
        generation='2026-10-28T10:00:00Z'
        self.assertEqual(a.research_summary(Db(),generation,[ISIN],NOW),{})
        data['originalList']={'batchId':'b'*32,'uploadedAt':generation}
        shown=a.research_summary(Db(),generation,[ISIN],NOW)[ISIN]
        self.assertEqual(shown['fields']['Geld'],'13,06')
        self.assertFalse(shown['tradeApproved'])
        self.assertIsNone(shown['sourceTime'])
        self.assertEqual(a.research_summary(Db(),'2026-10-28T11:00:00Z',[ISIN],NOW),{})
        data['originalList']['uploadedAt']='invalid'
        self.assertEqual(a.research_summary(Db(),generation,[ISIN],NOW),{})
        # A handset cannot forge the trusted field via the ordinary endpoint.
        forged=run();forged['originalList']={'batchId':'b'*32,'uploadedAt':generation}
        self.assertNotIn('originalList',a.prepare(forged,{},NOW))

    def test_partial_is_recomputed_and_cannot_be_promoted(self):
        r=a.prepare(run(),{'products':[{'isin':ISIN}]},NOW)
        self.assertEqual(r['results'][0]['code'],'PARTIAL')
        obs=r['results'][0]['observation']
        self.assertIn('Hebel',obs['missingFields'])
        self.assertFalse(obs['verified']);self.assertFalse(obs['tradeApproved']);self.assertFalse(obs['executable']);self.assertIsNone(obs['sourceTime'])
        self.assertTrue(r['results'][0]['matchedCurrentList'])
        self.assertFalse(a.prepare(run(),{},NOW)['results'][0]['matchedCurrentList'])
    def test_bad_product_time_unknown_field_and_crossed_quotes_rejected(self):
        for draft in [DRAFT.replace(ISIN,'DE000FG77MY4'),DRAFT+'\nPassword: secret',DRAFT.replace('13,06','14,06'),DRAFT.replace('10:59:00Z','10:59:00'),DRAFT.replace('2026-10-28T10','2026-10-29T10')]:
            with self.subTest(draft=draft),self.assertRaises(ValueError):a.parse_draft(draft,ISIN,NOW)
    def test_late_delivery_preserves_historical_evidence_without_freshness(self):
        old=DRAFT.replace('2026-10-28T10','2026-10-20T10')
        observation=a.parse_draft(old,ISIN,NOW)
        self.assertTrue(observation['staleAtReceipt'])
        self.assertFalse(observation['executable'])
        self.assertIsNone(observation['sourceTime'])
    def test_duplicate_ids_results_and_bad_events_rejected(self):
        for key,value in [('isins',[ISIN,ISIN]),('results',run()['results']*2),('events',[{'code':'unknown'}]),('revision',True)]:
            r=run();r[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):a.prepare(r,{},NOW)
    def test_idempotence_and_resume_versions_keep_both_results(self):
        db=MemoryDb();original=a.prepare
        with patch.object(a,'prepare',side_effect=lambda p,f,**kw:original(p,f,NOW,**kw)):
            payload={'action':'save','run':run()}
            first=a.handle(db,payload);self.assertTrue(first['saved']);self.assertEqual(first['revision'],5)
            self.assertTrue(a.handle(db,payload)['duplicate']);self.assertEqual(len(db.rows),1)
            changed=copy.deepcopy(payload);changed['run']['results'][0]['attempts']=1
            with self.assertRaises(ValueError):a.handle(db,changed)
            changed['run']['revision']=6
            a.handle(db,changed);self.assertEqual(len(db.rows),2)
        self.assertFalse(any('UPDATE bob_paper' in s or 'INSERT INTO bob_paper' in s for s in db.sql))
    def test_invalid_shape_does_not_crash(self):
        for value in [[],{'action':'save','run':[]},{'action':'save','run':{'batchId':[]}}]:
            with self.assertRaises(ValueError):a.handle(MemoryDb(),value)

if __name__=='__main__':unittest.main()

class AndroidObservationDatabase(unittest.TestCase):
    def test_postgres_roundtrip_and_read_only_diagnosis(self):
        import os
        url=os.environ.get('BOB_TEST_DATABASE_URL')
        if not url:self.skipTest('CI PostgreSQL not configured')
        import psycopg
        import uuid
        with psycopg.connect(url) as conn:
            try:
                schema='android_reader_'+uuid.uuid4().hex
                conn.execute('CREATE SCHEMA '+schema)
                conn.execute('SET LOCAL search_path TO '+schema)
                a.init(conn)
                conn.execute('CREATE TABLE bob_paper_products(id INT PRIMARY KEY,payload JSONB)')
                conn.execute('INSERT INTO bob_paper_products VALUES(1,%s::jsonb)',(json.dumps({'products':[{'isin':ISIN}]}),))
                original=a.prepare
                with patch.object(a,'prepare',side_effect=lambda p,f,**kw:original(p,f,NOW,**kw)):
                    a.handle(conn,{'action':'save','run':run()})
                    self.assertTrue(a.handle(conn,{'action':'save','run':run()})['duplicate'])
                self.assertEqual(len(a.handle(conn,{'action':'read'})['runs']),1)
                status=a.status(conn)
                self.assertEqual(status['runs'][0]['results'][0]['code'],'PARTIAL')
                self.assertNotIn('13,06',json.dumps(status))
                self.assertEqual(conn.execute('SELECT payload FROM bob_paper_products').fetchone()[0],{'products':[{'isin':ISIN}]})
            finally:conn.rollback()
