"""MAP adapter. Response text never crosses into the UI as a free-form assertion."""
import json
import re
import time

from .gate import MODELS_PATH, REVIEW_PATH, encode_body
from .transport import Transport
from .types import AIError, MAP_TIMEOUT, MAX_RESPONSE, TEXT_MODELS, VISION_MODELS

POSE = {'front': '面部朝向镜头', 'side': '头偏向一侧', 'away': '背向镜头', 'unknown': ''}
HANDS = {'near': '手靠近面部', 'up': '手臂抬起', 'down': '手臂在身体旁', 'unknown': ''}
OBJECT = {'blanket': '织物', 'toy': '玩具', 'hand': '手',
          'other': '物体', 'none': '', 'unknown': '物体'}
FRAME_FIELDS = {'index', 'pose', 'hands', 'face', 'object'}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AIError('invalid_response')
        result[key] = value
    return result


def _decode(raw, strip_fence=False):
    if not isinstance(raw, (str, bytes)) or len(raw) > MAX_RESPONSE:
        raise AIError('invalid_response')
    if strip_fence and isinstance(raw, str):
        text = raw.strip()
        match = re.fullmatch(r'```(?:json)?\s*\r?\n(.*?)\r?\n```', text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            raw = match.group(1).strip()
    try:
        result = json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise AIError('invalid_response') from None
    if not isinstance(result, dict):
        raise AIError('invalid_response')
    return result


def _message(data, model):
    if data.get('model', model) != model:
        raise AIError('invalid_response')
    try:
        text = data['choices'][0]['message']['content']
    except (KeyError, TypeError, IndexError):
        raise AIError('invalid_response') from None
    if not isinstance(text, str) or not text.strip():
        raise AIError('invalid_response')
    return text


def _tokens(data):
    usage = data.get('usage')
    count = usage.get('total_tokens') if isinstance(usage, dict) else None
    return count if type(count) is int and 0 <= count <= 10**7 else 0


def _note(row, index):
    if (not isinstance(row, dict) or set(row) != FRAME_FIELDS or type(row['index']) is not int
            or row['index'] != index or not all(type(v) is str for k, v in row.items() if k != 'index')
            or row['pose'] not in POSE or row['hands'] not in HANDS or row['object'] not in OBJECT
            or row['face'] not in ('V', 'B', 'U')):
        raise AIError('invalid_response')
    state = row['face']
    if state == 'B' and row['object'] == 'none':
        state = 'U'
    # A face that is not squarely toward the camera cannot count as clearly visible,
    # even if the model ignored the prompt and returned V for a side-turned head.
    if state == 'V' and (row['pose'] != 'front' or row['object'] not in ('none', 'unknown')):
        state = 'U'
    parts = [POSE[row['pose']], HANDS[row['hands']]]
    parts.append({'V': '这一帧能看到口鼻区域', 'U': '口鼻区域看不清',
                  'B': OBJECT[row['object']] + '可能挡住了镜头里的口鼻区域'}[state])
    return '，'.join(p for p in parts if p) + '。', state


def parse_review(data, preview):
    from pineacam_app.monitor.vision import face_review

    result = _decode(_message(data, preview.model), strip_fence=True)
    frames = result.get('frames')
    best = result.get('highlight')
    if (set(result) != {'frames', 'highlight'} or not isinstance(frames, list)
            or len(frames) != len(preview.frames) or type(best) is not int or not 0 <= best <= len(frames)):
        raise AIError('invalid_response')
    notes, states = zip(*(_note(row, i) for i, row in enumerate(frames, 1)))
    offsets = [f.offset for f in preview.frames]
    face = face_review(lambda state, prompt: state, states, offsets)
    middle = min(range(len(offsets)), key=lambda i: abs(offsets[i]))
    chosen = {0, middle, len(offsets) - 1}
    if face['focus'] is not None:
        chosen.add(face['focus'])
    summary = '  '.join(f'{offsets[i]/1000:+.1f} 秒 · {notes[i]}' for i in sorted(chosen))
    return dict(notes=list(notes), offsets=offsets, face=face, summary=summary,
                highlight=best - 1 if best and 'B' not in states else None)


def _error(status):
    if 300 <= status < 400:
        return 'redirect'
    return {401: 'auth', 403: 'auth', 404: 'model_not_found', 408: 'timeout',
            413: 'too_large', 429: 'rate_limited', 504: 'timeout'}.get(status, 'provider_error')


class MapProvider:
    def __init__(self, limits, transport=None, clock=time.monotonic):
        self.limits = limits
        self.transport = transport or Transport()
        self.clock = clock

    def _request(self, job, path, body, gate, counts):
        deadline = self.clock() + MAP_TIMEOUT

        def authorize():
            job.check()
            if self.clock() >= deadline:
                raise AIError('timeout')
            key = gate(job, True)
            counts.dispatched(body, job.preview)
            return key

        for attempt in range(2):
            job.check()
            gate(job, False)
            self.limits.consume()
            remaining = deadline - self.clock()
            if remaining <= 0:
                raise AIError('timeout')
            try:
                reply = self.transport.request(path, body, job, authorize, remaining)
            except TimeoutError:
                raise AIError('timeout') from None
            except OSError:
                raise AIError('network') from None
            job.check()
            if self.clock() >= deadline:
                raise AIError('timeout')
            if reply.status == 200:
                if len(reply.body) > MAX_RESPONSE:
                    raise AIError('too_large')
                return _decode(reply.body)
            # Only retry on explicit, short server backoff. Never resend on a
            # timeout or ambiguous failure where the provider may have billed it.
            delay = reply.retry_after.strip()
            if (attempt or reply.status not in (429, 503) or not re.fullmatch(r'[0-9]|10', delay)
                    or int(delay) >= deadline - self.clock()):
                raise AIError(_error(reply.status))
            if job.cancel.wait(int(delay)):
                raise AIError('cancelled')
        raise AIError('provider_error')

    def run(self, job, gate, counts):
        if job.model not in VISION_MODELS:
            raise AIError('unsupported')
        if job.task == 'models':
            data = self._request(job, MODELS_PATH, None, gate, counts)
            rows = data.get('data')
            if not isinstance(rows, list) or any(not isinstance(r, dict) or
                                                not isinstance(r.get('id'), str) for r in rows):
                raise AIError('invalid_response')
            found = {r['id'] for r in rows}
            # Unknown names are not rendered or selected as vision models.
            models = [dict(id=m, modalities=['text', 'image'] if m in VISION_MODELS else ['text'],
                           supportsReview=m in VISION_MODELS)
                      for m in VISION_MODELS + TEXT_MODELS if m in found]
            return dict(models=models, selectedAvailable=job.model in found)
        if job.task == 'test':
            body = encode_body(dict(model=job.model, messages=[dict(role='user', content='ping')],
                                    max_tokens=1, stream=False))
        elif job.task == 'clip_review' and job.preview:
            body = job.preview.body
        else:
            raise AIError('preview_required')
        data = self._request(job, REVIEW_PATH, body, gate, counts)
        job.check()
        counts.tokens = _tokens(data)
        if job.task == 'test':
            _message(data, job.model)
            return dict(ok=True, message='已收到 MAP 的测试响应。')
        return parse_review(data, job.preview)
