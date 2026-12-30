import base64
import http.client
import io
import json
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

from host_app.demo import DemoDevice
from host_app.server import HostServer
from host_app.service import Service
from host_app.story import StoryManager, make_chime_wav, parse_ref_wav_info
from host_app.story import story_body
from host_app.ai.types import AIError
from pineacam_app.monitor.speaker import Speaker, parse_wav


def _wav_bytes(seconds=0.5, sr=16000, ch=1):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wf:
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b'\x00\x00' * int(seconds * sr) * ch)
    return buf.getvalue()


class TestSpeaker(unittest.TestCase):
    def test_parse_wav_valid_and_rejects_bad_format(self):
        pcm, dur = parse_wav(_wav_bytes(0.5))
        self.assertEqual(len(pcm), 16000)
        self.assertAlmostEqual(dur, 0.5, places=2)
        with self.assertRaises(ValueError):
            parse_wav(b'not a wav' * 10)
        with self.assertRaises(ValueError):
            parse_wav(_wav_bytes(0.5, sr=48000))
        with self.assertRaises(ValueError):
            parse_wav(_wav_bytes(0.5, ch=2))

    def test_play_and_stop_interrupts_cleanly(self):
        played = []
        reset_called = threading.Event()

        class FakePlayer:
            def play(self, chunk):
                played.append(len(chunk))

            def reset(self):
                reset_called.set()

        speaker = Speaker(player_factory=lambda sr, vol: FakePlayer())
        st = speaker.play(_wav_bytes(1.5), volume=45)
        self.assertEqual(st['state'], 'playing')
        self.assertEqual(st['volume'], 45)
        time.sleep(0.05)
        stopped = speaker.stop()
        self.assertEqual(stopped['state'], 'idle')
        self.assertTrue(reset_called.wait(1.5))
        self.assertTrue(played)


