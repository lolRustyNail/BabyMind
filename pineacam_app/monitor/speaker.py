"""Safe, interruptible WAV playback for the camera speaker.

Audio playback always runs on a background thread so pose tracking and event
recording are never blocked. Only bounded 16 kHz mono 16-bit PCM WAV files are
accepted; samples are soft-limited before hitting the hardware codec.
"""
import io
import base64
import queue
import secrets
import threading
import time
import wave

SAMPLE_RATE = 16000
MAX_SECONDS = 180
MAX_BYTES = SAMPLE_RATE * 2 * MAX_SECONDS + 4096
DEFAULT_VOLUME = 60
CHUNK_FRAMES = 4000  # 0.25 s per chunk for responsive stop()


def parse_wav(raw):
    """Validate and extract mono 16 kHz 16-bit PCM bytes and duration."""
    if not isinstance(raw, (bytes, bytearray)) or not 44 <= len(raw) <= MAX_BYTES:
        raise ValueError('音频文件大小超出限制（最长 3 分钟）。')
    try:
        with wave.open(io.BytesIO(raw), 'rb') as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != SAMPLE_RATE:
                raise ValueError('仅支持 16kHz 单声道 16-bit WAV 音频。')
            frames = wf.getnframes()
            if not 0 < frames <= SAMPLE_RATE * MAX_SECONDS:
                raise ValueError('音频时长超出限制（1 秒至 3 分钟）。')
            pcm = wf.readframes(frames)
    except (wave.Error, EOFError):
        raise ValueError('无法解析 WAV 音频文件。') from None
    if len(pcm) != frames * 2:
        raise ValueError('WAV 音频数据不完整。')
    return pcm, frames / float(SAMPLE_RATE)


