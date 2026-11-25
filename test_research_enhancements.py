import base64
import io
import json
import os
import unittest
from unittest.mock import patch
try:
    from PIL import Image
except ImportError:
    Image = None
import research_enhancements as r

VIDEO = 'wjLMQ7QfMiM'
SEGMENTS = [{'at': 0, 'text': 'Gold bleibt unter 4000 vorsichtig.'},
            {'at': 450, 'text': 'Nur wenn Gold über 4100 steigt, gilt das bullische Szenario.'}]
SPEC = 'https://i.ytimg.com/sb/' + VIDEO + '/storyboard3_L$L/$N.jpg?sqp=x|160#90#100#5#5#5000#M$M#signature'


class DB:
    def __init__(self, row=None, count=(0, 0), summary_row=None):
        self.row = row; self.count = count; self.queries = []; self.value = None
        self.summary_row = summary_row
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, query, args=()):
        self.queries.append((query, args))
        self.value = self.row if query.startswith('SELECT fingerprint') else self.count if query.startswith('SELECT count') else None
        if query.startswith('SELECT fingerprint') and 'summary_error' in query:
            self.value = self.summary_row or (self.row[:3] + ('pending',0,True) if self.row else None)
        return self
    def fetchone(self): return self.value
    def commit(self): pass


