"""Ephemeral, foreground-only voice exchange and non-musical ambient sound."""
from array import array
import base64
import io
import random
import re
import sys
import threading
import time
import wave

from .device import DeviceError

RATE = 16000


def volume(n):
    if type(n) is not int or not 0 <= n <= 100:
        raise ValueError('音量需要在 0 到 100 之间。')
    return n


def ambience(kind, seconds):
    """Generate a bounded mono PCM sound with gradual attack and release."""
    if kind not in ('rain','wind') or type(seconds) is not int or seconds not in (15,30,60):
        raise ValueError('无效的安抚声或时长。')
    rng = random.Random(841)
    data = array('h',rng.randbytes(seconds*RATE*2))
    previous = 0
    smoothing = 3 if kind == 'wind' else 1
    ramp = RATE//2
    for i, sample in enumerate(data):
        previous += (sample - previous) >> smoothing
        value = previous >> 2
        if i < ramp or i >= len(data)-ramp:
            value = int(value * min(i,len(data)-1-i) / ramp)
        data[i] = value
    if sys.byteorder != 'little':
        data.byteswap()
    out = io.BytesIO()
    with wave.open(out,'wb') as wav:
        wav.setparams((1,2,RATE,0,'NONE','not compressed'))
        wav.writeframes(data.tobytes())
    return out.getvalue()


class DemoStream:
    """Synthetic noise for demo playback, no microphone access."""
    def __init__(self):
        self.rng = random.Random(714)

    def read(self, size):
        time.sleep(size/(RATE*2))
        return array('h',(v*6-768 for v in self.rng.randbytes(size//2))).tobytes()

    def close(self):
        pass


class Intercom:
    def __init__(self, service):
        self.host = service
        self._talk_lock = threading.Lock()
        self._session = None

    def _current(self, epoch):
        service = self.host
        with service._lock:
            device, snap = service._online()
            if type(epoch) is not int:
                raise ValueError('epoch')
            service._check_device_locked(device,epoch)
            if service._parked() or service._stop.is_set():
                raise DeviceError('paused','请恢复看护窗口后重试。',409)
            return device

    def listen(self, body):
        if set(body) != {'consent','epoch'} or body['consent'] is not True:
            raise ValueError('请手动确认听音。')
        epoch = body['epoch']
        device = self._current(epoch)
        source = device.listen()
        try:
            if self._current(epoch) is not device:
                raise DeviceError('stale', '相机连接已变化，已结束旧音频会话。', 409)
        except Exception:
            source.close()
            raise
        return source, epoch

    @staticmethod
    def _cancel_old(device, key):
        # A session already opened on the old target can only be cancelled
        # against that captured target and identifier. Never replay PCM.
        try:
            device.talk(dict(op='cancel', id=key))
        except Exception:
            pass

    def retire(self, device, epoch):
        # Called after the service changes epoch, without its shared lock.
        # An in-flight talk request performs its own post-I/O epoch check.
        if device is None:
            return
        def retire_old():
            with self._talk_lock:
                session = self._session
                if not session or session[0] != epoch or session[2] is not device:
                    return
                self._session = None
            self._cancel_old(device, session[1])
        threading.Thread(target=retire_old, name='retire-intercom', daemon=True).start()

    def active(self, epoch):
        service = self.host
        with service._lock:
            return (service._device_epoch == epoch and service.snapshot['online']
                    and not service._parked() and not service._stop.is_set())

    def talk(self, body):
        op = body.get('op')
        epoch = body.get('epoch')
        with self._talk_lock:
            device = self._current(epoch)
            if op == 'start':
                if set(body) != {'op','volume','epoch','consent'} or body['consent'] is not True:
                    raise ValueError('请按住对讲键。')
                level = volume(body['volume'])
                if self._session and self._session[0] != epoch:
                    old_epoch, old_key, old_device = self._session
                    self._session = None
                    self._cancel_old(old_device, old_key)
                    device = self._current(epoch)
                result = device.talk(dict(op=op,volume=level))
                key = result.get('id')
                if not isinstance(key,str) or not re.fullmatch('[a-f0-9]{32}',key):
                    raise DeviceError('device','相机未确认对讲。',502)
                try:
                    with self.host._lock:
                        if self._current(epoch) is not device:
                            raise DeviceError('stale', '相机连接已变化，已结束旧音频会话。', 409)
                        self._session = (epoch,key,device)
                except Exception:
                    self._cancel_old(device, key)
                    raise
                return dict(id=key)
            if op not in ('push','finish','cancel') or self._session != (epoch,body.get('id'),device):
                raise DeviceError('stale','本次对讲已结束。',409)
            data = dict(op=op,id=body['id'])
            if op == 'push':
                if (set(body) != {'op','id','epoch','seq','pcm'} or type(body['seq']) is not int
                        or not 0 <= body['seq'] < 300 or not isinstance(body['pcm'],str)):
                    raise ValueError('pcm')
                pcm = base64.b64decode(body['pcm'],validate=True)
                if not 2 <= len(pcm) <= 8000 or len(pcm)%2:
                    raise ValueError('pcm')
                data.update(seq=body['seq'],pcm=body['pcm'])
            elif set(body) != {'op','epoch','id'}:
                raise ValueError('talk')
            try:
                result = device.talk(data)
            except Exception:
                if not self.active(epoch):
                    self._session = None
                    self._cancel_old(device, body['id'])
                raise
            if op != 'push':
                self._session = None
            elif not self.active(epoch):
                self._session = None
                self._cancel_old(device, body['id'])
                raise DeviceError('stale', '相机连接已变化，已结束旧音频会话。', 409)
            return result

    def soothe(self, body):
        if set(body) != {'kind','seconds','volume','epoch','confirm'} or body['confirm'] is not True:
            raise ValueError('请确认安抚播放。')
        level = volume(body['volume'])
        self._current(body['epoch'])
        wav = ambience(body['kind'], body['seconds'])
        device = self._current(body['epoch'])
        return device.audio_play(wav,level)