class Speaker:
    """Thread-safe audio player backed by maix.audio.Player (or an injected factory)."""

    def __init__(self, player_factory=None):
        self._factory = player_factory
        self._lock = threading.Lock()
        self._ops = threading.RLock()
        self._talk = None
        self._stop = threading.Event()
        self._thread = None
        self._state = 'idle'
        self._volume = DEFAULT_VOLUME
        self._duration = 0.0
        self._started = 0.0
        self._error = ''

    def _make_player(self, volume):
        if self._factory is not None:
            return self._factory(SAMPLE_RATE, volume)
        from maix import audio
        player = audio.Player(sample_rate=SAMPLE_RATE, format=audio.Format.FMT_S16_LE, channel=1)
        player.volume(volume)
        return player

    def status(self):
        with self._lock:
            remaining = 0.0
            if self._state == 'playing':
                remaining = max(0.0, self._duration - (time.monotonic() - self._started))
            return {
                'state': self._state,
                'intercom': True,
                'volume': self._volume,
                'duration': round(self._duration, 1),
                'remaining': round(remaining, 1),
                'error': self._error,
            }

    def stop(self):
        with self._ops:
            return self._stop_player()

    def _stop_player(self):
        with self._lock:
            self._stop.set()
            self._talk = None
            thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        with self._lock:
            if self._state in ('playing','talking'):
                self._state = 'idle'
                self._duration = 0.0
            return {
                'state': self._state,
                'volume': self._volume,
                'duration': 0.0,
                'remaining': 0.0,
                'error': self._error,
            }

    def play(self, raw, volume=DEFAULT_VOLUME):
        pcm, duration = parse_wav(raw)
        with self._ops:
            return self._play(pcm, duration, volume)

    def _play(self, pcm, duration, volume):
        try:
            vol = int(volume)
        except (TypeError, ValueError):
            vol = DEFAULT_VOLUME
        vol = max(0, min(100, vol))
        self.stop()
        stop_event = threading.Event()
        with self._lock:
            self._stop = stop_event
            self._volume = vol
            self._duration = duration
            self._started = time.monotonic()
            self._state = 'playing'
            self._error = ''
            thread = threading.Thread(target=self._run, args=(pcm, vol, stop_event),
                                      name='bm-speaker', daemon=True)
            self._thread = thread
            thread.start()
        return self.status()

    def intercom(self, data):
        with self._ops:
            op = data.get('op')
            if op == 'start':
                vol = data.get('volume')
                if type(vol) is not int or not 0 <= vol <= 100:
                    raise ValueError('无效音量')
                with self._lock:
                    if self._state in ('playing', 'talking'):
                        raise BlockingIOError('扬声器正在使用')
                    key = secrets.token_hex(16)
                    chunks = queue.Queue(maxsize=5)
                    self._talk = [key, chunks, 0]
                    self._state, self._volume, self._error = 'talking', vol, ''
                    self._duration = 0
                    self._stop = threading.Event()
                    self._thread = threading.Thread(target=self._speak, args=(chunks, vol, self._stop),
                                                    name='bm-intercom', daemon=True)
                    self._thread.start()
                return dict(id=key)
            with self._lock:
                session = self._talk
                if session is None or data.get('id') != session[0]:
                    raise LookupError('对讲已结束')
                if op == 'push':
                    if type(data.get('seq')) is not int or data['seq'] != session[2]:
                        raise ValueError('音频顺序异常')
                    pcm = base64.b64decode(data.get('pcm',''), validate=True)
                    if not 2 <= len(pcm) <= 8000 or len(pcm)%2:
                        raise ValueError('音频格式异常')
                    if session[1].full():
                        raise BlockingIOError('音频积压')
                    session[1].put_nowait(pcm)
                    session[2] += 1
                    return dict(ok=True)
                if op == 'finish':
                    if session[1].full():
                        raise BlockingIOError('音频积压')
                    session[1].put_nowait(None)
                    self._talk = None
                    return dict(ok=True)
                if op != 'cancel':
                    raise ValueError('无效操作')
            return self.stop()

    def _speak(self, chunks, volume, stop):
        player = None
        deadline = time.monotonic()+31
        expires = time.monotonic()+2
        played = 0
        error = ''
        try:
            player = self._make_player(volume)
            while not stop.is_set() and time.monotonic() < min(deadline,expires):
                try:
                    pcm = chunks.get(timeout=.1)
                except queue.Empty:
                    continue
                if pcm is None:
                    stop.wait(.12)
                    break
                if stop.is_set() or played+len(pcm)>SAMPLE_RATE*2*30:
                    break
                played += len(pcm)
                started = time.monotonic()
                expires = started+1.5
                player.play(pcm)
                stop.wait(max(0, len(pcm)/(2*SAMPLE_RATE) - (time.monotonic()-started) - .005))
        except Exception as exc:
            error = '扬声器异常 · ' + type(exc).__name__
        finally:
            if player is not None:
                try:player.reset()
                except Exception:pass
            with self._lock:
                if self._stop is stop:
                    self._talk = None
                    self._error = error
                    self._state = 'error' if error else 'idle'

    def _run(self, pcm, volume, stop_event):
        player = None
        step = CHUNK_FRAMES * 2
        try:
            player = self._make_player(volume)
            for pos in range(0, len(pcm), step):
                if stop_event.is_set():
                    break
                chunk = pcm[pos:pos + step]
                started = time.monotonic()
                player.play(chunk)
                if not stop_event.is_set():
                    sleep_s = (len(chunk) / 2.0) / SAMPLE_RATE
                    stop_event.wait(max(0, sleep_s - (time.monotonic()-started)))
            if not stop_event.is_set():
                stop_event.wait(0.25)
        except Exception as exc:
            with self._lock:
                if self._stop is stop_event:
                    self._state = 'error'
                    self._error = str(exc)[:120] or '扬声器播放失败'
                    self._duration = 0.0
            return
        finally:
            if player is not None:
                try:
                    reset = getattr(player, 'reset', None)
                    if callable(reset):
                        reset()
                except Exception:
                    pass
        with self._lock:
            if self._stop is stop_event:
                self._state = 'idle'
                self._duration = 0.0
