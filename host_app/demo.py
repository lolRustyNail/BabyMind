"""Synthetic camera used by the PC app's demo mode and tests.

No real camera or network is contacted. Care records use the device-side
carelog rules against a throwaway temporary database so the demo behaves
exactly like the camera; everything is removed when the demo closes.
"""
import base64
from collections import Counter
import io
import json
import math
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pineacam_app.monitor import carelog, questions

from .device import DeviceError

OFFSET = 28800  # UTC+8, same day boundaries as the device
TZ8 = timezone(timedelta(seconds=OFFSET))
_TINY_JPEG = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////'
    '2wBDAf//////////////////////////////////////////////////////////////////////////////////////wAARCAABAAEDASIAAhEBAxEB/8QAFQABAQAAAAAA'
    'AAAAAAAAAAAAAAAAAAn/xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oADAMBAAIQAxAAAAF//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABBQJ//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAwEBPwF//8QAFBEBAAAAAAAAAAAAAAAAAAAAAP/aAAgBAgEBPwF//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQAGPwJ//8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPyF//9oADAMBAAIAAwAAABD/xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAEDAQE/EB//xAAUEQEAAAAAAAAAAAAAAAAAAAAA/9oACAECAQE/EB//xAAUEAEAAAAAAAAAAAAAAAAAAAAA/9oACAEBAAE/EB//2Q==')


def _day_start(now):
    return int(now) - (int(now) + OFFSET) % 86400


def _version_score(elapsed):
    return round(24 + 6 * math.sin(elapsed / 5), 1)


class _SilentPlayer:
    def play(self, data):
        pass

    def reset(self):
        pass


