"""Read-only growth diary composed from camera-side records.

A day is assembled from the camera's
care records/summary (0.3.2 `/care`), its near-7-day activity reports, the
retained clip listing and the device's recent events; optional AI excerpts
come only from reviews in this PC session and may be explicitly exported.
"""
from datetime import datetime, timedelta, timezone
import html
import re

from . import events as ev

TZ8 = timezone(timedelta(hours=8))
WEEKDAYS = ('周一', '周二', '周三', '周四', '周五', '周六', '周日')
FOCUS = {0: '头部与四肢次数', 1: '活动集中的时间', 2: '看护覆盖范围'}
DISCLAIMER = ('以上内容由相机端记录的数据自动汇总，只反映已经记录的照护与候选事件，'
              '不能用于判断宝宝的健康、睡眠或发育状况。')


def fmt_minutes(minutes):
    minutes = max(0, int(round(minutes or 0)))
    if not minutes:
        return '0 分'
    hours, mins = divmod(minutes, 60)
    if not hours:
        return f'{mins} 分'
    return f'{hours} 小时 {mins} 分' if mins else f'{hours} 小时'


def fmt_seconds(seconds):
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f'{seconds} 秒'
    hours, rest = divmod(seconds, 3600)
    mins, secs = divmod(rest, 60)
    if hours:
        return f'{hours} 小时 {mins} 分'
    return f'{mins} 分 {secs} 秒' if secs else f'{mins} 分'


def clock8(ts):
    return datetime.fromtimestamp(int(ts), TZ8)


def time8(ts):
    return clock8(ts).strftime('%H:%M')


def date8(ts):
    return clock8(ts).date().isoformat()


def weekday8(date_str):
    try:
        return WEEKDAYS[datetime.strptime(date_str, '%Y-%m-%d').weekday()]
    except (TypeError, ValueError):
        return ''


def _int(value):
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(value))
    return 0


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def care_detail(rec):
    """Short Chinese description of one care record using the UI vocabulary."""
    from .export import care_detail as detail_of

    _, detail, minutes, ml = detail_of(rec)
    extra = []
    if minutes:
        extra.append(f'{minutes} 分钟')
    if ml:
        extra.append(f'{ml} ml')
    return ' · '.join(part for part in [detail] + extra if part)


def _care_records(records):
    out = []
    for rec in records or []:
        if not isinstance(rec, dict) or not isinstance(rec.get('ts'), (int, float)):
            continue
        out.append(dict(
            id=rec.get('id'), ts=int(rec['ts']), time=time8(rec['ts']),
            kind=rec.get('kind') or '', detail=care_detail(rec),
            note=rec.get('note') if isinstance(rec.get('note'), str) else ''))
    out.sort(key=lambda r: (r['ts'], r['id'] if isinstance(r['id'], int) else 0))
    return out


def _summary(summary):
    s = summary if isinstance(summary, dict) else {}
    temp = s.get('temp') if isinstance(s.get('temp'), dict) else None
    growth = s.get('growth') if isinstance(s.get('growth'), dict) else None
    out = dict(
        feed_cnt=_int(s.get('feed_cnt')), breast_min=_int(s.get('breast_min')),
        bottle_ml=_int(s.get('bottle_ml')), pee=_int(s.get('pee')), poop=_int(s.get('poop')),
        sleep_min=_int(s.get('sleep_min')), med=_int(s.get('med')), temp=None, growth=None)
    if temp and _num(temp.get('celsius')) is not None:
        out['temp'] = dict(celsius=round(float(temp['celsius']), 1),
                           ts=int(temp['ts']) if isinstance(temp.get('ts'), (int, float)) else None)
    if growth:
        g = {}
        if _num(growth.get('weight_kg')) is not None:
            g['weight_kg'] = round(float(growth['weight_kg']), 2)
        if _num(growth.get('height_cm')) is not None:
            g['height_cm'] = round(float(growth['height_cm']), 1)
        if g:
            g['ts'] = int(growth['ts']) if isinstance(growth.get('ts'), (int, float)) else None
            out['growth'] = g
    return out


