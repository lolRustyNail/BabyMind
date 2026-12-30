"""Event/clip vocabulary shared by the PC service, UI API and exports.

The camera reports candidate events by short rule keys. The PC maps them to
Chinese labels and a display level using the hub's default notification rules;
nothing here is persisted on the PC. Camera point alerts and any local AI
review are kept as separate fields and never merge into one verdict.
"""
import base64
import json
import re

CLIP_ID = re.compile(r'^[0-9a-f]{16}$')

KIND_LABELS = {
    'body': '身体活动', 'head': '头部活动', 'hand': '手部活动', 'handL': '左手活动', 'handR': '右手活动',
    'leg': '腿部活动', 'legL': '左腿活动', 'legR': '右腿活动',
    'turnL': '向左转头', 'turnR': '向右转头', 'turns': '连续转头',
    'near': '持续手近脸', 'nearL': '左手近脸', 'nearR': '右手近脸',
    'multi': '多人入镜', 'lift': '疑似抱起', 'roll': '翻身候选', 'manual': '手动标记',
    'burst': '持续强活动', 'view': '画面不清', 'shift': '取景变化', 'hidden': '鼻眼点位丢失',
    'nose': '鼻部点位不清', 'back': '疑似背对镜头', 'away': '目标持续不可见',
    'edge': '靠近看护区域边缘', 'sound': '疑似哭声或持续高音', 'still': '长时间低活动',
    'quiet': '安静', 'resume': '恢复活动', 'link': '相机连接中断',
}

# 0 = record only, 1 = normal reminder, 2 = priority reminder.
LEVELS = {
    'turns': 0, 'burst': 1, 'roll': 2, 'hidden': 2, 'multi': 0, 'lift': 1, 'manual': 1,
    'cover': 2, 'nose': 1, 'near': 1, 'view': 2, 'shift': 2, 'away': 2, 'back': 2,
    'edge': 1, 'still': 0, 'sound': 1, 'link': 2,
}
LEVEL_NAMES = {0: '仅记录', 1: '普通提醒', 2: '重点提醒'}


def kind_label(kind):
    return KIND_LABELS.get(kind, str(kind or '其他事件'))


def kind_level(kind):
    return LEVELS.get(kind, 0)


def level_name(level):
    return LEVEL_NAMES.get(level, LEVEL_NAMES[0])


def reasons_for(why):
    out = []
    for kind in why or []:
        if isinstance(kind, str):
            out.append(dict(kind=kind, label=kind_label(kind), level=kind_level(kind)))
    return out


def clip_labels(why):
    labels = []
    for kind in why or []:
        text = kind_label(kind)
        if text not in labels:
            labels.append(text)
    return labels


def clip_level(why):
    return max((kind_level(kind) for kind in (why or [])), default=0)


def normalize_listing(listing):
    """Validate GET /clips and keep only display-safe metadata."""
    if not isinstance(listing, dict):
        raise ValueError('clips')
    raw_items = listing.get('items')
    if not isinstance(raw_items, list):
        raise ValueError('clips')
    items = []
    for row in raw_items[:120]:
        if not isinstance(row, dict):
            continue
        cid, ts, why = row.get('id'), row.get('ts'), row.get('why')
        if not isinstance(cid, str) or not CLIP_ID.match(cid):
            continue
        if type(ts) is not int or ts < 0:
            continue
        if not isinstance(why, list) or not all(isinstance(k, str) and len(k) <= 24 for k in why):
            why = []
        def as_int(name):
            value = row.get(name)
            return value if type(value) is int else 0
        items.append(dict(id=cid, ts=ts, why=list(why), first=as_int('first'), last=as_int('last'),
                          count=max(0, as_int('count'))))
    items.sort(key=lambda m: m['ts'], reverse=True)
    pending = listing.get('pending')
    return dict(enabled=bool(listing.get('enabled')), pending=pending if type(pending) is int and pending >= 0 else 0,
                error=str(listing.get('error') or '')[:120], items=items)


def parse_clip(raw):
    """Parse a camera .clip file (meta line + 'offset_ms base64jpeg' lines)."""
    if isinstance(raw, str):
        raw = raw.encode('utf-8')
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError('clip')
    lines = bytes(raw).splitlines()
    if len(lines) < 2:
        raise ValueError('clip')
    try:
        meta = json.loads(lines[0].decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise ValueError('meta') from None
    if not isinstance(meta, dict):
        raise ValueError('meta')
    cid, ts, why = meta.get('id'), meta.get('ts'), meta.get('why')
    if not isinstance(cid, str) or not CLIP_ID.match(cid) or type(ts) is not int or not isinstance(why, list):
        raise ValueError('meta')
    frames = []
    last = None
    for row in lines[1:]:
        parts = row.split(b' ', 1)
        if len(parts) != 2:
            raise ValueError('frame')
        try:
            offset = int(parts[0])
        except ValueError:
            raise ValueError('frame') from None
        jpeg = parts[1].strip()
        if not jpeg or not re.fullmatch(rb'[A-Za-z0-9+/=]+', jpeg):
            raise ValueError('frame')
        try:
            base64.b64decode(jpeg, validate=True)
        except Exception:
            raise ValueError('frame') from None
        if last is not None and offset <= last:
            raise ValueError('frame')
        last = offset
        frames.append(dict(offset=offset, jpeg=jpeg.decode('ascii')))
    count = meta.get('count')
    if not frames or (type(count) is int and count != len(frames)):
        raise ValueError('count')
    clean = dict(id=cid, ts=ts, why=[k for k in why if isinstance(k, str)],
                 first=frames[0]['offset'], last=frames[-1]['offset'], count=len(frames))
    return clean, frames
