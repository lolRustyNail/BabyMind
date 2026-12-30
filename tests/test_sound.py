"""Synthetic signals only. No microphone is opened."""
from array import array
import json
import math
import random
import socket
import subprocess
import types
import unittest
import time
from tempfile import TemporaryDirectory
from pineacam_app.monitor.clips import Recorder
from pineacam_app.monitor.watch import Watch
from unittest.mock import MagicMock, Mock, patch

from pineacam_app.monitor.sound import Voice, Audio, pitch, _capture
from pineacam_app.babymind.main import Panel


def tone(hz):
    return array('h',(round(4000*math.sin(2*math.pi*hz*i/16000)) for i in range(640))).tobytes()


class SoundTest(unittest.TestCase):
    def simulate(self,a,source):
        api=Mock()
        api.Recorder.return_value=source
        packets=[]
        channel=Mock()
        channel.send.side_effect=packets.append
        with patch.dict('sys.modules',maix=types.SimpleNamespace(audio=api)), \
             patch('pineacam_app.monitor.sound.select.select',return_value=([],[],[])):
            _capture(channel)
        parent,child=MagicMock(),MagicMock()
        parent.recv.side_effect=packets
        child.fileno.return_value=42
        with patch.object(socket,'SOCK_SEQPACKET',5,create=True), \
             patch.object(socket,'socketpair',return_value=(parent,child)), \
             patch.object(subprocess,'Popen') as spawn:
            a.enable()
            a.thread.join(2)
            self.assertFalse(a.thread.is_alive())
            self.assertEqual(spawn.call_args.kwargs['pass_fds'],(42,))
            self.assertEqual(spawn.call_args.args[0][-2:],['--capture','42'])
            spawn.return_value.wait.assert_called_once()
        return packets

    def test_empty_read_then_samples(self):
        a = Audio()
        source = Mock()
        source.sample_rate.return_value = 16000
        source.channel.return_value = 1
        source.record.side_effect = [b'', tone(480), RuntimeError()]
        packets=self.simulate(a,source)
        self.assertEqual(len(packets),2)
        self.assertEqual(json.loads(packets[0]),[a.updated,0])
        self.assertEqual(a.stage,'采样中断')
        self.assertGreater(a.updated, 0)
        self.assertEqual(a.failure, 'RuntimeError')
        source.finish.assert_called_once()

    def test_latest_result_expires_and_disconnect_clears_it(self):
        a=Audio()
        a.cue_enabled=True
        channel=Mock()
        def messages():
            yield b'[10.0,2.4]'
            self.assertEqual(a.sample(10.2),2.4)
            self.assertEqual(a.sample(11.1),0)
            yield b''
        channel.recv.side_effect=messages()
        with self.assertRaises(EOFError):a._listen(channel)
        a.disable()
        self.assertEqual(a.sample(10.3),0)

    def test_shutdown_before_open(self):
        api=Mock()
        child=Mock()
        with patch.dict('sys.modules',maix=types.SimpleNamespace(audio=api)), \
             patch('pineacam_app.monitor.sound.select.select',return_value=([child],[],[])):
            _capture(child)
        api.Recorder.assert_not_called()

    def test_stalled_reader_is_stopped_and_reaped(self):
        a=Audio()
        parent,child=MagicMock(),MagicMock()
        parent.recv.side_effect=[b'[10,2.4]',socket.timeout()]
        with patch.object(socket,'SOCK_SEQPACKET',5,create=True), \
             patch.object(socket,'socketpair',return_value=(parent,child)), \
             patch.object(subprocess,'Popen') as spawn, \
             patch('pineacam_app.monitor.sound.time.monotonic',side_effect=[9,10,14]):
            proc=spawn.return_value
            proc.wait.side_effect=[subprocess.TimeoutExpired('capture',.8),0]
            a.run()
            proc.kill.assert_called_once()
            self.assertEqual(proc.wait.call_count,2)
        self.assertEqual(a.status,'unavailable')
        self.assertEqual(a.failure,'TimeoutError')
        self.assertEqual(a.seconds,0)

    def test_sound_event_to_clip_before_and_after_consent(self):
        for late in (False, True):
            with TemporaryDirectory() as folder:
                r = Recorder(folder)
                watch, voice = Watch(), Voice()
                for i in range(400):
                    if i == (60 if late else 0):
                        self.assertFalse(r.frames)
                        r.control(dict(op='on', consent=True))
                        self.assertEqual(r.panel_status(), '等待触发')
                    t = i*.04
                    sound = voice.feed(tone(475+110*math.sin(i*.19))) > 0
                    sample, events = watch.update(t, [], sound=sound)
                    r.update(t, int(time.time()), events, sample['obs'], lambda: b'frame')
                    if i == 70:
                        self.assertEqual(r.panel_status(), '正在录制')
                r.jobs.join()
                self.assertEqual(r.panel_status(), '本次已存 1 段')
                clip, = r.listing()['items']
                self.assertEqual(clip['why'], ['sound'])
                if late:
                    self.assertEqual(clip['first'], 0)
                self.assertGreater(clip['last'], 9600)
                with r.open('/clip/'+clip['id']) as f:
                    self.assertEqual(len(f.readlines()), clip['count']+1)
                r.control(dict(op='off'))

    def test_silence_noise_and_constant_tones(self):
        rng=random.Random(911)
        for signal in (bytes(1280),tone(170),tone(490),tone(900),
                       array('h',(rng.randrange(-2000,2000) for _ in range(640))).tobytes()):
            a=Voice()
            for i in range(60):
                self.assertEqual(a.feed(signal),0)
        with self.assertRaises(ValueError):pitch(b'')
        self.assertAlmostEqual(pitch(tone(510)),510,delta=10)

    def test_sustained_modulation_and_clear(self):
        a=Voice()
        seq=[a.feed(tone(475+110*math.sin(i*.19))) for i in range(80)]
        self.assertFalse(any(seq[:45]))
        self.assertAlmostEqual(seq[-1],3.2)
        for i in range(13):a.feed(bytes(1280))
        self.assertEqual(a.duration,0)

    def test_board_opt_in(self):
        panel=Panel(Mock(width=Mock(return_value=640),height=Mock(return_value=480)),Mock(),Mock(),Mock())
        panel.audio=Mock(status='off')
        panel.change('mic',11)
        panel.audio.enable.assert_not_called()
        panel.change('confirm',18)  # The six-second consent window expired.
        panel.audio.enable.assert_not_called()
        panel.change('mic',20)
        panel.audio.enable.assert_not_called()
        panel.change('confirm',21)
        panel.audio.enable.assert_called_once()
        panel.audio.status='on'
        panel.change('mic',22)
        panel.audio.disable.assert_called_once()

    def test_release_on_error(self):
        a=Audio()
        self.assertIsNone(a.thread)
        source=Mock()
        source.sample_rate.return_value=16000
        source.channel.return_value=1
        source.record.side_effect=[bytes(5120),RuntimeError()]
        self.simulate(a,source)
        self.assertEqual(a.status,'unavailable')
        self.assertFalse(a.seconds)
        source.finish.assert_called_once()
        a.disable()
        self.assertEqual(a.status,'off')
