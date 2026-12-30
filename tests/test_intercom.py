"""Synthetic samples only; no real microphone, card, camera or speaker."""
import base64
import io
import json
import struct
import time
import unittest
import wave
from unittest.mock import Mock, patch

from host_app.demo import DemoDevice
from host_app.device import Device, DeviceError
from host_app.intercom import ambience
from host_app.server import HostServer
from host_app.service import Service
from host_app.story import StoryManager
from host_app.ai.types import AIError
from pineacam_app.monitor.sound import Audio
from pineacam_app.monitor.speaker import Speaker, parse_wav
from test_host_app import call


def recording():
    result = io.BytesIO()
    with wave.open(result,'wb') as stream:
        stream.setparams((1,2,16000,0,'NONE','not compressed'))
        stream.writeframes(bytes(16000))
    return result.getvalue()


class TestLocalAudio(unittest.TestCase):
    def test_local_cue_cannot_be_heard_without_grant(self):
        mic = Audio()
        mic.status = 'on'
        mic.cue_enabled = True
        with self.assertRaises(PermissionError):
            mic.subscribe()
        with patch.object(mic,'enable'):
            mic.permit(True)
            listener = mic.subscribe()
            with self.assertRaises(BlockingIOError):
                mic.subscribe()
            for n in range(10):
                mic._publish(bytes([n])*2560)
            self.assertEqual(listener.qsize(),4)
            self.assertEqual(next(mic.frames(listener)),bytes([6])*2560)
            mic.permit(False)
            self.assertEqual(list(mic.frames(listener)),[])
            self.assertEqual(mic.status,'on')
            self.assertFalse(mic.access()['active'])

    def test_grant_timeout_does_not_enable_cue(self):
        mic = Audio()
        with patch.object(mic,'enable'):
            mic.permit(True)
        mic.status = 'on'
        mic.seconds = 2.8
        mic.updated = time.monotonic()
        self.assertEqual(mic.sample(mic.updated),0)
        self.assertTrue(mic.access()['allowed'])
        mic.sample(mic.listen_until + .01)
        self.assertFalse(mic.access()['allowed'])
        self.assertEqual(mic.status,'off')

    def test_binary_child_packets(self):
        mic = Audio()
        with patch.object(mic,'enable'):
            mic.permit(True)
        mic.status = 'on'
        listener = mic.subscribe()
        channel = Mock()
        channel.recv.side_effect = [b'P'+struct.pack('<dd',time.monotonic(),3.2)+bytes(2560),b'']
        with self.assertRaises(EOFError):
            mic._listen(channel)
        self.assertEqual(listener.get_nowait(),bytes(2560))
        self.assertEqual(mic.seconds,3.2)
        mic.disable()

    def test_audio_thread_expires_without_camera_frames(self):
        mic = Audio()
        mic.status = 'on'
        mic.listen_until = time.monotonic()+900
        listener = mic.subscribe()
        mic._publish(bytes(2560))
        mic.listen_until = time.monotonic()-.01
        channel = Mock()
        mic._listen(channel)
        channel.recv.assert_not_called()
        self.assertTrue(mic.stop.is_set())
        self.assertFalse(mic.access()['allowed'])
        self.assertEqual(list(mic.frames(listener)),[])

    def test_intercom_sequence_and_timeout(self):
        output = Mock()
        speaker = Speaker(lambda sr,vol:output)
        self.addCleanup(speaker.stop)
        key = speaker.intercom(dict(op='start',volume=22))['id']
        with self.assertRaises(BlockingIOError):
            speaker.intercom(dict(op='start',volume=10))
        data = dict(op='push',id=key,seq=0,pcm=base64.b64encode(bytes(5120)).decode())
        speaker.intercom(data)
        with self.assertRaises(ValueError):
            speaker.intercom(data)
        with self.assertRaises(LookupError):
            speaker.intercom(dict(op='cancel',id='bad'))
        speaker._thread.join(timeout=3)
        self.assertEqual(speaker.status()['state'],'idle')
        output.play.assert_called_once_with(bytes(5120))
        output.reset.assert_called_once()

    def test_ambient_boundaries(self):
        rain,duration = parse_wav(ambience('rain',15))
        wind,_ = parse_wav(ambience('wind',15))
        self.assertNotEqual(rain,wind)
        self.assertEqual(duration,15)
        self.assertEqual(rain[:2]+rain[-2:], bytes(4))
        with self.assertRaises(ValueError):
            ambience('other',15)
        with self.assertRaises(ValueError):
            ambience('wind',6000)