def _activity(report):
    if not isinstance(report, dict):
        return None
    stats = report.get('stats') if isinstance(report.get('stats'), dict) else {}
    rows = []
    for kind, value in stats.items():
        count = _int(value)
        if isinstance(kind, str) and count > 0:
            rows.append(dict(kind=kind, label=ev.kind_label(kind), count=count))
    rows.sort(key=lambda r: (-r['count'], r['kind']))
    raw_counts = {kind: _int(value) for kind, value in stats.items()
                  if isinstance(kind, str) and _int(value) > 0}
    head = raw_counts.get('head', 0)
    hand = raw_counts.get('hand', 0)
    if not hand:
        hand = raw_counts.get('handL', 0) + raw_counts.get('handR', 0)
    leg = raw_counts.get('leg', 0)
    if not leg:
        leg = raw_counts.get('legL', 0) + raw_counts.get('legR', 0)
    body = raw_counts.get('body', 0)
    peak = None
    raw_peak = report.get('peak')
    if isinstance(raw_peak, (list, tuple)) and len(raw_peak) >= 2:
        hour, count = raw_peak[0], raw_peak[1]
        if (isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour < 24
                and _int(count) > 0):
            peak = dict(hour=hour, count=_int(count),
                        label=f'{hour:02d}:00–{hour + 1:02d}:00')
    choice = None
    stamp = None
    raw_report = report.get('report')
    if isinstance(raw_report, (list, tuple)) and len(raw_report) >= 2:
        if isinstance(raw_report[0], (int, float)) and not isinstance(raw_report[0], bool):
            stamp = int(raw_report[0])
        if isinstance(raw_report[1], int) and not isinstance(raw_report[1], bool) and raw_report[1] in FOCUS:
            choice = raw_report[1]
    return dict(stats=rows, counts=raw_counts, body=body, head=head, hand=hand, leg=leg,
                peak=peak, seconds=_int(report.get('seconds')),
                focus=choice, focus_label=FOCUS.get(choice) if choice is not None else None,
                focus_stamp=stamp)


def _clips(clips):
    out = []
    for clip in clips or []:
        if (not isinstance(clip, dict) or not isinstance(clip.get('id'), str)
                or not ev.CLIP_ID.match(clip['id'])):
            continue
        first, last = clip.get('first'), clip.get('last')
        duration_ms = last - first if isinstance(first, (int, float)) and isinstance(last, (int, float)) else 0
        labels = clip.get('labels')
        if not isinstance(labels, list) or not labels:
            labels = ev.clip_labels(clip.get('why'))
        labels = [str(text) for text in labels if isinstance(text, str)]
        why = clip.get('why') if isinstance(clip.get('why'), list) else []
        level = clip.get('level')
        if isinstance(level, int) and not isinstance(level, bool):
            level = max(0, min(2, level))
        else:
            level = ev.clip_level(why)
        level_name = clip.get('level_name')
        if not isinstance(level_name, str) or not level_name:
            level_name = ev.level_name(level)
        ts = _int(clip.get('ts'))
        out.append(dict(
            id=clip['id'], ts=ts, time=time8(ts),
            labels=labels, level=level, level_name=level_name,
            duration_s=max(0, round(duration_ms / 1000)),
            count=_int(clip.get('count')), ai=clip.get('ai')))
    out.sort(key=lambda c: (c['ts'], c['id']))
    return out


def _events(rows):
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or not isinstance(row.get('ts'), (int, float)):
            continue
        kind = row.get('kind') or ''
        out.append(dict(ts=int(row['ts']), time=time8(row['ts']), kind=kind,
                        label=row.get('label') or ev.kind_label(kind),
                        level=row.get('level') if isinstance(row.get('level'), int) else ev.kind_level(kind)))
    out.sort(key=lambda r: -r['ts'])
    return out


def _excerpts(rows, clips):
    by_id = {c['id']: c for c in clips}
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or row.get('id') not in by_id:
            continue
        notes = [str(n)[:240] for n in (row.get('notes') or []) if isinstance(n, str)][:3]
        if not notes:
            continue
        clip = by_id[row['id']]
        status = row.get('face_status') or 'incomplete'
        simulated = bool(row.get('demo') or row.get('simulated') or row.get('provider') == 'mock')
        provider = 'mock' if simulated else 'map' if row.get('provider') == 'map' else 'local'
        source = {'mock': '演示模拟', 'map': 'MAP 云端', 'local': '本机模型'}[provider]
        if provider == 'local' and row.get('degraded'):
            source += ' · 云端失败后转本机'
        if row.get('synthetic') and not simulated:
            source += ' · 合成画面'
        out.append(dict(id=row['id'], ts=clip['ts'], time=clip['time'], labels=clip['labels'],
                        source=source, provider=provider, simulated=simulated,
                        face_status=status, demo=simulated, notes=notes))
    out.sort(key=lambda e: (e['ts'], e['id']))
    return out