class DemoDevice:
    demo = True
    version = '0.3.2-demo'
    host = 'demo'

    def __init__(self, now=None):
        self.started = time.time() if now is None else float(now)
        self._tmp = tempfile.TemporaryDirectory(prefix='babymind-demo-')
        self.db = str(Path(self._tmp.name) / 'care.db')
        carelog.init(self.db)
        self._clip_cache = {}
        self._clip_specs = self._build_clips()
        self._roi = [180, 209, 383, 579]
        self._recording = True
        from pineacam_app.monitor.speaker import Speaker
        self._speaker = Speaker(player_factory=lambda sr, vol: _SilentPlayer())
        self._seed()

    # --- lifecycle -----------------------------------------------------
    def close(self):
        self._speaker.stop()
        self._tmp.cleanup()

    # --- device API ----------------------------------------------------
    def health(self):
        elapsed = time.time() - self.started
        return dict(tick=time.monotonic(), fps=round(42.6 + math.sin(elapsed / 9) * 1.1, 1),
                    version=self.version, thumbnail_ok=True, age=0.06)

    def state(self):
        now = time.time()
        elapsed = now - self.started
        span = max(1, int(now) - _day_start(now))
        body = max(0, span // 75)
        today = dict(body=body, head=max(1, body // 3), hand=max(1, body // 4),
                     handL=max(1, int(body * 0.8)), handR=max(1, int(body * 0.95)),
                     legL=max(1, body // 5), legR=max(1, body // 6),
                     turnL=max(1, body // 45), turnR=max(0, body // 60),
                     nearL=max(1, body // 70), nearR=max(0, body // 90), multi=0)
        score = _version_score(elapsed)
        obs = dict(face='clear', posture='front', near=[], turn=None,
                   limbs=[dict(hand=0.12, leg=0.08), dict(hand=0.18, leg=0.07)],
                   score=score, curve=[round(20 + 10 * math.sin(i / 7), 1) for i in range(40)],
                   active=['handR'] if math.sin(elapsed / 4) > 0.2 else [],
                   track='single', view='ok', visibility='landmarks',
                   quiet_seconds=0, flags=[], audio='off', sound_seconds=0)
        recent = self._recent(now)
        return dict(now=int(now), tick=time.monotonic(), age=0.06, fps=42.4,
                    version=self.version, thumbnail_ok=True, inside=True, people=1,
                    points=self._pose(elapsed), roi=self._roi.copy(), today=today, obs=obs,
                    recent=recent, trend=[])

    @staticmethod
    def _pose(t):
        # Synthetic COCO-17, with a changing head angle, waving and leg flexion.
        turn = 21 * math.sin(t * 1.4)
        p = [[320+turn, 172], [346+turn*.8, 154], [294+turn*.8, 154],
             [387, 167], [253, 167], [378, 246], [262, 246],
             None, None, None, None, [367, 392], [273, 392], None, None, None, None]
        for side in (0, 1):
            sign = 1-2*side
            def joint(parent, length, angle):
                x,y = p[parent+side]
                return [x+sign*length*math.sin(angle), y+length*math.cos(angle)]
            wave = math.sin(t*2.5+side*2.8)
            kick = math.cos(t*2+side*math.pi)
            p[7+side] = joint(5, 74, 1.0+.45*wave)
            p[9+side] = joint(7, 64, 2.25+.78*wave)
            p[13+side] = joint(11, 82, .55+.48*kick)
            p[15+side] = joint(13, 77, -.3-.58*kick)
        return p

    def _recent(self, now):
        base = int(now)
        kinds = ['body', 'handR', 'head', 'legL', 'turnL', 'handL', 'body', 'nearR',
                 'legR', 'turnR', 'body', 'handR', 'head', 'body', 'lift', 'multi']
        rows = []
        step = 37
        for i in range(48):
            ts = base - 25 - i * step
            kind = kinds[i % len(kinds)]
            if i == 9:
                kind = 'lift'
            elif i == 23:
                kind = 'roll'
            rows.append([ts, kind])
        rows.sort(key=lambda r: -r[0])
        return rows

    def live(self):
        state = self.state()
        i = int((time.time() - self.started) * 4) % 40
        index = min(i, 40 - i)
        spec = dict(ts=state['now'], offsets=[0]*21, why=['burst'])
        jpg, pose = self._render_frame(spec, index, preview=True)
        return dict(state, jpg=base64.b64encode(jpg).decode('ascii'), poses=[pose])

    def reports(self):
        now = time.time()
        rows = self._events(now)
        ds = _day_start(now)
        out = []
        for offset in range(7):
            day = ds - offset * 86400
            picked = [(ts, kind) for ts, kind in rows if day <= ts < day + 86400]
            counts = Counter(kind for _, kind in picked)
            stats = {kind: count for kind, count in counts.items() if count}
            hours = Counter((ts - day) // 3600 for ts, kind in picked if kind == 'body')
            peak = list(hours.most_common(1)[0]) if hours else None
            body = stats.get('body', 0)
            elapsed = int(now) - day if offset == 0 else 86400
            seconds = min(86400, elapsed, body * 95) if body else 0
            report = [int(day + 22 * 3600), 1] if offset == 1 else None
            out.append(dict(date=time.strftime('%Y-%m-%d', time.gmtime(day + OFFSET)),
                            stats=stats, peak=peak, seconds=int(seconds), report=report))
        return out

    # --- clips (synthetic, format identical to the camera's .clip files) --
    def _build_clips(self):
        now = int(self.started)
        ds = _day_start(now)

        def offsets(count, start=-4800, step=1150):
            return [start + i * step for i in range(count)]

        def stamp(day_offset, hour, minute):
            return ds - day_offset * 86400 + hour * 3600 + minute * 60

        plans = [
            (now - 120, ['hidden', 'near'], 12),
            (now - 840, ['roll'], 11),
            (now - 2100, ['burst'], 13),
            (now - 3900, ['turns'], 10),
            (now - 6900, ['lift'], 11),
            (now - 11100, ['multi'], 12),
            (now - 16500, ['manual'], 10),
            (stamp(1, 21, 10), ['back', 'edge'], 12),
            (stamp(1, 13, 25), ['near'], 11),
            (stamp(1, 7, 40), ['view', 'shift'], 12),
        ]
        specs = []
        for i, (ts, why, count) in enumerate(plans, 1):
            specs.append(dict(id=f'd0de{i:012x}', ts=int(ts), why=list(why), offsets=offsets(count)))
        specs.sort(key=lambda s: -s['ts'])
        return specs

    def clips(self):
        items = [dict(id=s['id'], ts=s['ts'], why=list(s['why']), first=s['offsets'][0],
                      last=s['offsets'][-1], count=len(s['offsets'])) for s in self._clip_specs]
        return dict(enabled=self._recording, pending=0, error='', items=items)

    def save_region(self, box):
        self._roi = box.copy()

    def record_control(self, op):
        if op == 'mark' and self._recording:
            index = len(self._clip_specs) + 1
            self._clip_specs.insert(0, dict(id=f'd0de{index:012x}', ts=int(time.time()),
                                            why=['manual'], offsets=list(range(-4800, 8000, 1150))))
        elif op in ('on', 'off'):
            self._recording = op == 'on'
        else:
            raise ValueError('record')

    def _spec(self, clip_id):
        for spec in self._clip_specs:
            if spec['id'] == clip_id:
                return spec
        raise DeviceError('not_found', '录像片段不存在或已从相机移除。', 404)

    def clip(self, clip_id):
        if not isinstance(clip_id, str):
            raise DeviceError('invalid', '录像编号无效。', 400)
        spec = self._spec(clip_id)
        frames = self._clip_frames(spec)
        meta = dict(id=spec['id'], ts=spec['ts'], why=spec['why'], first=spec['offsets'][0],
                    last=spec['offsets'][-1], count=len(spec['offsets']))
        lines = [json.dumps(meta, ensure_ascii=False).encode('utf-8')]
        for offset, jpeg in zip(spec['offsets'], frames):
            lines.append(str(offset).encode('ascii') + b' ' + jpeg.encode('ascii'))
        return b'\n'.join(lines) + b'\n'

    def _clip_frames(self, spec):
        hit = self._clip_cache.get(spec['id'])
        if hit is not None:
            return hit
        frames = [base64.b64encode(self._render_frame(spec, i)).decode('ascii')
                  for i in range(len(spec['offsets']))]
        if len(self._clip_cache) >= 4:
            self._clip_cache.pop(next(iter(self._clip_cache)))
        self._clip_cache[spec['id']] = frames
        return frames

    def _render_frame(self, spec, index, preview=False):
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError:
            return (_TINY_JPEG, []) if preview else _TINY_JPEG
        size = 640
        n = len(spec['offsets'])
        u = (index / max(1, n - 1) - 0.5) * 2
        why = set(spec['why'])
        im = Image.new('RGB', (size, size), (248, 236, 220))
        draw = ImageDraw.Draw(im)
        for band in range(64):
            k = band / 63
            color = (int(252 - 18 * k), int(242 - 26 * k), int(227 - 38 * k))
            draw.rectangle([0, band * 10, size, band * 10 + 9], fill=color)
        # crib frame and mattress
        draw.rounded_rectangle([52, 54, 588, 592], radius=30, outline=(216, 178, 138), width=10)
        for x in (92, 168, 472, 548):
            draw.line([x, 80, x, 130], fill=(216, 178, 138), width=8)
            draw.line([x, 510, x, 566], fill=(216, 178, 138), width=8)
        draw.rounded_rectangle([88, 420, 552, 580], radius=46, fill=(250, 230, 200), outline=(228, 197, 158), width=5)
        # motion parameters (purely illustrative)
        dx = dy = 0
        arm = 0.0
        if 'roll' in why:
            dx = int(38 * u)
        elif 'turns' in why:
            dx = int(34 * math.sin(u * math.pi * 1.5))
        if 'burst' in why:
            arm = 34 * math.sin((u + 1) * math.pi * 2.5)
        if 'lift' in why:
            dy = int(-22 * max(0.0, u))
        if 'edge' in why:
            dx += 64
        if 'back' in why or 'edge' in why:
            dx += 20
        hx, hy = 320 + dx, 262 + dy
        # body / blanket
        draw.ellipse([190, 330 + dy, 300, 390 + dy], fill=(255, 224, 198))
        draw.ellipse([340, 330 + dy, 450, 390 + dy], fill=(255, 224, 198))
        draw.rounded_rectangle([206, 352 + dy, 434, 548 + dy], radius=64, fill=(205, 229, 220), outline=(165, 201, 190), width=5)
        draw.rounded_rectangle([228, 396 + dy, 412, 530 + dy], radius=40, fill=(238, 246, 240))
        for stripe in (252, 284, 316):
            draw.arc([228, stripe + dy, 412, stripe + 42 + dy], 200, 340, fill=(180, 211, 199), width=4)
        if 'multi' in why:
            draw.ellipse([492 + int(10 * u), 292, 586 + int(10 * u), 386], fill=(255, 216, 190), outline=(233, 186, 152), width=4)
            draw.arc([504 + int(10 * u), 316, 574 + int(10 * u), 360], 200, 340, fill=(128, 90, 68), width=4)
        # head
        if 'back' in why:
            draw.ellipse([hx - 96, hy - 92, hx + 96, hy + 100], fill=(126, 96, 77))
            draw.arc([hx - 62, hy - 58, hx + 62, hy + 66], 40, 320, fill=(164, 129, 104), width=6)
            draw.arc([hx - 30, hy - 26, hx + 30, hy + 36], 60, 300, fill=(164, 129, 104), width=5)
        else:
            draw.ellipse([hx - 98, hy - 94, hx + 98, hy + 102], fill=(255, 224, 198), outline=(234, 193, 162), width=5)
            draw.arc([hx - 104, hy - 100, hx + 104, hy + 78], 198, 342, fill=(104, 76, 58), width=9)
            eye_y = hy + 4
            blink = abs(u) < 0.22
            if blink:
                draw.arc([hx - 48, eye_y - 10, hx - 18, eye_y + 12], 200, 340, fill=(92, 64, 51), width=5)
                draw.arc([hx + 18, eye_y - 10, hx + 48, eye_y + 12], 200, 340, fill=(92, 64, 51), width=5)
            else:
                draw.ellipse([hx - 44, eye_y - 10, hx - 24, eye_y + 10], fill=(92, 64, 51))
                draw.ellipse([hx + 24, eye_y - 10, hx + 44, eye_y + 10], fill=(92, 64, 51))
            draw.ellipse([hx - 66, hy + 24, hx - 44, hy + 42], fill=(247, 180, 158))
            draw.ellipse([hx + 44, hy + 24, hx + 66, hy + 42], fill=(247, 180, 158))
            draw.arc([hx - 16, hy + 36, hx + 16, hy + 60], 20, 160, fill=(146, 88, 70), width=4)
        # arm and optional soft object near the face for illustration
        hand_x = 236 + int(arm)
        hand_y = 388 + dy - int(abs(arm) * 1.4)
        draw.ellipse([hand_x - 24, hand_y - 24, hand_x + 24, hand_y + 24], fill=(255, 224, 198), outline=(234, 193, 162), width=4)
        if 'hidden' in why or 'near' in why:
            near_phase = abs(u) < 0.55
            if near_phase and 'hidden' in why:
                cloth_x = hx + 10
                cloth_y = hy + 18
                draw.rounded_rectangle([cloth_x - 84, cloth_y - 2, cloth_x + 76, cloth_y + 104], radius=26,
                                       fill=(232, 208, 182), outline=(196, 164, 132), width=5)
                draw.arc([cloth_x - 52, cloth_y + 22, cloth_x + 46, cloth_y + 84], 30, 150,
                         fill=(199, 167, 137), width=5)
            if 'near' in why and abs(u) < 0.7:
                draw.ellipse([hx + 66, hy + 40, hx + 112, hy + 86], fill=(255, 224, 198), outline=(234, 193, 162), width=4)
        elif 'roll' in why and 0.08 < abs(u) < 0.85:
            draw.arc([hx - 40, hy + 66, hx + 40, hy + 104], 200, 340, fill=(255, 224, 198), width=9)
        if preview:
            points = [hx,hy+22, hx+34,hy+4, hx-34,hy+4, hx+92,hy+12, hx-92,hy+12,
                      381,353, 259,353, 414,365, 211,362, 423,380, hand_x,hand_y,
                      360,445, 280,445, 367,486, 273,486, 353,530, 287,530]
            buf = io.BytesIO()
            im.save(buf, 'JPEG', quality=82)
            return buf.getvalue(), points
        # caption overlay
        label_font = None
        for path in ('C:/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simhei.ttf'):
            try:
                label_font = ImageFont.truetype(path, 24)
                break
            except Exception:
                label_font = None
        if label_font is None:
            label_font = ImageFont.load_default()
        stamp = datetime.fromtimestamp(spec['ts'] + spec['offsets'][index] / 1000, TZ8).strftime('%H:%M:%S')
        draw.rounded_rectangle([24, 574, 380, 622], radius=18, fill=(40, 62, 54))
        draw.text((42, 584), f'演示 · 模拟画面 {stamp}', font=label_font, fill=(255, 247, 235))
        buf = io.BytesIO()
        im.save(buf, 'JPEG', quality=62)
        return buf.getvalue()

    def review_clip(self, clip_id, raw=None):
        spec = self._spec(clip_id)
        offsets = spec['offsets']
        n = len(offsets)
        picks = sorted({round(f * (n - 1)) for f in (0.10, 0.28, 0.42, 0.55, 0.75, 0.92)})
        while len(picks) < 6:
            picks.append(min(n - 1, picks[-1] + 1))
        picks = picks[:6]
        offs = [offsets[i] for i in picks]
        why = set(spec['why'])
        candidate = bool(why & {'hidden', 'near'})
        if candidate:
            notes = [
                '演示模拟解读：宝宝仰卧在画面中央。',
                '演示模拟解读：手部抬到脸部旁边。',
                '演示模拟解读：类似布料的物体靠近口鼻区域，请核对原片。',
                '演示模拟解读：遮挡仍停留在口鼻前方，请核对原片。',
                '演示模拟解读：遮挡物已移开。',
                '演示模拟解读：宝宝仍在画面中。',
            ]
            states = ['V', 'V', 'B', 'B', 'U', 'V']
            status, focus = 'candidate', 2
            highlight = 2
        elif why & {'multi'}:
            notes = ['演示模拟解读：画面中出现两个人影。', '演示模拟解读：左侧是宝宝，右侧是另一人。',
                     '演示模拟解读：两个身影均在画面中。', '演示模拟解读：右侧人影靠近床边。',
                     '演示模拟解读：宝宝位于画面中央。', '演示模拟解读：画面中仍有多人。']
            states = ['V'] * 6
            status, focus, highlight = 'visible', None, 1
        elif why & {'roll'}:
            notes = ['演示模拟解读：宝宝仰卧在画面中央。', '演示模拟解读：肩部开始侧倾。',
                     '演示模拟解读：身体转向一侧。', '演示模拟解读：侧转姿态保持。',
                     '演示模拟解读：手臂随之移动。', '演示模拟解读：宝宝仍在画面中。']
            states = ['V'] * 6
            status, focus, highlight = 'visible', None, 2
        else:
            notes = ['演示模拟解读：宝宝位于看护区域中央。', '演示模拟解读：手臂自然弯曲。',
                     '演示模拟解读：头部与四肢位置平稳。', '演示模拟解读：画面清晰可见。',
                     '演示模拟解读：身体姿态变化不大。', '演示模拟解读：宝宝仍在画面中。']
            states = ['V'] * 6
            status, focus, highlight = 'visible', None, 2
        summary = f'{offs[0] / 1000:+.1f} 秒 · {notes[0]}  {offs[2] / 1000:+.1f} 秒 · {notes[2]}  {offs[-1] / 1000:+.1f} 秒 · {notes[-1]}'
        return dict(notes=notes, offsets=offs, summary=summary, highlight=highlight,
                    face=dict(status=status, states=states, focus=focus), demo=True)

    # --- Q&A (device rules over synthetic event rows) --------------------
    EVENT_FACTORS = (1.0, 1.18, 0.92, 1.32, 1.08, 1.24, 0.96)

    def _events(self, now):
        now = int(now)
        ds = _day_start(now)
        cached = getattr(self, '_event_cache', None)
        if cached and cached[0] == ds:
            return cached[1]
        rows = []
        extras = ['head', 'hand', 'leg', 'turnL', 'turnR', 'head',
                  'hand', 'leg', 'nearR', 'roll', 'body', 'hand', 'leg', 'lift',
                  'turnR', 'head', 'quiet', 'hand', 'body', 'sound']
        for offset in range(6, -1, -1):
            day = ds - offset * 86400
            factor = self.EVENT_FACTORS[offset]
            extra_at = offset * 3
            for hour in range(24):
                start = day + hour * 3600
                end = start + 3600
                if offset == 0:
                    end = min(end, now + 1)
                if end <= start:
                    continue
                if 6 <= hour < 9:
                    step = 95
                elif 9 <= hour < 12:
                    step = 72
                elif 12 <= hour < 14:
                    step = 150
                elif 14 <= hour < 18:
                    step = 72
                elif 18 <= hour < 22:
                    step = 105
                else:
                    step = 230
                step = max(20, int(round(step * factor)))
                stamp = start + (offset * 37) % 60
                while stamp < end:
                    rows.append((int(stamp), 'body'))
                    if len(rows) % 4 == 0:
                        rows.append((int(stamp) + 7, extras[extra_at % len(extras)]))
                        extra_at += 1
                    stamp += step
        rows.sort()
        self._event_cache = (ds, rows)
        return rows

    @staticmethod
    def _qa_query(rows):
        def query(a, b):
            picked = [(ts, kind) for ts, kind in rows if a <= ts < b]
            counts = Counter(kind for _, kind in picked)
            buckets = Counter((ts - a) // 1200 for ts, kind in picked if kind == 'body')
            peak = buckets.most_common(1)[0] if buckets else None
            latest = {}
            for ts, kind in picked:
                latest[kind] = ts
            return dict(counts=counts, peak=peak, last=picked[-1] if picked else None, latest=latest)
        return query

    def ask(self, payload):
        if not isinstance(payload, dict):
            raise DeviceError('invalid', '问题内容不符合要求。', 400)
        q = payload.get('q')
        if not isinstance(q, str) or not ''.join(q.split()) or len(''.join(q.split())) > 120:
            raise DeviceError('invalid', '请输入不超过 120 字的问题。', 400)
        data = {'q': q}
        if isinstance(payload.get('id'), str) and payload['id']:
            data['id'] = payload['id']
        now = int(time.time())
        try:
            out = questions.answer(data, self.clips()['items'], self._qa_query(self._events(now)), now=now)
        except (ValueError, KeyError, TypeError):
            raise DeviceError('invalid', '这个问题暂时无法处理，请换一种问法。', 400) from None
        return dict(out, demo=True)

    # --- demo speaker API -----------------------------------------------
    def audio_status(self):
        return dict(self._speaker.status(), demo=True, listen=dict(
            allowed=True,active=False,seconds=900,mic='on'))

    def audio_play(self, wav_bytes, volume=60):
        return dict(self._speaker.play(wav_bytes, volume),demo=True)

    def audio_stop(self):
        return dict(self._speaker.stop(),demo=True)

    def talk(self, data):
        try:
            return self._speaker.intercom(data)
        except (BlockingIOError,LookupError):
            raise DeviceError('busy','模拟扬声器正在使用或对讲已结束。',409) from None

    def listen(self):
        from .intercom import DemoStream
        return DemoStream()

    # --- carelog API ----------------------------------------------------
    def ensure_care(self):
        return None

    def _care(self, method, path, query, body):
        try:
            return carelog.call(method, path, query, body, self.db)
        except ValueError:
            raise DeviceError('invalid', '填写的内容不符合要求，请检查后再试。', 400) from None
        except LookupError:
            raise DeviceError('not_found', '记录或宝宝档案不存在，可能已被删除。', 404) from None

    def care_profiles(self):
        return self._care('GET', '/care/profiles', {}, None)

    def care_records(self, start, end, baby=None):
        query = {'from': [str(int(start))], 'end': [str(int(end))]}
        if baby is not None:
            query['baby'] = [str(int(baby))]
        return self._care('GET', '/care/records', query, None)

    def care_summary(self, end, days=1):
        return self._care('GET', '/care/summary', {'end': [str(int(end))], 'days': [str(int(days))]}, None)

    def care_post(self, payload):
        return self._care('POST', '/care', None, payload)

    # --- synthetic seed -------------------------------------------------
    def _seed(self):
        now = time.time()
        ds = _day_start(now)
        span = max(1, int(now) - ds - 1)

        def today(f):
            return ds + int(span * f)

        def add(kind, data, ts, note=''):
            carelog.call('POST', '/care', None,
                         {'op': 'add', 'record': {'ts': int(ts), 'kind': kind, 'data': data, 'note': note}},
                         self.db)

        plan = [
            ('growth', {'weight_kg': 6.35, 'height_cm': 62.5}, 0.02, ''),
            ('med', {'name': '维生素D3', 'dose': '1 滴'}, 0.08, ''),
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 120}, 0.16, ''),
            ('pee', {'amt': 'mid'}, 0.21, ''),
            ('poop', {'amt': 'mid', 'color': 'yellow', 'stool': 'paste'}, 0.27, ''),
            ('feed', {'mode': 'breast', 'side': 'both', 'minutes': 18}, 0.36, ''),
            ('sleep', {'minutes': 45, 'place': 'crib'}, 0.44, ''),
            ('pee', {'amt': 'low'}, 0.50, ''),
            ('temp', {'celsius': 36.7, 'method': 'axillary'}, 0.57, ''),
            ('feed', {'mode': 'bottle', 'type': 'breast', 'ml': 90}, 0.63, '刚换过尿布'),
            ('poop', {'amt': 'low', 'color': 'yellowgreen', 'stool': 'loose'}, 0.70, ''),
            ('sleep', {'minutes': 30, 'place': 'bed'}, 0.74, ''),
            ('feed', {'mode': 'breast', 'side': 'left', 'minutes': 12}, 0.82, ''),
            ('pee', {'amt': 'mid'}, 0.88, ''),
            ('med', {'name': '益生菌', 'dose': '半袋'}, 0.93, ''),
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 110}, 0.97, ''),
        ]
        for kind, data, f, note in plan:
            add(kind, data, today(f), note)

        y = ds - 86400

        def at(h, m):
            return y + h * 3600 + m * 60

        for kind, data, h, m, note in [
            ('sleep', {'minutes': 120, 'place': 'crib'}, 1, 0, ''),
            ('feed', {'mode': 'breast', 'side': 'left', 'minutes': 15}, 2, 10, ''),
            ('pee', {'amt': 'mid'}, 2, 25, ''),
            ('sleep', {'minutes': 100, 'place': 'crib'}, 3, 30, ''),
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 120}, 6, 0, ''),
            ('poop', {'amt': 'mid', 'color': 'yellow', 'stool': 'paste'}, 6, 25, ''),
            ('temp', {'celsius': 36.6, 'method': 'axillary'}, 8, 0, ''),
            ('sleep', {'minutes': 60, 'place': 'crib'}, 10, 0, ''),
            ('feed', {'mode': 'breast', 'side': 'both', 'minutes': 20}, 9, 30, ''),
            ('pee', {'amt': 'low'}, 11, 10, ''),
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 110}, 13, 0, ''),
            ('poop', {'amt': 'mid', 'color': 'yellowgreen', 'stool': 'paste'}, 13, 30, ''),
            ('sleep', {'minutes': 90, 'place': 'crib'}, 14, 0, ''),
            ('pee', {'amt': 'mid'}, 16, 20, ''),
            ('feed', {'mode': 'bottle', 'type': 'breast', 'ml': 100}, 17, 30, ''),
            ('pee', {'amt': 'mid'}, 18, 5, ''),
            ('sleep', {'minutes': 50, 'place': 'bed'}, 19, 30, ''),
            ('feed', {'mode': 'breast', 'side': 'right', 'minutes': 16}, 21, 0, ''),
            ('pee', {'amt': 'low'}, 21, 25, ''),
            ('poop', {'amt': 'low', 'color': 'yellow', 'stool': 'formed'}, 22, 10, ''),
        ]:
            add(kind, data, at(h, m), note)

        d2 = ds - 2 * 86400
        for kind, data, h, m in [
            ('feed', {'mode': 'bottle', 'type': 'formula', 'ml': 120}, 7, 0),
            ('pee', {'amt': 'mid'}, 7, 15),
            ('sleep', {'minutes': 80, 'place': 'crib'}, 12, 30),
            ('feed', {'mode': 'breast', 'side': 'both', 'minutes': 17}, 17, 0),
            ('poop', {'amt': 'mid', 'color': 'yellow', 'stool': 'paste'}, 18, 0),
            ('temp', {'celsius': 36.8, 'method': 'axillary'}, 20, 0),
        ]:
            add(kind, data, d2 + h * 3600 + m * 60)