class ResearchTests(unittest.TestCase):
    def setUp(self):
        blocker=patch.object(r,'read_public_video',side_effect=OSError('offline fixture'))
        blocker.start();self.addCleanup(blocker.stop)

    def test_summary_keeps_late_evidence(self):
        out = r.summary_checked({'sections': [{'label': 'Bedingung', 'text': 'Bullisch erst über 4100.', 'segmentIds': [1]}]}, SEGMENTS)
        self.assertEqual(out['sections'][0]['evidence'][0]['at'], 450)

    def test_summary_rejects_invented_prices_and_missing_evidence(self):
        for text, refs in [('Ziel 4500.', [1]), ('Gold steigt.', []), ('Gold steigt.', [7]), ('Gold steigt.', [True])]:
            with self.assertRaises(ValueError):
                r.summary_checked({'sections': [{'label': 'Test', 'text': text, 'segmentIds': refs}]}, SEGMENTS)

    def test_full_transcript_request_and_no_tools(self):
        def reader(req, timeout):
            body = json.loads(req.data)
            indexed = json.loads(body['contents'][0]['parts'][0]['text'])
            self.assertEqual([{'at': item['at'], 'text': item['text']} for item in indexed], SEGMENTS)
            self.assertEqual([item['id'] for item in indexed], [0, 1])
            schema = body['generationConfig']['responseSchema']
            self.assertEqual(schema['properties']['sections']['items']['required'], ['label', 'text', 'segmentIds'])
            self.assertNotIn('tools', body)
            self.assertNotIn('secret', req.full_url)
            return json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': json.dumps({'sections': [{'label': 'Fazit', 'text': 'Gold unter 4000.', 'segmentIds': [0]}]})}]}}]}).encode()
        self.assertEqual(r.generate(SEGMENTS, 'secret', reader)['kind'], 'ai')

    def test_images_share_one_ai_request_and_only_coarse_visual_notes_survive(self):
        frame = {'at': 450, 'dataUrl': 'data:image/jpeg;base64,'+
                 base64.b64encode(bytes.fromhex('ffd8') + bytes(120) + bytes.fromhex('ffd9')).decode()}
        def reader(req, timeout):
            body=json.loads(req.data)
            self.assertEqual(len(body['contents']), 1)
            parts=body['contents'][0]['parts']
            self.assertEqual(parts[-1]['inlineData']['mimeType'], 'image/jpeg')
            self.assertEqual(parts[-1]['inlineData']['data'], frame['dataUrl'].split(',')[1])
            self.assertIn('frameNotes', body['generationConfig']['responseSchema']['properties'])
            response={'sections':[{'label':'Bedingung','text':'Gold über 4100.','segmentIds':[1]}],
                      'frameNotes':[{'frameId':0,'kind':'chart'},{'frameId':3,'kind':'chart'},
                                    {'frameId':0,'kind':'speaker'}]}
            return json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':json.dumps(response)}]}}]}).encode()
        out = r.generate(SEGMENTS, 'secret', reader, frames=[frame])
        self.assertEqual(out['sections'][0]['evidence'][0]['at'],450)
        self.assertEqual(out['visualNotes'], [{'frameId': 0, 'frameAt': 450, 'kind': 'chart', 'label': 'Mögliche Chartansicht'}])
        self.assertIn('nicht daraus abgelesen', out['scope'])

    def test_no_untrusted_frame_or_unverified_numbers(self):
        bad={'at': 4, 'dataUrl':'data:image/png;base64,'+('A'*150)}
        self.assertEqual(r.validated_frames([bad]),[])
        with self.assertRaises(ValueError):
            r.summary_checked({'sections':[{'label':'Kursziel','text':'Der Chart zeigt 5000.','segmentIds':[0]}]},SEGMENTS,
                              frames=[bad])

    def test_visual_association_requires_real_frame_near_cited_passage(self):
        frame={'at':450,'dataUrl':'data:image/jpeg;base64,'+'A'*120}
        data={'sections':[{'label':'Bedingung','text':'Gold über 4100.','segmentIds':[1]}],
              'frameNotes':[{'frameId':0,'kind':'chart','sectionIds':[0],
                             'description':'Der Chart veranschaulicht das besprochene Szenario.'}]}
        result=r.summary_checked(data,SEGMENTS,frames=[frame])
        self.assertEqual(result['visualNotes'][0]['sectionIds'],[0])
        for changed in [dict(frame,at=400),dict(frame,isCover=True)]:
            notes=r.summary_checked(data,SEGMENTS,frames=[changed])['visualNotes']
            self.assertFalse(any(n.get('sectionIds') for n in notes))
        data['frameNotes'][0]['description']='Der Chart zeigt 9000.'
        notes=r.summary_checked(data,SEGMENTS,frames=[frame])['visualNotes']
        self.assertNotIn('description',notes[0])

    def test_summary_moments_follow_cited_passages_not_even_video_spacing(self):
        summary={'sections':[{'label':'Bedingung','evidence':[SEGMENTS[1]]},
                             {'label':'Wiederholung','evidence':[SEGMENTS[1]]}]}
        self.assertEqual(r.summary_moments(summary),[{'at':450,'label':'Bedingung'}])

    def test_minute_limit_schedules_retry_without_spending_another_request(self):
        db=DB(row=('other',None,None,False,True,r.FRAME_FORMAT_VERSION,'retry_paused'),count=(2,1))
        with patch.dict(os.environ,{'GEMINI_API_KEY':'secret','BOB_GEMINI_FREE_PROJECT':'confirmed-no-billing'},clear=True),patch.object(r,'generate') as ai:
            result=r.handle(lambda:db,{'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS})
        self.assertEqual(result['summaryRetryAfterSeconds'],65)
        ai.assert_not_called()
        self.assertFalse(any('INSERT INTO bob_research_ai_requests' in q for q,_ in db.queries))

    def test_partial_grounding_retains_only_supported_sections(self):
        sections = [
            {'label': 'Kurzfazit', 'text': 'Gold bleibt unter 4000.', 'segmentIds': [0]},
            {'label': 'Long-Szenario', 'text': 'Gold steigt bis 4500.', 'segmentIds': [1]},
            {'label': 'Risiken', 'text': 'Gold steigt.', 'segmentIds': []},
        ]
        result = r.summary_checked({'sections': sections}, SEGMENTS, keep_valid_sections=True)
        self.assertTrue(result['partial'])
        self.assertEqual(len(result['sections']), 1)
        self.assertEqual(result['sections'][0]['evidence'][0]['at'], 0)
        self.assertIn('verworfen', result['note'])
        with self.assertRaises(ValueError):
            r.summary_checked({'sections': sections[1:]}, SEGMENTS, keep_valid_sections=True)
        with self.assertRaises(ValueError):
            r.summary_checked({'sections': sections}, SEGMENTS)

    def test_partial_generation_rejected(self):
        with self.assertRaises(ValueError):
            r.generate(SEGMENTS, 'secret', lambda *a, **k: b'{"candidates":[{"finishReason":"MAX_TOKENS"}]}')

    def test_frames_use_correct_sheet_and_time(self):
        plans = r.storyboard_plan(SPEC, VIDEO, [{'at': 132, 'label': 'Level'}])
        self.assertIn('/M1.jpg', plans[0]['url'])
        self.assertEqual((plans[0]['at'], plans[0]['col'], plans[0]['row']), (130, 1, 0))

    def test_frames_refuse_wrong_video_host_and_no_timing(self):
        for spec in [SPEC.replace(VIDEO, 'abcdefghijk'), SPEC.replace('i.ytimg.com', 'localhost'), SPEC.replace('#5000#', '#0#')]:
            self.assertEqual(r.storyboard_plan(spec, VIDEO, [{'at': 10}]), [])

    @unittest.skipIf(Image is None, "Pillow is installed only in the push runtime")
    def test_saved_frame_is_real_crop(self):
        im = Image.new('RGB', (800, 450), 'red'); im.paste((0, 255, 0), (160, 0, 320, 90))
        buf = io.BytesIO(); im.save(buf, 'JPEG', quality=100)
        frames = r.frames_saved(VIDEO, SPEC, [{'at': 5, 'label': 'Level'}], lambda *a, **k: buf.getvalue())
        crop = Image.open(io.BytesIO(base64.b64decode(frames[0]['dataUrl'].split(',')[1])))
        self.assertEqual(crop.size, (160, 90)); self.assertGreater(crop.getpixel((80, 40))[1], 240)

    @unittest.skipIf(Image is None, "Pillow required")
    def test_public_thumbnail_is_real_jpeg_and_explicitly_not_visual_evidence(self):
        image=Image.new('RGB', (480, 360), 'red')
        buf=io.BytesIO(); image.save(buf, 'JPEG')
        frame=r.public_cover(VIDEO, lambda req,timeout:buf.getvalue())
        self.assertTrue(frame['isCover'])
        self.assertIn('Titelbild',frame['source'])
        self.assertEqual(r.validated_frames([frame]),[])
        self.assertEqual(r.summary_fingerprint(SEGMENTS,[frame]),r.summary_fingerprint(SEGMENTS))
        Image.open(io.BytesIO(base64.b64decode(frame['dataUrl'].split(',',1)[1]))).verify()

    @unittest.skipIf(Image is None, "Pillow required")
    def test_public_image_decoders_explicitly_select_jpeg(self):
        image=Image.new('RGB',(480,360),'blue')
        buffer=io.BytesIO();image.save(buffer,'JPEG');image.close()
        raw=buffer.getvalue()
        with patch('PIL.Image.open',wraps=Image.open) as opened:
            frame=r.public_cover(VIDEO,lambda req,timeout:raw)
        self.assertTrue(frame['isCover'])
        self.assertEqual(opened.call_args.kwargs['formats'],('JPEG',))

        unexpected=b'%!PS-Adobe-3.0 EPSF-3.0\n'
        with patch('PIL.Image.open',wraps=Image.open) as opened:
            with self.assertRaises(OSError):
                r.public_cover(VIDEO,lambda req,timeout:unexpected)
        self.assertEqual(opened.call_args.kwargs['formats'],('JPEG',))

    def test_new_frame_extractor_retries_old_failed_24h_attempt_without_ai_billing(self):
        db=DB(row=('other',None,None,False,True,'legacy','retry_paused'))
        thumbnail={'at':0,'isCover':True,'dataUrl':'data:image/jpeg;base64,'+'A'*120}
        with (patch.dict(os.environ,{},clear=True),
              patch('youtube_research.read_url',side_effect=ValueError('YouTube metadata unavailable')),
              patch.object(r,'public_cover',return_value=thumbnail) as cover,
              patch.object(r,'generate') as ai):
            out=r.handle(lambda:db,{'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS})
        cover.assert_called_once()
        ai.assert_not_called()
        self.assertEqual(out['frames'][0]['isCover'],True)
        self.assertIn('Titelbild',out['frameStatus'])
        self.assertTrue(any('frame_version=%s' in q for q,_ in db.queries))

    @unittest.skipIf(Image is None, "Pillow required")
    def test_missing_storyboard_cell_does_not_discard_another_valid_cell(self):
        spec='https://i.ytimg.com/sb/'+VIDEO+'/storyboard3_L$L/$N.jpg?sqp=x|160#90#80#5#5#5000#M$M#signature'
        image=Image.new('RGB',(800,450),'green'); buf=io.BytesIO(); image.save(buf,'JPEG')
        calls=[]
        def reader(req,timeout):
            calls.append(req.full_url)
            if 'M0.jpg' in req.full_url: raise OSError('first sprite unavailable')
            return buf.getvalue()
        frames=r.frames_saved(VIDEO,spec,[{'at':5,'label':'First'},{'at':130,'label':'Second'}],reader)
        self.assertEqual(len(frames),1)
        self.assertEqual(frames[0]['at'],130)
        self.assertGreaterEqual(len(calls),2)

    def test_no_billing_confirmation_means_no_ai_request(self):
        db = DB(row=('other', None, None, False, True, r.FRAME_FORMAT_VERSION, 'retry_paused'))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'secret'}, clear=True), patch.object(r, 'generate') as call:
            out = r.handle(lambda: db, {'videoId': VIDEO, 'channelId': r.CHANNEL, 'segments': SEGMENTS})
        call.assert_not_called(); self.assertIn('fehlt', out['summaryStatus'])
        self.assertFalse(any('INSERT INTO bob_research_ai_requests' in q for q, _ in db.queries))

    def test_quota_exhaustion_never_calls_ai(self):
        db = DB(row=('other', None, None, False, True), count=(10, 0))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'secret', 'BOB_GEMINI_FREE_PROJECT': 'confirmed-no-billing'}, clear=True), patch.object(r, 'generate') as call:
            out = r.handle(lambda: db, {'videoId': VIDEO, 'channelId': r.CHANNEL, 'segments': SEGMENTS})
        call.assert_not_called(); self.assertIn('Tageskontingent', out['summaryStatus'])
        self.assertNotIn('bleibt verfügbar', out['summaryStatus'])

    def test_persisted_result_reused_without_key(self):
        fp = r.hashlib.sha256(json.dumps([r.MODEL, r.SUMMARY_FORMAT_VERSION, SEGMENTS], sort_keys=True).encode()).hexdigest()
        db = DB(row=(fp, {'kind': 'ai'}, [{'at': 5}], True, True, r.FRAME_FORMAT_VERSION, 'stored'))
        with patch.dict(os.environ, {}, clear=True), patch.object(r, 'generate') as call:
            out = r.handle(lambda: db, {'videoId': VIDEO, 'channelId': r.CHANNEL, 'segments': SEGMENTS})
        call.assert_not_called(); self.assertEqual(out['summary']['kind'], 'ai'); self.assertEqual(len(out['frames']), 1)

    def test_failure_hides_provider_details_and_no_retry(self):
        db = DB(row=('other', None, None, False, True, r.FRAME_FORMAT_VERSION, 'retry_paused'))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'secret', 'BOB_GEMINI_FREE_PROJECT': 'confirmed-no-billing'}, clear=True), patch.object(r, 'generate', side_effect=RuntimeError('secret raw provider body')) as call:
            out = r.handle(lambda: db, {'videoId': VIDEO, 'channelId': r.CHANNEL, 'segments': SEGMENTS})
        self.assertEqual(call.call_count, 1); self.assertNotIn('secret', json.dumps(out))

    def test_failed_refresh_preserves_summary_and_retry_pause(self):
        saved = {'kind':'ai','sections':[{'label':'Gold','text':'Vorsichtig.','evidence':[]}],
                 'visualNotes':[{'frameId':0}]}
        db = DB(row=('old',saved,None,False,True,r.FRAME_FORMAT_VERSION,'retry_paused'))
        env = {'GEMINI_API_KEY':'secret','BOB_GEMINI_FREE_PROJECT':'confirmed-no-billing'}
        payload = {'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS}
        with patch.dict(os.environ,env,clear=True), patch.object(r,'generate',side_effect=OSError('offline')) as call:
            out = r.handle(lambda:db,payload)
            self.assertEqual(out['summary']['sections'],saved['sections'])
            self.assertEqual(out['summary']['visualNotes'],[])
            update = next(args for q,args in db.queries if 'SET summary_attempt=now()' in q)
            preserved = json.loads(update[2])
            self.assertEqual(preserved['_sourceFingerprint'],'old')
            db.row = (update[0],preserved,True,False,True,r.FRAME_FORMAT_VERSION,'retry_paused')
            again = r.handle(lambda:db,payload)
            self.assertEqual(call.call_count,1)
            self.assertEqual(again['summary']['sections'],saved['sections'])

    def test_transient_retry_is_bounded_and_does_not_retry_permanent_errors(self):
        fp = r.summary_fingerprint(SEGMENTS)
        self.assertTrue(r.summary_paused((fp,None,True,'http_503',1,True),fp))
        self.assertFalse(r.summary_paused((fp,None,True,'http_503',1,False),fp))
        self.assertFalse(r.summary_paused((fp,None,True,'http_503',2,False),fp))
        self.assertTrue(r.summary_paused((fp,None,True,'http_503',3,False),fp))
        self.assertTrue(r.summary_paused((fp,None,True,'unsupported_numbers',1,False),fp))
        self.assertFalse(r.summary_paused((fp,None,True,'pending',1,False),fp))
        self.assertTrue(r.summary_paused((fp,None,True,'pending',1,True),fp))
        self.assertTrue(r.summary_paused((fp,None,True,'pending',3,False),fp))
        self.assertFalse(r.summary_paused((fp,None,True,None,0,True),fp))

    def test_transient_failure_schedules_retry_but_still_respects_daily_quota(self):
        fp = r.summary_fingerprint(SEGMENTS)
        db = DB(row=(fp,None,None,False,True,r.FRAME_FORMAT_VERSION,'retry_paused'),
                summary_row=(fp,None,True,'http_503',1,False))
        payload = {'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS}
        env = {'GEMINI_API_KEY':'secret','BOB_GEMINI_FREE_PROJECT':'confirmed-no-billing'}
        error = r.urllib.error.HTTPError('https://example.invalid',503,'Unavailable',{},None)
        with patch.dict(os.environ,env,clear=True), patch.object(r,'generate',side_effect=error) as call:
            out = r.handle(lambda:db,payload)
            self.assertEqual(out['summaryRetryAfterSeconds'],300)
            self.assertTrue(any('summary_failures=CASE WHEN' in q for q,_ in db.queries))
            db.count = (10,0)
            out = r.handle(lambda:db,payload)
            self.assertEqual(call.call_count,1)
            self.assertNotIn('summaryRetryAfterSeconds',out)
            self.assertIn('Tageskontingent',out['summaryStatus'])

    @unittest.skipIf(Image is None, "Pillow required")
    def test_blocked_high_resolution_uses_public_lower_resolution_sprite(self):
        spec = ('https://i.ytimg.com/sb/' + VIDEO + '/storyboard3_L$L/$N.jpg?sqp=x'
                '|80#45#100#10#10#5000#M$M#signaturelow'
                '|160#90#100#5#5#5000#M$M#signaturehigh')
        img = Image.new('RGB', (800, 450), 'green')
        buf = io.BytesIO(); img.save(buf, 'JPEG')
        calls = []
        def reader(req, timeout):
            calls.append(req.full_url)
            if 'L1/' in req.full_url:
                raise OSError('highest quality blocked')
            return buf.getvalue()
        frames = r.frames_saved(VIDEO, spec, [{'at': 10, 'label': 'Chart'}], reader)
        self.assertEqual(len(frames), 1)
        self.assertEqual((frames[0]['width'], frames[0]['height']), (80, 45))
        self.assertEqual(frames[0]['requestedAt'], 10)
        self.assertEqual(len(calls), 2)
        self.assertIn('L0/', calls[-1])

    def test_official_privacy_embed_fallback_and_referrer(self):
        player = {'videoDetails': {'videoId': VIDEO, 'channelId': r.CHANNEL},
                  'playabilityStatus': {'status': 'OK'},
                  'storyboards': {'playerStoryboardSpecRenderer': {'spec': SPEC}}}
        calls = []
        def reader(req, timeout):
            self.assertEqual(req.get_header('Referer'), 'https://bob-private-scanner.onrender.com/')
            calls.append(req.full_url)
            if 'www.youtube-nocookie.com' not in req.full_url:
                return b'<html>Public embed without exposed player metadata</html>'
            return ('<script>var ytInitialPlayerResponse = ' + json.dumps(player) + ';</script>').encode()
        self.assertEqual(r.public_embed_storyboard(VIDEO, reader), SPEC)
        self.assertEqual(calls, ['https://www.youtube.com/embed/' + VIDEO,
                                 'https://www.youtube-nocookie.com/embed/' + VIDEO])

    def test_official_mobile_player_used_only_when_both_embed_pages_lack_data(self):
        player = {'videoDetails': {'videoId': VIDEO, 'channelId': r.CHANNEL},
                  'playabilityStatus': {'status': 'OK'},
                  'storyboards': {'playerStoryboardSpecRenderer': {'spec': SPEC}}}
        visited = []
        def reader(req, timeout):
            visited.append(req.full_url)
            if 'm.youtube.com/watch' in req.full_url:
                return ('var ytInitialPlayerResponse = ' + json.dumps(player) + ';').encode()
            return b'<html>No public player data</html>'
        self.assertEqual(r.public_embed_storyboard(VIDEO, reader), SPEC)
        self.assertEqual(len(visited), 3)
        self.assertTrue(visited[2].startswith('https://m.youtube.com/watch?v='))

    def test_public_embed_storyboard_checks_video_and_access(self):
        player = {'videoDetails': {'videoId': VIDEO, 'channelId': r.CHANNEL},
                  'playabilityStatus': {'status': 'OK'},
                  'storyboards': {'playerStoryboardSpecRenderer': {'spec': SPEC}}}
        def reader(req, timeout):
            self.assertEqual(req.full_url, 'https://www.youtube.com/embed/' + VIDEO)
            return ('<script>var ytInitialPlayerResponse = '+json.dumps(player)+';</script>').encode()
        self.assertEqual(r.public_embed_storyboard(VIDEO, reader), SPEC)
        player['videoDetails']['videoId'] = 'wrong-video'
        with self.assertRaises(ValueError): r.public_embed_storyboard(VIDEO, reader)
        player['videoDetails']['videoId'] = VIDEO
        player['playabilityStatus']['status'] = 'LOGIN_REQUIRED'
        with self.assertRaises(ValueError): r.public_embed_storyboard(VIDEO, reader)

    def test_public_embed_supports_json_encoded_player_response(self):
        player={'videoDetails': {'videoId': VIDEO, 'channelId': r.CHANNEL},
                'playabilityStatus': {'status': 'OK'},
                'storyboards': {'playerStoryboardSpecRenderer': {'spec': SPEC}}}
        body='<script>let p={"playerResponse":'+json.dumps(json.dumps(player))+'};</script>'
        self.assertEqual(r.public_embed_storyboard(VIDEO, lambda req,timeout:body.encode()), SPEC)

    def test_stored_cover_is_replaced_by_real_storyboard_on_upgrade(self):
        cover={'at':0,'isCover':True,'dataUrl':'data:image/jpeg;base64,'+'A'*120}
        frame={'at':450,'dataUrl':'data:image/jpeg;base64,'+'B'*120}
        db=DB(row=('old', {'kind':'ai'}, [cover], True, True, 'old-extractor', 'public_thumbnail'))
        with (patch.dict(os.environ,{},clear=True),
              patch('youtube_research.read_url',side_effect=ValueError('watch unavailable')),
              patch.object(r,'public_embed_storyboard',return_value=SPEC) as embed,
              patch.object(r,'frames_saved',return_value=[frame]) as crop,
              patch.object(r,'public_cover') as get_cover, patch.object(r,'generate') as ai):
            out=r.handle(lambda:db,{'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS,
                                   'moments':[{'at':450,'label':'Gold'}]})
        embed.assert_called_once_with(VIDEO)
        crop.assert_called_once()
        get_cover.assert_not_called(); ai.assert_not_called()
        self.assertEqual(out['frames'],[frame])
        self.assertIn('Videobilder gespeichert',out['frameStatus'])

    def test_stored_cover_does_not_retry_until_24h_expire(self):
        cover={'at':0,'isCover':True,'dataUrl':'data:image/jpeg;base64,'+'A'*120}
        existing=('old', {'kind':'ai'}, [cover], True, True, r.FRAME_FORMAT_VERSION, 'public_thumbnail')
        with (patch.dict(os.environ,{},clear=True), patch.object(r,'public_embed_storyboard') as embed,
              patch('youtube_research.read_url') as watch):
            db=DB(row=existing)
            out=r.handle(lambda:db,{'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS})
        self.assertEqual(out['frames'],[cover]);embed.assert_not_called();watch.assert_not_called()
        expired=('old', {'kind':'ai'}, [cover], True, False, r.FRAME_FORMAT_VERSION, 'public_thumbnail')
        with (patch.dict(os.environ,{},clear=True),
              patch('youtube_research.read_url',side_effect=ValueError('offline')),
              patch.object(r,'public_embed_storyboard',side_effect=ValueError('offline')),
              patch.object(r,'public_cover') as again):
            db=DB(row=expired)
            out=r.handle(lambda:db,{'videoId':VIDEO,'channelId':r.CHANNEL,'segments':SEGMENTS})
        again.assert_not_called()
        self.assertEqual(out['frames'],[cover])
        self.assertTrue(any('frame_attempt=now()' in sql for sql,_ in db.queries))


if __name__ == '__main__': unittest.main()
