import base64,copy,struct,unittest
from datetime import datetime,timezone
import android_list as images
import android_telemetry_http as http
from test_android_telemetry import Handler
NOW=2000000000

def batch():
    def png(suffix):return base64.b64encode(b'\x89PNG\r\n\x1a\n'+b'\0\0\0\rIHDR'+struct.pack('>II',709,1200)+b'\x08\x02\0\0\0'+suffix).decode()
    return {'batchId':'a'*32,'sessionId':'b'*32,'images':[{'at':datetime.fromtimestamp(NOW-10+i,timezone.utc).isoformat(),'png':png(bytes([i])*8)} for i in range(2)]}
class ListTests(unittest.TestCase):
    def test_block_summary_matches_full_decode_and_rejects_trailing_data(self):
        import hashlib
        for size in (0, 1, 49151, 49152, 49153, 110003):
            raw = bytes(i % 251 for i in range(size))
            encoded = base64.b64encode(raw).decode()
            self.assertEqual(images._png_summary(encoded),
                             (raw[:24], size, hashlib.sha256(raw).digest()))
        padded = base64.b64encode(b"x"*49151).decode()
        with self.assertRaises(ValueError):
            images._png_summary(padded + "AAAA")

    def test_status_exposes_recognition_counts_without_image_contents(self):
        from unittest.mock import MagicMock
        conn=MagicMock()
        table=MagicMock();table.fetchone.return_value=('bob_android_list_images',)
        recent=MagicMock();recent.fetchall.return_value=[(
            'a'*32,datetime.fromtimestamp(NOW,timezone.utc),
            {'stage':'waiting-memory','count':0},0,None)]
        fallback=MagicMock();fallback.fetchall.return_value=[('a'*32,3,1,1)]
        conn.execute.side_effect=[table,recent,fallback]
        report=images.status(conn)[0]
        self.assertEqual(report['recognitionAttachments'],{
            'appTextImages':1,'localOcrImages':1,'imageOnly':1})
        self.assertEqual(report['import']['stage'],'waiting-memory')
        self.assertNotIn('payload',report)
        self.assertNotIn('images',report)
        sql=conn.execute.call_args_list[2].args[0]
        self.assertEqual(conn.execute.call_args_list[2].args[1],(['a'*32],))
        self.assertEqual(sql.count("jsonb_array_elements(i.payload->'images')"),1)

    def test_status_uses_persisted_route_without_reading_large_image_payload(self):
        from unittest.mock import MagicMock
        conn=MagicMock()
        table=MagicMock();table.fetchone.return_value=('bob_android_list_images',)
        receipt={'stage':'synced','count':10,'recognitionRoute':{
            'appTextImages':3,'phoneMlKitImages':1,
            'serverOcrFallbackImages':0,'missingPhoneReadingImages':0,
            'rejectedPhoneReadingImages':0}}
        recent=MagicMock();recent.fetchall.return_value=[(
            'b'*32,datetime.fromtimestamp(NOW,timezone.utc),receipt,1,None)]
        conn.execute.side_effect=[table,recent]
        report=images.status(conn)[0]
        self.assertEqual(report['imageCount'],4)
        self.assertEqual(report['recognitionAttachments'],{
            'appTextImages':3,'localOcrImages':1,'imageOnly':0})
        self.assertEqual(conn.execute.call_count,2)
        self.assertNotIn('payload',conn.execute.call_args_list[1].args[0])

    def test_daily_list_reuse_requires_full_verified_evidence(self):
        ids=['DE000SQ02JQ6','DE000FG8NHQ3','DE000FB0CVV9','DE000FG0SGZ2',
             'DE000FG8K0P8','DE000FB0CVK2','DE000SX7PE82','DE000PJ8APE4',
             'DE000FA94U71','DE000FG4JXV7']
        complete=[{'isin':isin,'listRow':{}} for isin in ids]
        self.assertTrue(images.reusable_daily_items(complete))
        self.assertFalse(images.reusable_daily_items(complete[:9]))
        self.assertFalse(images.reusable_daily_items(complete+[complete[0]]))
        self.assertFalse(images.reusable_daily_items(complete[:9]+[complete[0]]))
        self.assertFalse(images.reusable_daily_items(complete[:9]+[
            {'isin':'not-an-isin','listRow':{}}]))
        self.assertFalse(images.reusable_daily_items(complete[:9]+[
            {'isin':ids[9]}]))

    def test_only_memory_related_ocr_failures_allow_previous_daily_details(self):
        self.assertTrue(images.deferred_ocr_memory_receipt(
            {'stage':'waiting-memory','count':0}))
        self.assertTrue(images.deferred_ocr_memory_receipt(
            {'stage':'read-failed','error':'MemoryError','count':0}))
        for receipt in (None, {}, {'stage':'reading'},
                {'stage':'synced','count':10},
                {'stage':'read-failed','error':'ListVerificationError'},
                {'stage':'read-failed','error':'InterruptedWorker'},
                {'stage':'read-failed','error':'OcrChildError'},
                {'stage':'read-failed','error':'MemoryErrorX'}):
            self.assertFalse(images.deferred_ocr_memory_receipt(receipt))

    def test_pending_ocr_is_not_relabelled_as_imported(self):
        import inspect
        code=inspect.getsource(images.handle)
        self.assertIn('deferred_ocr_memory_receipt(row[0])',code)
        self.assertIn('now-row[2].timestamp() <= 3*3600',code)
        self.assertIn("'existingListBatchId':reuse_batch",code)
        self.assertIn("'import':row[0]",code)
        self.assertIn("AT TIME ZONE 'Europe/Zurich'",code)

    def test_local_ocr_is_strictly_bounded_to_exact_product_rows(self):
        from product_quotes import valid_isin
        one='DE000SQ02JQ6'
        two='DE000FG8NHQ3'
        self.assertTrue(valid_isin(one) and valid_isin(two))
        rows=[
          'SG Gold Turbo Unlimited Mini Call BAR 2166 BP 2125.38 Bv 10 | '+one+' Societe Generale OTC EUR',
          'SG Gold Knock-Out Warrant Put BAR 4400 BP 4400 Bv 10 | '+two+' Societe Generale OTC CHF']
        value=batch()
        value['images'][0]['localOcr']={'expectedIsins':[one,two],'passes':[rows,rows]}
        self.assertEqual(images.validate(value,NOW),value)
        from copy import deepcopy
        for mutate in [
            lambda a:a['images'][0]['localOcr']['expectedIsins'].reverse(),
            lambda a:a['images'][0]['localOcr']['passes'][1].pop(),
            lambda a:a['images'][0]['localOcr']['passes'][0].__setitem__(0,rows[0]+' Kontostand'),
            lambda a:a['images'][0]['localOcr']['passes'][0].__setitem__(0,rows[0].replace(one,two)),
            lambda a:a['images'][0]['localOcr']['passes'][0].__setitem__(0,rows[0].replace('Societe Generale OTC EUR','')),
            lambda a:a['images'][0].update(appText={'before':['x'],'after':['x']})
        ]:
            altered=deepcopy(value);mutate(altered)
            with self.assertRaises((ValueError,TypeError)):
                images.validate(altered,NOW)

    def test_local_ocr_glyph_normalization_preserves_raw_and_valid_wrong_ids(self):
        one='DE000SQ02JQ6'; raw='DEOOOSQO2JQ6'; other='DE000FG8NHQ3'
        row='SG Gold Turbo Unlimited Mini Call BAR 2166 BP 2126.05 Bv 10 | '+raw+' Societe Generale OTC EUR'
        value=batch()
        value['images'][0]['localOcr']={'expectedIsins':[one],'passes':[[row],[row]]}
        self.assertEqual(images.validate(value,NOW),value)
        self.assertIn(raw,value['images'][0]['localOcr']['passes'][0][0])
        self.assertEqual(images.canonical_ocr_identity(raw.lower()),one)
        self.assertEqual(images.canonical_ocr_identity(other),other)
        self.assertIsNone(images.canonical_ocr_identity('DEOOOSQO2JQ5'))
        self.assertIsNone(images.canonical_ocr_identity('DEOOOPU8APE4'))
        for text in (row.replace(raw,other),row.replace(raw,'DEOOOSQO2JQ5'),
                     row.replace(raw,raw+' '+one)):
            bad=copy.deepcopy(value);bad['images'][0]['localOcr']['passes'][0][0]=text
            with self.assertRaises(ValueError):images.validate(bad,NOW)

    def test_text_capture_is_bounded_and_immutable(self):
        x=batch();x['images'][0]['appText']={'before':['product row'],'after':['product row']}
        self.assertEqual(images.validate(x,NOW),x)
        for text in ({'before':['a'],'after':['b']},{'before':['x'*801],'after':['x'*801]}, {'before':[],'after':[]}):
            x['images'][0]['appText']=text
            with self.assertRaises(ValueError):images.validate(x,NOW)

    def test_bounded_original_series(self):
        self.assertEqual(images.validate(batch(),NOW),batch())
        one=batch();one['images']=one['images'][:1]
        self.assertEqual(len(images.validate(one,NOW)['images']),1)
        four=batch()
        for i in (2,3):
            image=dict(four['images'][0]);image['png']=base64.b64encode(base64.b64decode(image['png'])+bytes([i])).decode()
            image['at']=four['images'][-1]['at'];four['images'].append(image)
        self.assertEqual(len(images.validate(four,NOW)['images']),4)
        for mutate in [lambda x:x['images'].clear(),lambda x:x['images'].extend(x['images']*2),lambda x:x['images'][1].update(png=x['images'][0]['png']),lambda x:x['images'][0].update(at='2020-01-01T00:00:00Z'),lambda x:x['images'][0].update(png='bad'),lambda x:x.update(sessionId='bad')]:
            x=batch();mutate(x)
            with self.assertRaises((ValueError,TypeError)):images.validate(x,NOW)
    def test_only_adjacent_fourth_footer_repeat_is_non_evidentiary(self):
        value=batch()
        third=copy.deepcopy(value['images'][1])
        third['at']=datetime.fromtimestamp(NOW-8,timezone.utc).isoformat()
        third['png']=base64.b64encode(base64.b64decode(third['png'])+b'3').decode()
        fourth=copy.deepcopy(third)
        fourth['at']=datetime.fromtimestamp(NOW-7,timezone.utc).isoformat()
        # Even a conflicting extra appText never authorizes more evidence.
        fourth['appText']={'before':['new tenth not proven'],
                           'after':['new tenth not proven']}
        value['images'] += [third,fourth]
        self.assertIs(images.validate(value,NOW),value)
        self.assertEqual(images.non_evidentiary_footer_indices(value['images']),{3})
        self.assertEqual(len(value['images']),4)
        phone = copy.deepcopy(value)
        del phone['images'][3]['appText']
        isin = 'DE000SQ02JQ6'
        row = 'SG Gold Turbo Unlimited Mini Call BAR 2166 BP 2125.38 Bv 10 | '+isin+' Societe Generale OTC EUR'
        phone['images'][3]['localOcr'] = {'expectedIsins':[isin], 'passes':[[row], [row]]}
        self.assertIs(images.validate(phone,NOW),phone)
        # Earlier duplicate screenshots and final copies of a NON-adjacent
        # image remain rejected, as do replayed/unchanged capture timestamps.
        for mutate in (
            lambda v:v['images'][3].update(png=v['images'][0]['png']),
            lambda v:v['images'][2].update(png=v['images'][1]['png']),
            lambda v:v['images'][3].update(at=v['images'][2]['at']),
            lambda v:v['images'][3].update(at='2020-01-01T00:00:00Z')
        ):
            bad=copy.deepcopy(value);mutate(bad)
            with self.assertRaises(ValueError):
                images.validate(bad,NOW)
        two=batch();two['images'][1]['png']=two['images'][0]['png']
        with self.assertRaisesRegex(ValueError,'Duplicate screenshots'):
            images.validate(two,NOW)

    def test_upload_rejection_codes_are_fixed_not_raw_error_text(self):
        self.assertEqual(images.rejection_code(ValueError('Duplicate screenshots')),
                         'DUPLICATE_IMAGE')
        self.assertEqual(images.rejection_code(ValueError('Invalid capture time')),
                         'CAPTURE_TIME')
        self.assertEqual(images.rejection_code(ValueError('Conflicting batch')),
                         'BATCH_CONFLICT')
        self.assertEqual(images.rejection_code(ValueError('private ISIN and password')),
                         'LIST_REJECTED')
        self.assertTrue(set((
            'DUPLICATE_IMAGE','CAPTURE_TIME','BATCH_CONFLICT','LIST_REJECTED'
        )).issubset(images.UPLOAD_ERROR_CODES))

    def test_server_upload_error_passes_only_allowlisted_technical_code(self):
        import io,json
        from urllib.error import HTTPError
        headers={'Authorization':'Bearer '+'a'*64}
        def rejected(code):
            def forward(*_args,**_kwargs):
                body=json.dumps({'errorCode':code,'error':'private account contents'}).encode()
                raise HTTPError('https://private.invalid/android-remote',400,
                                'bad request',None,io.BytesIO(body))
            return forward
        for remote_code,expected in (
            ('DUPLICATE_IMAGE','DUPLICATE_IMAGE'),
            ('CAPTURE_TIME','CAPTURE_TIME'),
            ('private account contents','LIST_REJECTED')):
            h=Handler(batch(),headers=headers)
            http.route(h,'POST','/api/android-list/upload',rejected(remote_code))
            self.assertEqual(h.code,400)
            self.assertEqual(json.loads(h.wfile.getvalue())['errorCode'],expected)
            self.assertNotIn(b'private account contents',h.wfile.getvalue())
        # A malformed request never leaks raw data and never reaches backend.
        h=Handler(batch(),headers={'Authorization':'Bearer '+'a'*64,
                                  'Content-Type':'application/octet-stream'})
        http.route(h,'POST','/api/android-list/upload',
                   lambda *_:self.fail('Invalid device request forwarded'))
        self.assertEqual(h.code,400)
        self.assertEqual(json.loads(h.wfile.getvalue())['errorCode'],'LIST_SCHEMA')

    def test_browser_cannot_upload_and_device_cannot_read(self):
        h=Handler(batch(),auth=True)
        http.route(h,'POST','/api/android-list/upload',lambda *_:self.fail('cookie upload'))
        self.assertEqual(h.code,401)
        h=Handler({},headers={'Authorization':'Bearer '+'a'*64});h.path='/api/android-list/latest?batchId='+'a'*32
        http.route(h,'GET','/api/android-list/latest',lambda *_:self.fail('device read'))
        self.assertEqual(h.code,401)
    def test_requires_matching_live_session_before_insert(self):
        class Result:
            def __init__(self,value):self.value=value
            def fetchone(self):return self.value
        class DB:
            def __init__(self,state):self.state=state;self.inserted=False
            def execute(self,sql,args=()):
                if sql.startswith('SELECT token_hash FROM'):return Result(('device',))
                if sql.startswith('SELECT state'):return Result((self.state,))
                if sql.startswith('SELECT token_hash,payload'):return Result(None)
                if sql.startswith('SELECT count'):return Result((0,))
                if sql.startswith('INSERT'):self.inserted=True
                return Result(None)
        good=dict(sessionId='b'*32,active=True,expiresAt=NOW+60,seenAt=NOW)
        for change in [dict(active=False),dict(expiresAt=NOW),dict(seenAt=NOW-31),dict(sessionId='c'*32)]:
            db=DB({**good,**change})
            with self.assertRaises(PermissionError):images.handle(db,{'action':'list-upload','token':'a'*64,'value':batch()},NOW)
            self.assertFalse(db.inserted)
        db=DB(good)
        self.assertEqual(images.handle(db,{'action':'list-upload','token':'a'*64,'value':batch()},NOW)['batchId'],'a'*32)
        self.assertTrue(db.inserted)
    def test_capture_codes_are_preserved_without_free_text(self):
        from android_observations import CODES
        for code in ('LIST_IMAGES_DELIVERED','LIST_CAPTURE_FAILED','LIST_SCROLL_NO_PROGRESS','KEYBOARD_HIDE_FAILED'):
            self.assertIn(code,CODES)
    def test_separate_routes(self):
        sent=[];h=Handler(batch(),headers={'Authorization':'Bearer '+'a'*64})
        http.route(h,'POST','/api/android-list/upload',lambda p,remote=False:sent.append((p,remote)) or {})
        self.assertEqual(sent[0][0]['action'],'list-upload');self.assertTrue(sent[0][1])
        h=Handler({},auth=True);h.path='/api/android-list/latest?batchId='+'a'*32
        http.route(h,'GET','/api/android-list/latest',lambda p,remote=False:sent.append((p,remote)) or {})
        self.assertEqual(sent[1][0],{'action':'list-get','batchId':'a'*32})
    def test_receipt_is_bounded_and_browser_authenticated(self):
        value={'batchId':'a'*32,'stage':'reading','count':0}
        self.assertEqual(images.receipt(value,NOW)['stage'],'reading')
        for change in ({'stage':'raw account text'},{'count':11},{'count':True},{'batchId':'bad'},{'extra':'text'}):
            with self.assertRaises(ValueError):images.receipt({**value,**change},NOW)
        for auth,origin,code in ((False,'https://bob.example',401),(True,'https://other.example',403)):
            h=Handler(value,auth=auth,headers={'Host':'bob.example','Origin':origin})
            http.route(h,'POST','/api/android-list/receipt',lambda *_:self.fail('unauthorized receipt'))
            self.assertEqual(h.code,code)
        sent=[];h=Handler(value,auth=True,headers={'Host':'bob.example','Origin':'https://bob.example'})
        http.route(h,'POST','/api/android-list/receipt',lambda p,remote=False:sent.append(p) or {'ok':True})
        self.assertEqual(h.code,200)
        self.assertEqual(sent,[{'action':'list-receipt','value':value}])

if __name__=='__main__':unittest.main()