class TestAudioService(unittest.TestCase):
    def setUp(self):
        self.cam = DemoDevice()
        self.addCleanup(self.cam.close)
        self.service = Service(device=self.cam, demo=True)
        self.addCleanup(self.service.stop)
        self.service.poll_once()

    def test_sound_api_auth_and_consent(self):
        server = HostServer(self.service).start()
        self.addCleanup(server.close)
        for path in ('listen','talk','soothe'):
            url = '/api/audio/'+path
            self.assertEqual(call(server,'POST',url,data={})[0],403)
        self.assertEqual(call(server,'POST','/api/audio/listen',server.token,dict(consent=1,epoch=0))[0],400)
        self.assertEqual(call(server,'POST','/api/audio/talk',server.token,dict(op='start',epoch=0,volume=20))[0],400)
        self.assertEqual(call(server,'POST','/api/audio/soothe',server.token,dict(kind='rain',seconds=15,epoch=0,volume=30))[0],400)

    def test_watch_voice_initial_status_does_not_open_media(self):
        server = HostServer(self.service).start()
        self.addCleanup(server.close)
        with (patch.object(self.cam, 'listen') as listen,
              patch.object(self.cam, 'talk') as talk,
              patch.object(self.cam, 'live') as live,
              patch.object(self.cam, 'audio_play') as play):
            self.assertEqual(call(server, 'GET', '/api/story/status')[0], 403)
            for path in ('/api/story/status', '/api/overview', '/api/pose'):
                status, _, body = call(server, 'GET', path, server.token)
                self.assertEqual(status, 200)
                self.assertIsNone(json.loads(body).get('image'))
            audio = json.loads(call(server, 'GET', '/api/story/status', server.token)[2])
            self.assertTrue(audio['demo'])
            self.assertEqual(audio['state'], 'idle')
            for path, marker in (('/nursery.js', b'mountVoiceControls'),
                                 ('/intercom.js', b'activeVoice')):
                status, _, body = call(server, 'GET', path, server.token)
                self.assertEqual(status, 200)
                self.assertIn(marker, body)
            listen.assert_not_called()
            talk.assert_not_called()
            live.assert_not_called()
            play.assert_not_called()

    def test_session_is_bound_to_connected_device(self):
        intercom = self.service.intercom
        with self.assertRaises(DeviceError):
            intercom.listen(dict(consent=True,epoch=10))
        key = intercom.talk(dict(op='start',volume=10,epoch=0,consent=True))['id']
        with self.assertRaises(DeviceError):
            intercom.talk(dict(op='finish',epoch=0,id='0'*32))
        with self.assertRaises(ValueError):
            intercom.talk(dict(op='push',epoch=0,id=key,seq=0,pcm='aaaa'))
        self.service._reset_device_caches()
        self.assertFalse(intercom.active(0))
        with self.assertRaises(DeviceError):
            intercom.talk(dict(op='finish',epoch=0,id=key))

    def test_late_audio_start_retires_only_old_device(self):
        intercom = self.service.intercom
        key = 'a'*32
        replacement = Mock()
        def start(data):
            if data['op'] == 'start':
                with self.service._lock:
                    self.service.device = replacement
                    self.service._reset_device_caches()
                return dict(id=key)
            return {}
        with patch.object(self.cam, 'talk', side_effect=start) as talk:
            with self.assertRaises(DeviceError):
                intercom.talk(dict(op='start',volume=10,epoch=0,consent=True))
            self.assertEqual([c.args[0] for c in talk.call_args_list],
                             [dict(op='start',volume=10),dict(op='cancel',id=key)])
            self.assertIsNone(intercom._session)
            replacement.talk.assert_not_called()
            with self.assertRaises(DeviceError):
                intercom.talk(dict(op='push',epoch=0,id=key,seq=0,pcm='aaaa'))
            replacement.talk.assert_not_called()

    def test_late_listen_closes_before_delivering_media(self):
        source = Mock()
        def listen():
            self.service._reset_device_caches()
            return source
        with patch.object(self.cam, 'listen', side_effect=listen):
            with self.assertRaises(DeviceError):
                self.service.intercom.listen(dict(consent=True,epoch=0))
        source.close.assert_called_once_with()
        source.read.assert_not_called()

    def test_playback_uses_paired_request_volume(self):
        req = Mock(return_value=json.dumps({'state':'playing'}).encode())
        wav = recording()
        self.assertEqual(Device(req).audio_play(wav,0)['state'],'playing')
        req.assert_called_once_with('audio/play',wav,timeout=20,
                                    headers={'Content-Type':'audio/wav','X-Volume':'0'})

    def test_story_controls_reject_stale_device(self):
        info = self.service.story.import_story(base64.b64encode(recording()).decode())
        with self.assertRaises(DeviceError):
            self.service.story_play(20,info['audioId'],epoch=1)
        with self.assertRaises(DeviceError):
            self.service.story_stop(epoch=1)
        self.assertEqual(self.cam.audio_status()['state'],'idle')

    def test_story_theme_requires_separate_cloud_confirmation(self):
        ai = Mock()
        ai.settings.cloud = True
        ai.settings.scopes = ['text']
        for demo, confirm in [(False, False), (True, True)]:
            story = StoryManager(demo=demo)
            out = story.generate_text('小狗', ai_service=ai, cloud_confirmed=confirm)
            self.assertEqual(out['source'],'本地模板')
        ai.keys.read.assert_not_called()

    def test_explicit_model_selection(self):
        ai = Mock()
        ai.settings.cloud = True
        ai.settings.scopes = ['text']
        story = StoryManager()
        with self.assertRaises(AIError):
            story.generate_text('小熊',ai,provider='map')
        with patch('pineacam_app.monitor.vision.model_session') as session:
            ask = session.return_value.__enter__.return_value
            ask.return_value = '小熊睡着了。'
            result = story.generate_text('小熊',ai,provider='local')
            self.assertEqual(result['text'],'小熊睡着了。')
            self.assertIsNone(ask.call_args.args[0])
        ai.keys.read.assert_not_called()
        ai.keys.read.return_value = 'test'
        with patch('http.client.HTTPSConnection') as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"ok"}}]}'
            story.generate_text('小熊',ai,'MiniCPM5-1B',provider='map',cloud_confirmed=True)
            body = json.loads(conn.return_value.request.call_args.kwargs['body'])
            self.assertEqual(body['model'],'MiniCPM5-1B')
            self.assertGreaterEqual(body['max_tokens'], 1024)

    def test_import_replaces_preview_without_writing_to_disk(self):
        encoded = base64.b64encode(recording()).decode()
        before = self.service.story.import_story(encoded)
        after = self.service.story.import_story(encoded)
        with self.assertRaises(DeviceError):
            self.service.story_play(20,before['audioId'])
        self.assertEqual(self.service.story_play(20,after['audioId'])['volume'],20)
        self.assertEqual(self.service.story_stop()['state'],'idle')
        with self.assertRaises(ValueError):
            self.service.story.import_story('not valid base64')
