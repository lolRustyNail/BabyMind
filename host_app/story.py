"""Bedtime story generation and local VoxCPM2 voice-cloning adapter.

Privacy boundary:
- Parent reference audio stays strictly on this PC under the local config dir
  and can be deleted at any time. It is never uploaded to any cloud service.
- Story text generation optionally uses MAP's MiniCPM5 text models through the
  existing consent/key boundary, or works offline with built-in templates.
"""
import base64
import secrets
import importlib.util
import io
import json
import math
import os
import re
import struct
import threading
import wave
from pathlib import Path

from .ai.types import AIError, MAP_ORIGIN, TEXT_MODELS, LOCAL_MODEL


def _config_dir():
    from pineacam_app.monitor import board_link
    return board_link.config_path().parent

SAMPLE_RATE = 16000
MAX_STORY_CHARS = 500


def story_body(content, finish=None):
    """Accept only final answer text. Never narrate a model's internal reasoning."""
    if finish == 'length':
        raise AIError('story_length')
    if finish == 'content_filter':
        raise AIError('story_blocked')
    if isinstance(content, list):
        content = ''.join(part['text'] for part in content if isinstance(part, dict)
                          and part.get('type') in ('text', 'output_text') and isinstance(part.get('text'), str))
    text = content if isinstance(content, str) else ''
    text = re.split(r'</think\s*>', text, flags=re.I)[-1]
    text = re.split(r'<think\s*>', text, flags=re.I)[0].strip()
    if not text:
        raise AIError('story_empty')
    if len(text) > MAX_STORY_CHARS:
        raise AIError('story_length')
    return text


MAX_REF_BYTES = 10 * 1024 * 1024  # 10 MB

TEMPLATES = (
    {
        'id': 'moon-bear',
        'title': '小熊找月亮',
        'text': (
            '夜深了，小熊打了一个大大的哈欠，爬上软软的小床。'
            '窗外的月亮悄悄探出圆圆的脑袋，对小熊眨了眨眼睛。'
            '月亮说：“小熊，你今天乖乖吃饭、乖乖玩耍，现在该闭上眼睛休息啦。”'
            '小熊抱着毛绒毯子，听着微风轻轻吹过树叶的声音，呼吸慢慢变得平稳。'
            '晚安，小熊；晚安，月亮；晚安，最爱的宝贝。'
        ),
    },
    {
        'id': 'little-cloud',
        'title': '飘呀飘的小云朵',
        'text': (
            '天上有朵软绵绵的小白熊云朵，飘呀飘，飘过绿绿的山坡，又飘过安静的屋顶。'
            '它把一缕温柔的星光折成小被子，轻轻盖在熟睡的小兔子和宝宝身上。'
            '风儿唱着轻轻的摇篮曲，呼啦啦，呼啦啦，世界变得又暖又安静。'
            '宝贝闭上眼睛，和小云朵一起做个甜甜的梦吧。晚安。'
        ),
    },
    {
        'id': 'sleepy-train',
        'title': '晚安小火车',
        'text': (
            '呜——呜——，蓝色的晚安小火车出发啦。'
            '第一站是小星星站，接上了困得眯眼睛的小星星。'
            '第二站是软枕头站，所有的小玩具都乖乖排好队睡着了。'
            '最后一站是美梦站，小火车放慢脚步，轻轻停在宝贝的小床边。'
            '现在，安心睡吧，爸爸妈妈一直在身边。'
        ),
    },
)