def _care_paragraph(records, summary, care_supported):
    if not care_supported:
        return None
    if not records:
        return '这一天还没有在相机端录入照护记录。'
    parts = []
    if summary['feed_cnt']:
        sub = []
        if summary['breast_min']:
            sub.append(f"亲喂共 {summary['breast_min']} 分钟")
        if summary['bottle_ml']:
            sub.append(f"瓶喂共 {summary['bottle_ml']} ml")
        parts.append(f"喂奶 {summary['feed_cnt']} 次" + (f"（{'、'.join(sub)}）" if sub else ''))
    if summary['pee']:
        parts.append(f"小便 {summary['pee']} 次")
    if summary['poop']:
        parts.append(f"大便 {summary['poop']} 次")
    if summary['sleep_min']:
        parts.append(f"睡眠 {fmt_minutes(summary['sleep_min'])}")
    if summary['temp']:
        parts.append(f"体温 {summary['temp']['celsius']:.1f} ℃")
    growth = summary['growth']
    if growth:
        bits = []
        if 'weight_kg' in growth:
            bits.append(f"体重 {growth['weight_kg']} kg")
        if 'height_cm' in growth:
            bits.append(f"身长 {growth['height_cm']} cm")
        if bits:
            parts.append('、'.join(bits))
    if summary['med']:
        parts.append(f"用药 {summary['med']} 次")
    tail = '、'.join(parts) if parts else '其余为备注类记录'
    return f"这一天共记录 {len(records)} 条照护记录：{tail}。"


def _activity_paragraph(activity, report_known, recent):
    if activity is None:
        if recent:
            return (f'看护侧收到 {len(recent)} 条最近设备事件；更早的逐条事件与日统计'
                    '已超出设备提供范围（设备只保留近 7 天日统计和最近 80 条事件）。')
        if report_known:
            return '看护侧这一天没有可用的活动统计。'
        return ('这一天没有可用的看护统计：设备只提供近 7 天日统计与最近 80 条事件，'
                '更早的数据请以录像片段或设备端记录为准。')
    if not activity['counts']:
        if activity['seconds']:
            return f"看护侧这一天没有记录到活动事件，有效跟踪约 {fmt_seconds(activity['seconds'])}。"
        return '看护侧这一天没有记录到活动事件。'
    detail = (f"记录到扭头 {activity['head']} 次、挥手 {activity['hand']} 次、"
              f"踢腿 {activity['leg']} 次。")
    span = f"共记录 {activity['body']} 段活动"
    if activity['peak']:
        span += f"，{activity['peak']['hour']} 点这一小时最多（{activity['peak']['count']} 段）"
    span += '。'
    coverage = (f"有效跟踪约 {fmt_seconds(activity['seconds'])}。" if activity['seconds']
                else '有效跟踪时长未记录。')
    order = [[detail, span, coverage], [span, detail, coverage], [coverage, span, detail]]
    choice = activity['focus'] if activity['focus'] is not None else 2
    return ''.join(order[choice])


def _clips_paragraph(clips, excerpts):
    if not clips:
        return '相机上没有这一天仍保留的录像片段（事件录像仅保留最近 7 天、最多 80 段）。'
    sample = '；'.join(f"{c['time']} {'、'.join(c['labels']) or '未标注'}" for c in clips[:3])
    more = ' 等' if len(clips) > 3 else ''
    text = f"相机上这一天仍保留 {len(clips)} 段录像片段：{sample}{more}。"
    if excerpts:
        text += f" 本次会话已对其中 {len(excerpts)} 段做了解读，摘录和来源见下方。"
    else:
        text += ' 可在事件中心选择片段解读，摘录会临时显示在这里。'
    return text


def build_day(date_str, care=None, report=None, clips=None, recent_events=None,
              excerpts=None, care_supported=True, demo=False):
    """Compose one day's diary from camera data. Returns a display-ready dict."""
    care_block = care if isinstance(care, dict) else {}
    records = _care_records(care_block.get('records'))
    summary = _summary(care_block.get('summary'))
    activity = _activity(report)
    clip_rows = _clips(clips)
    events = _events(recent_events)
    excerpt_rows = _excerpts(excerpts, clip_rows)
    report_known = isinstance(report, dict)
    paragraphs = []
    care_text = _care_paragraph(records, summary, care_supported)
    if care_text:
        paragraphs.append(care_text)
    paragraphs.append(_activity_paragraph(activity, report_known, events))
    paragraphs.append(_clips_paragraph(clip_rows, excerpt_rows))
    empty = not records and activity is None and not clip_rows and not events
    return dict(
        date=date_str, weekday=weekday8(date_str), demo=bool(demo),
        care_supported=bool(care_supported),
        care=dict(records=records, summary=summary),
        activity=activity, clips=clip_rows, recent_events=events, excerpts=excerpt_rows,
        narrative=paragraphs, empty=empty, disclaimer=DISCLAIMER)


