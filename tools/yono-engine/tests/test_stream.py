import unittest
from yono_stream import inspect_video
from yono_core.control import Control
from yono_core.model import EngineError

class StreamTests(unittest.TestCase):
    def extract(self,change=None,format_id=None):
        calls=[]
        data={'id':'aqz-KE-bpKQ','title':'Original fixture','duration':20,'format_id':'251','ext':'webm','acodec':'opus','vcodec':'none','url':'https://r1.googlevideo.com/videoplayback?expire=2000000000','channel':'Uploader','http_headers':{'User-Agent':'Fixture','Cookie':'must-not-leak'}}
        if change:data.update(change)
        class Fake:
            params={}
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def extract_info(self,url,download):calls.append((url,download));return data
        result=inspect_video('aqz-KE-bpKQ',Control('fixture'),factory=lambda *a,**k:Fake(),format_id=format_id)
        return result,calls
    def test_resolution_is_read_only_and_does_not_guess_artist(self):
        r,c=self.extract();self.assertEqual([],r['song']['artists']);self.assertEqual('',r['song']['album']);self.assertFalse(c[0][1]);self.assertNotIn('Cookie',r['headers'])
    def test_never_substitutes_other_video(self):
        with self.assertRaises(EngineError):self.extract({'id':'abcdefghijk'})
    def test_rejects_drm_private_live_and_merged_formats(self):
        for change in [{'has_drm':True},{'availability':'private'},{'is_live':True},{'requested_formats':[{},{}]},{'vcodec':'avc1'}]:
            with self.subTest(change=change),self.assertRaises(EngineError):self.extract(change)
    def test_rejects_arbitrary_stream_hosts_and_credentials(self):
        for url in ['http://r1.googlevideo.com/a','https://googlevideo.com.evil.test/a','https://u:p@r1.googlevideo.com/a','https://127.0.0.1/a','https://r1.googlevideo.com:8443/a']:
            with self.subTest(url=url),self.assertRaises(EngineError):self.extract({'url':url})
    def test_invalid_source_identity_never_enters_extractor(self):
        with self.assertRaises(EngineError):inspect_video('../bad',Control('fixture'),factory=lambda *a,**k:self.fail('network must not start'))

    def test_selected_source_does_not_reuse_same_title_from_different_video(self):
        import tempfile
        from pathlib import Path
        from yono_core.index import LibraryIndex
        from yono_core.model import Song
        with tempfile.TemporaryDirectory() as t:
            index=LibraryIndex(Path(t)/'index.db',lambda uri:True)
            old=Song('Same title',['Artist'],20,youtube_id='abcdefghijk')
            index.add('selected',old,'content://owned/original','a'*64)
            wanted=Song('Same title',['Artist'],20,youtube_id='aqz-KE-bpKQ')
            self.assertIsNotNone(index.find(wanted)[0])
            self.assertIsNone(index.find(wanted,exact_source=True)[0])
            self.assertIsNotNone(index.find(old,exact_source=True)[0]);index.close()

    def test_real_selector_preserves_progressive_format_on_refresh(self):
        from unittest.mock import patch
        from yt_dlp import YoutubeDL

        def recording(dl, url, download):
            formats = [
                dict(format_id=ident, url='https://r1.googlevideo.com/' + ident,
                     ext='m4a', acodec='aac', vcodec='none', abr=rate, protocol=protocol)
                for ident, rate, protocol in [('139', 48, 'https'), ('140', 128, 'https'),
                                               ('hls', 256, 'm3u8_native')]
            ]
            return dl.process_ie_result(dict(id='aqz-KE-bpKQ', title='Fixture',
                                             extractor='fixture', extractor_key='Fixture',
                                             webpage_url=url, formats=formats), download=False)

        with patch.object(YoutubeDL, 'extract_info', recording):
            for requested, expected in [(None, '140'), ('139', '139')]:
                with self.subTest(requested=requested):
                    result = inspect_video('aqz-KE-bpKQ', Control('fixture'), format_id=requested)
                    self.assertEqual(expected, result['format_id'])

    def test_playback_prefers_aac_and_preserves_the_exact_format_on_refresh(self):
        import json
        from unittest.mock import patch
        from yt_dlp import YoutubeDL
        from yono_stream import execute

        video_id = 'aqz-KE-bpKQ'
        opus = dict(format_id='251', ext='webm', acodec='opus', vcodec='none',
                    protocol='https', abr=160, url='https://r1.googlevideo.com/opus')
        aac = dict(format_id='140', ext='m4a', acodec='mp4a.40.2', vcodec='none',
                   protocol='https', abr=128, url='https://r1.googlevideo.com/aac')
        hls_aac = dict(aac, format_id='hls', protocol='m3u8_native', abr=256)
        cases = [([opus, aac], None, '140'), ([opus, aac], '251', '251'),
                 ([opus, hls_aac], None, '251'), ([opus], '140', None)]

        for formats, requested, expected in cases:
            def recording(dl, url, download):
                return dl.process_ie_result(dict(id=video_id, title='Fixture',
                                                 extractor='fixture', extractor_key='Fixture',
                                                 webpage_url=url, formats=formats), download=False)

            with self.subTest(requested=requested, expected=expected), patch.object(YoutubeDL, 'extract_info', recording):
                payload = json.dumps({'video_id': video_id, 'format_id': requested})
                result = json.loads(execute(payload, json.dumps({'job_id': 'fixture'}), None))
                if expected is None:
                    self.assertFalse(result['ok'])
                    self.assertEqual('FORMAT', result['code'])
                else:
                    self.assertTrue(result['ok'], result)
                    self.assertEqual(expected, result['format_id'])

    def test_expired_reference_can_only_request_the_same_format(self):
        r,_=self.extract(format_id='251');self.assertEqual(r['format_id'],'251')
        with self.assertRaises(EngineError):self.extract({'format_id':'140','ext':'m4a'},format_id='251')
        for value in ['bestaudio/140','251+140','../file','',7]:
            with self.subTest(value=value),self.assertRaises(EngineError):self.extract(format_id=value)

    def test_error_boundary_returns_codes_without_exception_urls_or_tokens(self):
        import json
        from unittest.mock import patch
        from yono_stream import execute,failure_code
        import urllib.error
        self.assertEqual('ACCESS',failure_code(urllib.error.HTTPError('https://private.test/a?sig=secret',403,'forbidden',{},None)))
        self.assertEqual('NETWORK',failure_code(Exception('Tunnel connection failed:403 Forbidden')))
        self.assertEqual('TIMEOUT',failure_code(TimeoutError('secret')))
        with patch('yono_stream.inspect_video',side_effect=Exception('https://private.test/?sig=secret')):
            value=execute(json.dumps({'video_id':'aqz-KE-bpKQ'}),json.dumps({'job_id':'fixture'}),None)
            self.assertEqual('SOURCE',json.loads(value)['code']);self.assertNotIn('secret',value);self.assertNotIn('https://',value)

    def test_verified_reuse_keeps_requested_source_and_receipt_hash(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from support import engine_at
        from yono_core.model import Song
        from yono_core.media import file_hash
        with tempfile.TemporaryDirectory()as directory:
            root=Path(directory);engine,index,_,store=engine_at(root,[])
            path=root/'owned.wav';path.write_bytes(b'owned state fixture, not a decode test')
            actual=Song('Owned recording',['Artist'],20,youtube_id='abcdefghijk',isrc='USAAA2400001')
            digest=file_hash(path);uri=store.commit(str(path),'','owned.wav','audio/wav','owned-reuse',digest)
            index.add('download',actual,uri,digest)
            wanted=Song('Owned recording',['Artist'],20,youtube_id='aqz-KE-bpKQ',isrc=actual.isrc)
            try:
                with patch('yono_stream.inspect_video',return_value={'song':wanted.to_dict()}):
                    plan=engine.prepare({'kind':'selected_video','video_id':wanted.youtube_id})
                self.assertEqual(plan['counts'],{'exists':1})
                self.assertEqual(plan['entries'][0]['song']['youtube_id'],wanted.youtube_id)
                self.assertEqual(plan['entries'][0]['audio']['sha256'],digest)
            finally:index.close()

    def test_explicit_metadata_retry_keeps_recording_and_row_identity(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from support import engine_at
        from yono_core.model import Song
        with tempfile.TemporaryDirectory()as directory:
            engine,index,_,_=engine_at(Path(directory),[])
            engine.catalogue.resolve=lambda *_:self.fail('must not substitute a catalogue recording')
            wanted=Song('Owned recording',['Artist'],20,youtube_id='aqz-KE-bpKQ')
            try:
                with patch('yono_stream.inspect_video',return_value={'song':wanted.to_dict()}):
                    plan=engine.prepare({'kind':'selected_video','video_id':wanted.youtube_id})
                    identity=plan['entries'][0]['id'];plan['entries'][0]['status']='failed';engine.save(plan)
                    again=engine.retry(plan['id'])
                self.assertEqual(again['entries'][0]['id'],identity)
                self.assertEqual(again['entries'][0]['song']['youtube_id'],wanted.youtube_id)
                self.assertEqual(again['entries'][0]['status'],'ready')
            finally:index.close()