class TestStoryManager(unittest.TestCase):
    def test_story_response_never_uses_reasoning_or_video_errors(self):
        for content, finish, code in [('', 'length', 'story_length'), (None,'stop','story_empty'),
                                     ('<think>未完成', 'stop','story_empty'),
                                     ('', 'content_filter','story_blocked')]:
            with self.assertRaises(AIError) as caught:
                story_body(content, finish)
            self.assertEqual(caught.exception.code,code)
            self.assertNotIn('画面',caught.exception.message)
        self.assertEqual(story_body('<think>忽略</think>小火柴挠头。'),'小火柴挠头。')
        self.assertEqual(story_body([dict(type='text',text='晚安')]),'晚安')

    def test_ref_voice_save_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StoryManager(directory=tmp, demo=True)
            self.assertFalse(mgr.voice_status()['exists'])
            wav = _wav_bytes(2.0)
            saved = mgr.save_voice(wav)
            self.assertTrue(saved['exists'])
            self.assertAlmostEqual(saved['duration'], 2.0, places=1)
            deleted = mgr.delete_voice()
            self.assertFalse(deleted['exists'])
            with self.assertRaises(ValueError):
                parse_ref_wav_info(_wav_bytes(0.2))

    def test_ref_voice_rejects_truncated_data_without_overwriting(self):
        valid = _wav_bytes(2.0)
        broken = valid[:100]
        with self.assertRaises(ValueError):
            parse_ref_wav_info(broken)
        with tempfile.TemporaryDirectory() as tmp:
            mgr = StoryManager(directory=tmp, demo=True)
            mgr.save_voice(valid)
            with self.assertRaises(ValueError):
                mgr.save_voice(broken)
            self.assertEqual(mgr.ref_path.read_bytes(), valid)

    def test_offline_generate_and_chime_and_injected_voxcpm(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []

            def fake_synth(text, mode, ref, desc):
                calls.append((text, mode, bool(ref), desc))
                return make_chime_wav(0.6)

            mgr = StoryManager(directory=tmp, demo=True, synthesizer=fake_synth)
            out = mgr.generate_text('小星星')
            self.assertIn('小星星', out['text'])
            from host_app.ai.service import AIService
            ai = AIService(demo=True, directory=tmp, env={})
            out_ai = mgr.generate_text('小兔子', ai_service=ai)
            self.assertIn('小兔子', out_ai['text'])
            chime = mgr.synthesize('ignored', mode='chime')
            self.assertEqual(chime['mode'], 'chime')
            self.assertTrue(base64.b64decode(chime['wavBase64']).startswith(b'RIFF'))

            with self.assertRaises(ValueError):
                mgr.synthesize('晚安宝贝', mode='clone')

            mgr.save_voice(_wav_bytes(2.0))
            cloned = mgr.synthesize('晚安宝贝', mode='clone')
            self.assertEqual(cloned['mode'], 'clone')
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][2])

    def test_story_routes_and_auth(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = DemoDevice()
            try:
                mgr = StoryManager(directory=tmp, demo=True)
                service = Service(device=dev, demo=True, story=mgr)
                service.poll_once()
                server = HostServer(service)
                server.start()
                try:
                    def req(method, path, body=None, token=None):
                        conn = http.client.HTTPConnection('127.0.0.1', server.port, timeout=10)
                        headers = {}
                        if token:
                            headers['Authorization'] = 'Bearer ' + token
                        raw = None
                        if body is not None:
                            raw = json.dumps(body).encode('utf-8')
                            headers['Content-Type'] = 'application/json'
                            headers['Content-Length'] = str(len(raw))
                        conn.request(method, path, body=raw, headers=headers)
                        resp = conn.getresponse()
                        data = resp.read()
                        conn.close()
                        return resp.status, json.loads(data.decode('utf-8'))

                    status, _ = req('GET', '/api/story/templates')
                    self.assertEqual(status, 403)
                    status, body = req('GET', '/api/story/templates', token=server.token)
                    self.assertEqual(status, 200)
                    self.assertGreaterEqual(len(body['templates']), 3)

                    status, body = req('POST', '/api/story/synthesize',
                                       body={'text': '晚安', 'mode': 'chime'}, token=server.token)
                    self.assertEqual(status, 200)
                    self.assertEqual(body['mode'], 'chime')

                    status, body = req('POST', '/api/story/play', body={'volume': 50}, token=server.token)
                    self.assertEqual(status, 200)
                    self.assertEqual(body['state'], 'playing')

                    status, body = req('POST', '/api/story/stop', body={}, token=server.token)
                    self.assertEqual(status, 200)
                    self.assertEqual(body['state'], 'idle')
                finally:
                    server.close()
            finally:
                dev.close()



class VoxAdapterTest(unittest.TestCase):
    def test_reference_without_transcript_and_design(self):
        from unittest.mock import Mock, patch
        with tempfile.TemporaryDirectory() as tmp:
            manager = StoryManager(directory=tmp)
            manager.save_voice(_wav_bytes(2))
            vox = Mock()
            vox.tts_model.sample_rate = 24000
            with patch.object(manager, 'voxcpm_available', return_value=True), \
                 patch.object(manager, '_load_voxcpm', return_value=vox), \
                 patch('host_app.story._normalize_to_wav16', return_value=_wav_bytes()) as convert:
                manager.synthesize('晚安', mode='clone', voice_desc='轻声')
                vox.generate.assert_called_once_with(text='(轻声)晚安', reference_wav_path=str(manager.ref_path))
                convert.assert_called_once_with(vox.generate.return_value, 24000)
                manager.delete_voice()
                self.assertIsNone(manager.last_wav()[0])
                manager.synthesize('晚安', mode='design', voice_desc='轻声')
                vox.generate.assert_called_with(text='(轻声)晚安')
                with self.assertRaises(ValueError):
                    manager.synthesize('晚安', mode='clone')


if __name__ == '__main__':
    unittest.main()