def _normalize_to_wav16(samples, sr):
    """Convert float/int mono numpy array or list of samples to 16 kHz S16_LE WAV bytes."""
    try:
        import numpy as np
        from scipy.signal import resample_poly
        arr = np.asarray(samples, dtype=np.float32)
        if arr.ndim > 1:
            arr = arr.mean(axis=-1)
        if sr != SAMPLE_RATE and len(arr) > 0:
            g = math.gcd(int(sr), SAMPLE_RATE)
            arr = resample_poly(arr, SAMPLE_RATE // g, int(sr) // g)
        # Soft peak normalization to 0.85 to avoid clipping or sudden loudness.
        peak = float(np.max(np.abs(arr))) if len(arr) else 0.0
        if peak > 1e-4:
            arr = arr * min(1.0, 0.85 / peak)
        pcm = np.clip(arr * 32767.0, -32768.0, 32767.0).astype(np.int16).tobytes()
    except ImportError:
        if sr != SAMPLE_RATE:
            raise RuntimeError('缺少音频重采样依赖，请安装 requirements-voice.txt。') from None
        # Already 16 kHz, e.g. the built-in test chime.
        vals = [max(-1.0, min(1.0, float(x))) for x in samples]
        buf = bytearray()
        for v in vals:
            buf.extend(struct.pack('<h', int(v * 26000)))
        pcm = bytes(buf)
    out = io.BytesIO()
    with wave.open(out, 'wb') as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return out.getvalue()


def make_chime_wav(seconds=1.6):
    """Gentle lullaby chime WAV used as a safe fallback for audio pipeline testing."""
    notes = (523.25, 659.25, 783.99, 659.25)
    total = int(SAMPLE_RATE * seconds)
    per = max(1, total // len(notes))
    samples = []
    for i in range(total):
        freq = notes[min(len(notes) - 1, i // per)]
        local = i % per
        env = min(1.0, local / 400.0) * min(1.0, (per - local) / 900.0)
        samples.append(0.35 * env * math.sin(2.0 * math.pi * freq * i / SAMPLE_RATE))
    return _normalize_to_wav16(samples, SAMPLE_RATE)


def parse_ref_wav_info(raw):
    """Validate uploaded reference WAV (for cloning) and return metadata."""
    if not isinstance(raw, (bytes, bytearray)) or not 44 <= len(raw) <= MAX_REF_BYTES:
        raise ValueError('参考录音大小需在 10 MB 以内。')
    try:
        with wave.open(io.BytesIO(raw), 'rb') as wf:
            ch, sw, sr, frames = wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), wf.getnframes()
            if ch not in (1, 2) or sw not in (2, 3, 4) or sr < 8000 or frames <= 0:
                raise ValueError('参考录音需为有效 WAV 文件（建议 16kHz 单声道 5–15 秒）。')
            dur = frames / float(sr)
            if dur < 1.0 or dur > 60.0:
                raise ValueError('参考录音时长需在 1 秒至 60 秒之间（建议 5–15 秒）。')
            if len(wf.readframes(frames)) != frames * ch * sw:
                raise ValueError('参考录音的 WAV 音频数据不完整。')
            return {'duration': round(dur, 1), 'sampleRate': sr, 'channels': ch}
    except (wave.Error, EOFError):
        raise ValueError('无法识别该 WAV 文件，请重新录制或转换后上传。') from None


class StoryManager:
    """Manages local parent reference voice, VoxCPM2 synthesis and story text."""

    def __init__(self, directory=None, demo=False, synthesizer=None):
        self.demo = bool(demo)
        self.directory = Path(directory) if directory else (_config_dir() / ('story-demo' if self.demo else 'story'))
        self.ref_path = self.directory / 'parent_ref.wav'
        self._lock = threading.Lock()
        self._synthesizer = synthesizer
        self._vox_model = None
        self._last_wav = None
        self._last_meta = None

    def voxcpm_available(self):
        return self._synthesizer is not None or importlib.util.find_spec('voxcpm') is not None

    def voice_status(self):
        exists = self.ref_path.is_file()
        meta = {'exists': exists, 'engine': 'VoxCPM2', 'available': self.voxcpm_available(),
                'installHint': 'pip install -r requirements-voice.txt（需本机 NVIDIA 显卡 ≥8GB 显存）'}
        if exists:
            try:
                info = parse_ref_wav_info(self.ref_path.read_bytes())
                meta.update(info)
            except (OSError, ValueError):
                meta['exists'] = False
        return meta

    def save_voice(self, wav_bytes):
        info = parse_ref_wav_info(wav_bytes)
        with self._lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            tmp = self.ref_path.with_suffix('.tmp')
            tmp.write_bytes(bytes(wav_bytes))
            os.replace(tmp, self.ref_path)
        return dict(self.voice_status(), **info)

    def delete_voice(self):
        with self._lock:
            try:
                self.ref_path.unlink(missing_ok=True)
            except OSError:
                raise RuntimeError('无法删除参考录音，请检查文件占用情况。') from None
            if (self._last_meta or {}).get('mode') == 'clone':
                self._last_wav = self._last_meta = None
        return self.voice_status()

    def import_story(self, encoded):
        from pineacam_app.monitor.speaker import parse_wav
        if not isinstance(encoded, str):
            raise ValueError('请选择 WAV 文件。')
        wav = base64.b64decode(encoded, validate=True)
        _, duration = parse_wav(wav)
        meta = dict(mode='file',engine='本地故事录音',duration=round(duration,1),
                    bytes=len(wav),audioId=secrets.token_hex(12))
        with self._lock:
            self._last_wav, self._last_meta = wav, meta
        return meta.copy()

    def generate_text(self, theme, ai_service=None, model=None, *, cloud_confirmed=False, provider=None):
        if not isinstance(theme, str) or not theme.strip() or len(theme.strip()) > 60:
            raise ValueError('请输入 1 至 60 字的故事主题。')
        theme = theme.strip()
        prompt = (
            f'请用温柔、缓慢、适合睡前朗读的中文，围绕主题「{theme}」写一个 120 到 200 字的睡前小故事。'
            '不要出现恐怖、紧张或刺激性情节，结尾轻声说晚安。直接输出故事正文，不要标题。'
        )
        if provider == 'local':
            from pineacam_app.monitor import vision
            if not vision.BUSY.acquire(blocking=False):
                raise AIError('busy')
            try:
                with vision.model_session() as ask:
                    text = ask(None, prompt, max_tokens=384, timeout=90).strip()
            except Exception:
                raise AIError('provider_unavailable') from None
            finally:
                vision.BUSY.release()
            return dict(title=theme,text=story_body(text),source='本机 · '+LOCAL_MODEL,simulated=False)
        if provider not in (None, 'template', 'map'):
            raise AIError('unsupported')
        if provider == 'map':
            if self.demo or ai_service is None or not ai_service.settings.cloud:
                raise AIError('cloud_disabled')
            if cloud_confirmed is not True or 'text' not in ai_service.settings.scopes:
                raise AIError('consent_required')
        model = model or TEXT_MODELS[-1]
        if model not in TEXT_MODELS:
            raise ValueError('仅支持 MiniCPM5-1B 或 MiniCPM5-2B 生成故事。')
        if provider != 'map':
            # Offline fallback template tailored with the user's theme.
            text = (
                f'夜晚真安静呀，今天我们来听一个关于「{theme}」的小故事。'
                f'月光轻轻洒在小床边，小宝贝抱紧软软的小毯子。'
                f'在甜甜的梦里，「{theme}」带着温柔的星星和微笑，陪着宝贝慢慢进入香甜的梦乡。'
                f'晚安，宝贝。'
            )
            return {'title': f'{theme}（离线模板）', 'text': text,
                    'source': '本地模板', 'simulated': False}
        key = ai_service.keys.read()
        if not key:
            raise AIError('no_key')
        import http.client
        from urllib.parse import urlsplit
        parsed = urlsplit(MAP_ORIGIN)
        body = json.dumps({
            'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'temperature': 0.7,
            'max_tokens': 2048,
        }, ensure_ascii=False).encode('utf-8')
        conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=60)
        try:
            conn.request('POST', '/v1/chat/completions', body=body, headers={
                'Authorization': 'Bearer ' + key,
                'Content-Type': 'application/json',
            })
            resp = conn.getresponse()
            raw = resp.read(65536)
            if resp.status != 200:
                raise AIError({401:'auth',403:'auth',404:'model_not_found',429:'rate_limited',
                               504:'story_timeout'}.get(resp.status,'provider_error'))
            try:
                choice = json.loads(raw)['choices'][0]
                text = story_body(choice['message'].get('content'), choice.get('finish_reason'))
            except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                raise AIError('story_empty') from None
            return {'title': theme, 'text': text, 'source': f'MAP · {model}', 'simulated': False}
        except TimeoutError:
            raise AIError('story_timeout') from None
        except OSError:
            raise AIError('network') from None
        except AIError:
            raise
        except Exception:
            raise AIError('provider_error') from None
        finally:
            conn.close()

    def _load_voxcpm(self):
        if self._vox_model is None:
            local = os.environ.get('BABYMIND_VOX_MODEL')
            if os.environ.get('BABYMIND_VOX_STREAM') == '1':
                if not local:
                    raise RuntimeError('分批加载需要设置 BABYMIND_VOX_MODEL 指向本地权重目录。')
                from .voice_loader import load_local
                self._vox_model = load_local(local)
            else:
                from voxcpm import VoxCPM
                self._vox_model = VoxCPM.from_pretrained(
                    local or 'openbmb/VoxCPM2', load_denoiser=False, optimize=False)
        return self._vox_model

    def synthesize(self, text, mode='clone', voice_desc='温柔缓慢、轻声细语的睡前讲故事声音'):
        if not isinstance(text, str) or not text.strip():
            raise ValueError('请输入要合成的故事文本。')
        text = text.strip()[:MAX_STORY_CHARS]
        if mode not in ('clone', 'design', 'chime'):
            raise ValueError('不支持的合成模式。')
        if mode == 'chime':
            wav = make_chime_wav(1.8)
            meta = {'mode': 'chime', 'engine': '轻柔测试音', 'duration': 1.8, 'bytes': len(wav), 'audioId':secrets.token_hex(12)}
            with self._lock:
                self._last_wav, self._last_meta = wav, meta
            return dict(meta, wavBase64=base64.b64encode(wav).decode('ascii'))

        ref = str(self.ref_path) if mode == 'clone' and self.ref_path.is_file() else None
        if mode == 'clone' and not ref:
            raise ValueError('请先上传 5–15 秒家长参考录音，或改用「声音设计」模式。')

        if self._synthesizer is not None:
            wav = self._synthesizer(text, mode, ref, voice_desc)
            meta = {'mode': mode, 'engine': 'VoxCPM2（注入）', 'bytes': len(wav), 'audioId':secrets.token_hex(12)}
            with self._lock:
                self._last_wav, self._last_meta = wav, meta
            return dict(meta, wavBase64=base64.b64encode(wav).decode('ascii'))

        if not self.voxcpm_available():
            raise RuntimeError('本机尚未安装 VoxCPM2。请先在终端运行：pip install -r requirements-voice.txt')

        with self._lock:
            model = self._load_voxcpm()
            # VoxCPM2 zero-shot cloning takes a reference without a transcript.
            # Audio continuation would require both prompt_wav_path and prompt_text.
            description = voice_desc.strip()
            script = f'({description}){text}' if description else text
            if mode == 'clone':
                if not ref or not self.ref_path.is_file():
                    raise ValueError('参考录音已删除，请重新选择。')
                wav_arr = model.generate(text=script, reference_wav_path=ref)
            else:
                wav_arr = model.generate(text=script)
            sr = int(model.tts_model.sample_rate)
            wav = _normalize_to_wav16(wav_arr, sr)
            with wave.open(io.BytesIO(wav), 'rb') as wf:
                dur = round(wf.getnframes() / float(SAMPLE_RATE), 1)
            meta = {'mode': mode, 'engine': 'VoxCPM2（本机离线）', 'duration': dur, 'bytes': len(wav), 'audioId':secrets.token_hex(12)}
            self._last_wav, self._last_meta = wav, meta
            return dict(meta, wavBase64=base64.b64encode(wav).decode('ascii'))

    def last_wav(self):
        with self._lock:
            return self._last_wav, dict(self._last_meta or {})