def _clip_line(clip):
    labels = '、'.join(clip['labels']) or '未标注'
    return (f"- {clip['time']} {labels} · {clip['level_name']} · "
            f"{clip['duration_s']} 秒 · {clip['count']} 帧 · 片段 {clip['id']}")


def day_markdown(day, heading='##', baby=''):
    lines = []
    title = f"{day['date']} {day['weekday']}".strip()
    if baby:
        title += f" · {baby}"
    lines.append(f'{heading} {title}')
    lines.append('')
    if day.get('demo'):
        lines.append('> 演示模式：以下内容来自合成模拟数据，不是真实记录。')
        lines.append('')
    lines.extend(day['narrative'])
    lines.append('')
    lines.append('照护记录：')
    if not day['care_supported']:
        lines.append('- 相机固件不支持照护记录（需要 0.3.2 及以上），本日未包含照护数据。')
    elif not day['care']['records']:
        lines.append('- 暂无照护记录。')
    else:
        for rec in day['care']['records']:
            lines.append(f"- {rec['time']} {rec['detail']}")
    lines.append('')
    activity = day['activity']
    lines.append('看护活动统计：')
    if activity is None:
        lines.append('- 这一天没有可用的设备日统计（设备只提供近 7 天）。')
    elif not activity['stats']:
        lines.append('- 没有记录到活动事件。')
        if activity['seconds']:
            lines.append(f"- 有效跟踪约 {fmt_seconds(activity['seconds'])}。")
    else:
        joined = '；'.join(f"{row['label']} {row['count']}" for row in activity['stats'])
        lines.append(f'- 事件计数：{joined}。')
        if activity['peak']:
            lines.append(f"- 活动高峰：{activity['peak']['label']}，共 {activity['peak']['count']} 段活动。")
        if activity['seconds']:
            lines.append(f"- 有效跟踪：约 {fmt_seconds(activity['seconds'])}。")
        if activity['focus_label']:
            lines.append(f"- 设备端日报侧重点：{activity['focus_label']}。")
    lines.append('')
    lines.append(f"录像片段：{len(day['clips'])} 段")
    if day['clips']:
        lines.extend(_clip_line(clip) for clip in day['clips'])
    else:
        lines.append('- 当日没有仍保存在相机上的录像片段。')
    if day['excerpts']:
        lines.append('')
        lines.append('### 片段解读摘录与来源')
        for ex in day['excerpts']:
            suffix = f"（{ex['source']}）"
            lines.append(f"- {ex['time']} 片段 {ex['id']}{suffix}：")
            for note in ex['notes']:
                plain = html.escape(' '.join(note.split()), quote=False)
                plain = re.sub(r'([\\`*_{}\[\]()#+!|])', r'\\\1', plain)
                lines.append(f"  - {plain}")
    lines.append('')
    return lines


def markdown(days, date_from, date_to, baby='', generated_at=None, demo=False):
    """Render one or more composed days as a UTF-8 Markdown document."""
    now = datetime.fromtimestamp(int(generated_at or 0), TZ8) if generated_at else datetime.now(TZ8)
    lines = []
    if len(days) == 1:
        lines.append(f"# {days[0]['date']} {days[0]['weekday']} · 成长日记")
    else:
        lines.append(f"# 成长日记（{date_from} 至 {date_to}）")
    lines.append('')
    meta = []
    if baby:
        meta.append(f'宝宝：{baby}')
    meta.append(f"生成时间：{now.strftime('%Y-%m-%d %H:%M')}（东八区）")
    meta.append('数据来源：松果 CAM 设备端，由电脑端按需汇总，不在电脑保存')
    lines.append('  \n'.join(meta))
    lines.append('')
    if demo:
        lines.append('> 演示模式：本文档由合成模拟数据生成，不含真实照护记录或真实画面。')
        lines.append('')
    for day in days:
        lines.extend(day_markdown(day, heading='##'))
    lines.append(f'> {DISCLAIMER}')
    lines.append('')
    return '\n'.join(lines)
