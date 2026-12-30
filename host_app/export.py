"""Export builders for the PC companion app.

Everything is generated on demand in memory from device data and handed to the
browser as a download; the PC keeps no copy. CSV care rows use the same six
columns as the Tab5 export so existing diary tools can read them.
UTF-8 with BOM, comma separated, quoted by the csv module.
"""
import base64
import csv
import html
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import events as ev

TZ8 = timezone(timedelta(hours=8))
CARE_HEADER = ['日期', '时间', '类型', '详情', '时长(分)', '奶量(ml)']
EVENT_HEADER = ['日期', '时间', '来源', '级别', '类型', '说明', '录像ID']

SIDE = {'left': '左侧', 'right': '右侧', 'both': '双侧'}
BOTTLE = {'breast': '母乳', 'formula': '配方奶', 'mixed': '混合'}
LEVEL = {'low': '量少', 'mid': '中量', 'high': '量大'}
COLOR = {'yellow': '黄色', 'yellowgreen': '黄绿色', 'green': '绿色', 'brown': '棕色',
         'black': '黑色', 'red': '红色', 'white': '白色'}
STOOL = {'watery': '水样', 'paste': '糊状', 'formed': '成形', 'hard': '干硬', 'loose': '稀便'}
PLACE = {'crib': '婴儿床', 'bed': '大床', 'stroller': '推车', 'held': '抱着'}
METHOD = {'axillary': '腋温', 'ear': '耳温', 'forehead': '额温', 'rectal': '肛温'}

ZIP_TIME = (2026, 1, 1, 0, 0, 0)


class ExportError(Exception):
    """An export could not be generated; the message is safe to show."""


def clock8(ts):
    return datetime.fromtimestamp(int(ts), TZ8)


def day_time8(ts):
    d = clock8(ts)
    return d.strftime('%Y-%m-%d'), d.strftime('%H:%M')


def full_time8(ts):
    return clock8(ts).strftime('%Y-%m-%d %H:%M:%S')


def care_detail(rec):
    """Return (type, detail, minutes, ml) in the Tab5 six-column vocabulary."""
    d = rec.get('data') if isinstance(rec.get('data'), dict) else {}
    kind = rec.get('kind')
    minutes = ml = 0
    if kind == 'feed':
        type_name = '喂奶'
        if d.get('mode') == 'breast':
            detail = f"亲喂 · {SIDE.get(d.get('side'), d.get('side') or '')}".strip()
            minutes = int(d.get('minutes') or 0)
        else:
            detail = f"瓶喂 · {BOTTLE.get(d.get('type'), d.get('type') or '')}".strip()
            ml = int(d.get('ml') or 0)
        if d.get('spit'):
            detail += ' · 吐奶'
    elif kind == 'pee':
        type_name = '小便'
        detail = f"小便 · {LEVEL.get(d.get('amt'), d.get('amt') or '')}".strip()
        if d.get('leak'):
            detail += ' · 侧漏'
    elif kind == 'poop':
        type_name = '大便'
        parts = ['大便', COLOR.get(d.get('color'), ''), STOOL.get(d.get('stool'), ''), LEVEL.get(d.get('amt'), '')]
        detail = ' · '.join(p for p in parts if p)
    elif kind == 'sleep':
        type_name = '睡眠'
        place = PLACE.get(d.get('place'), d.get('place') or '')
        if d.get('ongoing'):
            detail = ' · '.join(p for p in ('睡眠', '正在睡', place) if p)
        else:
            detail = ' · '.join(p for p in ('睡眠', place) if p)
            minutes = int(d.get('minutes') or 0)
    elif kind == 'temp':
        type_name = '其他'
        detail = f"体温 {float(d.get('celsius') or 0):.1f}℃ · {METHOD.get(d.get('method'), d.get('method') or '')}".strip(' ·')
    elif kind == 'growth':
        type_name = '其他'
        parts = []
        if d.get('weight_kg') is not None:
            parts.append(f"体重 {d['weight_kg']} kg")
        if d.get('height_cm') is not None:
            parts.append(f"身长 {d['height_cm']} cm")
        detail = ' · '.join(['生长'] + parts)
    elif kind == 'med':
        type_name = '其他'
        detail = ' · '.join(p for p in ('用药', d.get('name') or '', d.get('dose') or '') if p)
    else:
        type_name, detail = '其他', str(kind or '')
    note = rec.get('note')
    if isinstance(note, str) and note.strip():
        detail += f" · 备注：{note.strip()}"
    return type_name, detail, max(0, minutes), max(0, ml)


def care_csv(records):
    rows = [r for r in records if isinstance(r, dict)]
    rows.sort(key=lambda r: (r.get('ts') or 0, r.get('id') or 0))
    buf = io.StringIO(newline='')
    writer = csv.writer(buf)
    writer.writerow(CARE_HEADER)
    for rec in rows:
        ts = rec.get('ts')
        if not isinstance(ts, (int, float)):
            continue
        day, clock = day_time8(ts)
        type_name, detail, minutes, ml = care_detail(rec)
        writer.writerow([day, clock, type_name, detail, minutes, ml])
    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def events_csv(recent_events, clips, start, end):
    rows = []
    for item in recent_events:
        ts = item.get('ts')
        if not isinstance(ts, (int, float)) or not start <= ts < end:
            continue
        label = item.get('label') or ev.kind_label(item.get('kind'))
        level = ev.kind_level(item.get('kind'))
        day, clock = day_time8(ts)
        rows.append((ts, 0, [day, clock, '设备事件', ev.level_name(level), label, '相机端记录的候选事件', '']))
    for clip in clips:
        ts = clip.get('ts')
        if not isinstance(ts, (int, float)) or not start <= ts < end:
            continue
        labels = clip.get('labels') or ev.clip_labels(clip.get('why'))
        level = clip.get('level', ev.clip_level(clip.get('why')))
        count = int(clip.get('count') or 0)
        last, first = clip.get('last') or 0, clip.get('first') or 0
        seconds = max(0, (last - first) / 1000)
        day, clock = day_time8(ts)
        note = f"触发原因：{'、'.join(labels)}；时长 {seconds:.1f} 秒，共 {count} 帧"
        rows.append((ts, 1, [day, clock, '录像片段', ev.level_name(level), '、'.join(labels), note, clip.get('id') or '']))
    rows.sort(key=lambda r: (r[0], r[1]))
    buf = io.StringIO(newline='')
    writer = csv.writer(buf)
    writer.writerow(EVENT_HEADER)
    for _, _, row in rows:
        writer.writerow(row)
    return ('\ufeff' + buf.getvalue()).encode('utf-8')


def _zip_text(zf, name, text):
    info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
    info.compress_type = zipfile.ZIP_DEFLATED
    zf.writestr(info, text.encode('utf-8'))


def _zip_bytes(zf, name, data):
    info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
    info.compress_type = zipfile.ZIP_STORED
    zf.writestr(info, data)


def clips_zip(items, fetch_clip, date_from, date_to, now=None, demo=False):
    now = time.time() if now is None else now
    ordered = sorted((m for m in items if isinstance(m, dict) and m.get('id')), key=lambda m: m.get('ts') or 0)
    out = io.BytesIO()
    exported, missing = [], []
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_STORED) as zf:
        for item in ordered:
            cid = item['id']
            try:
                raw = fetch_clip(cid)
                meta, frames = ev.parse_clip(raw)
                if meta['id'] != cid:
                    raise ValueError('id')
            except Exception:
                missing.append(cid)
                continue
            reasons = ev.reasons_for(meta['why'])
            labels = [r['label'] for r in reasons]
            level = ev.clip_level(meta['why'])
            duration_ms = meta['last'] - meta['first']
            folder = 'clips/' + cid
            for j, frame in enumerate(frames, 1):
                _zip_bytes(zf, f'{folder}/frames/frame-{j:03d}.jpg', base64.b64decode(frame['jpeg']))
            frame_csv = io.StringIO(newline='')
            fw = csv.writer(frame_csv)
            fw.writerow(['帧序号', '偏移毫秒', '相对触发点秒', '文件名'])
            for j, frame in enumerate(frames, 1):
                fw.writerow([j, frame['offset'], f"{frame['offset'] / 1000:.2f}", f'frame-{j:03d}.jpg'])
            _zip_text(zf, folder + '/frames.csv', '\ufeff' + frame_csv.getvalue())
            meta_out = dict(id=cid, ts=meta['ts'], datetime=full_time8(meta['ts']),
                            count=meta['count'], first=meta['first'], last=meta['last'],
                            duration_ms=duration_ms, why=meta['why'], reasons=reasons,
                            labels=labels, level=level, level_name=ev.level_name(level),
                            frames='frames/')
            _zip_text(zf, folder + '/meta.json', json.dumps(meta_out, ensure_ascii=False, indent=2))
            exported.append(dict(item, labels=labels, level=level, reasons=reasons,
                                 duration_ms=duration_ms, count=meta['count']))
        if not exported:
            raise ExportError('所选范围内的录像片段已过期或无法读取。')
        listing = io.StringIO(newline='')
        lw = csv.writer(listing)
        lw.writerow(['时间', '片段编号', '提醒级别', '触发原因', '时长(秒)', '帧数'])
        for row in exported:
            lw.writerow([full_time8(row['ts']), row['id'], ev.level_name(row['level']),
                         '、'.join(row['labels']), f"{row.get('duration_ms', 0) / 1000:.1f}", row.get('count', 0)])
        _zip_text(zf, 'clips.csv', '\ufeff' + listing.getvalue())
        lines = [
            'BabyMind 松果看护 · 录像抽帧导出',
            f'导出范围：{date_from} 至 {date_to}（东八区自然日）',
            f'导出时间：{full_time8(now)}',
            f'导出片段：{len(exported)} 段',
            '',
            '说明：',
            '1. 每段录像保存在 clips/<片段编号>/ 下：meta.json 是片段信息，frames/frame-NNN.jpg 是相机保存的抽帧（JPEG），frames.csv 是帧与触发点的时间偏移。',
            '2. 偏移 0 毫秒附近为相机触发点；负数表示触发前，正数表示触发后。片段无音频。',
            '3. 相机端事件录像按保留策略保存（最多 80 段、512MB 或 7 天），更早片段可能已被清理。',
            '4. 本包由电脑端按需生成，原始数据仍保存在松果 CAM；请妥善保管导出的私人画面。',
        ]
        if demo:
            lines.append('5. 演示模式：本包内为合成模拟画面，不含真实拍摄内容。')
        if missing:
            lines.append('')
            lines.append('以下片段在导出时已不可读取，未包含在本包中：')
            lines.extend('- ' + cid for cid in missing)
        _zip_text(zf, '说明.txt', '\n'.join(lines) + '\n')
    return out.getvalue()


def browser_candidates():
    env = os.environ.get('BABYMIND_BROWSER')
    paths = []
    if env:
        paths.append(env)
    paths += [
        r'C:/Program Files/Google/Chrome/Application/chrome.exe',
        r'C:/Program Files (x86)/Google/Chrome/Application/chrome.exe',
        r'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
        r'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
    ]
    for name in ('chrome', 'google-chrome', 'chromium', 'chromium-browser', 'msedge'):
        found = shutil.which(name)
        if found:
            paths.append(found)
    seen, out = set(), []
    for p in paths:
        key = str(p).lower()
        if key not in seen and Path(p).is_file():
            seen.add(key)
            out.append(str(p))
    return out


def html_to_pdf(html_text, timeout=45):
    errors = []
    for browser in browser_candidates():
        try:
            with tempfile.TemporaryDirectory(prefix='babymind-export-') as td:
                root = Path(td)
                src = root / 'report.html'
                out = root / 'report.pdf'
                src.write_text(html_text, encoding='utf-8')
                cmd = [browser, '--headless=new', '--disable-gpu', '--no-first-run',
                       '--no-pdf-header-footer', '--user-data-dir=' + str(root / 'profile'),
                       '--print-to-pdf=' + str(out), src.as_uri()]
                flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=timeout, creationflags=flags, check=False)
                if out.is_file():
                    data = out.read_bytes()
                    if data.startswith(b'%PDF') and len(data) > 500:
                        return data
                errors.append(f'{Path(browser).name}: 未生成 PDF')
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f'{Path(browser).name}: {type(exc).__name__}')
    if not errors:
        raise ExportError('未找到可用于生成 PDF 的 Chrome 或 Edge 浏览器，请安装后再试。')
    raise ExportError('生成 PDF 失败，请确认本机 Chrome 或 Edge 可用后重试。')


def _fmt_minutes(minutes):
    minutes = max(0, int(round(minutes or 0)))
    if not minutes:
        return '0 分'
    h, m = divmod(minutes, 60)
    return f'{h} 小时 {m} 分' if h and m else (f'{h} 小时' if h else f'{m} 分')


def _fmt_seconds(seconds):
    if seconds is None:
        return '未记录'
    seconds = max(0, int(seconds))
    if seconds < 60:
        return '不足 1 分'
    return _fmt_minutes(seconds / 60)


def summary_html(ctx):
    esc = lambda v: html.escape(str(v if v is not None else ''), quote=True)
    days = ctx.get('days') or []
    reports = ctx.get('reports') or []
    clips = ctx.get('clips') or []
    baby = ctx.get('baby') or {}
    date_from, date_to = ctx.get('date_from', ''), ctx.get('date_to', '')

    def has_care(d):
        return any(d.get(k) for k in ('feed_cnt', 'breast_min', 'bottle_ml', 'pee', 'poop', 'sleep_min', 'med')) \
            or bool(d.get('temp')) or bool(d.get('growth'))

    active = [d for d in days if has_care(d)]
    totals = {k: sum((d.get(k) or 0) for d in days) for k in
              ('feed_cnt', 'breast_min', 'bottle_ml', 'pee', 'poop', 'sleep_min', 'med')}
    temps = [d['temp'] for d in days if isinstance(d.get('temp'), dict) and d['temp'].get('celsius') is not None]
    latest_temp = max(temps, key=lambda t: t.get('ts') or 0) if temps else None
    growths = [d['growth'] for d in days if isinstance(d.get('growth'), dict)]
    latest_growth = max(growths, key=lambda g: g.get('ts') or 0) if growths else None
    growth_text = '—'
    if latest_growth:
        parts = []
        if latest_growth.get('weight_kg') is not None:
            parts.append(f"{latest_growth['weight_kg']} kg")
        if latest_growth.get('height_cm') is not None:
            parts.append(f"{latest_growth['height_cm']} cm")
        growth_text = ' / '.join(parts) or '—'
    temp_text = f"{float(latest_temp['celsius']):.1f}℃" if latest_temp else '—'
    baby_name = baby.get('name') or '当前宝宝'
    baby_bits = [baby_name]
    if baby.get('sex') == 'boy':
        baby_bits.append('男宝')
    elif baby.get('sex') == 'girl':
        baby_bits.append('女宝')
    if baby.get('birthday'):
        baby_bits.append('生日 ' + str(baby['birthday']))

    metrics = [
        ('喂奶', f"{totals['feed_cnt']} 次", f"亲喂 {totals['breast_min']} 分 · 瓶喂 {totals['bottle_ml']} ml"),
        ('大小便', f"小便 {totals['pee']} · 大便 {totals['poop']}", '记录次数'),
        ('睡眠', _fmt_minutes(totals['sleep_min']), '累计时长'),
        ('体温', temp_text, ('最近 ' + clock8(latest_temp['ts']).strftime('%m-%d %H:%M')) if latest_temp else '未测量'),
        ('生长', growth_text, ('最近 ' + clock8(latest_growth['ts']).strftime('%m-%d')) if latest_growth else '未记录'),
        ('用药', f"{totals['med']} 次", '记录次数'),
    ]
    metric_html = ''.join(
        f'<div class="metric"><span class="m-label">{esc(a)}</span><b>{esc(b)}</b><small>{esc(c)}</small></div>'
        for a, b, c in metrics)

    care_rows = []
    for d in active:
        g = d.get('growth') if isinstance(d.get('growth'), dict) else None
        gtext = ''
        if g:
            gbits = []
            if g.get('weight_kg') is not None:
                gbits.append(f"{g['weight_kg']} kg")
            if g.get('height_cm') is not None:
                gbits.append(f"{g['height_cm']} cm")
            gtext = ' / '.join(gbits)
        t = d.get('temp') if isinstance(d.get('temp'), dict) else None
        temp_text = f"{float(t['celsius']):.1f}" if t else '—'
        care_rows.append(
            '<tr>'
            f"<td>{esc(d.get('date'))}</td><td>{esc(d.get('feed_cnt') or 0)}</td>"
            f"<td>{esc(d.get('breast_min') or 0)}</td><td>{esc(d.get('bottle_ml') or 0)}</td>"
            f"<td>{esc(d.get('pee') or 0)}</td><td>{esc(d.get('poop') or 0)}</td>"
            f"<td>{esc(_fmt_minutes(d.get('sleep_min') or 0))}</td>"
            f"<td>{esc(temp_text)}</td>"
            f"<td>{esc(gtext or '—')}</td><td>{esc(d.get('med') or 0)}</td>"
            '</tr>')
    if not care_rows:
        care_rows.append('<tr><td colspan="10" class="empty">所选范围内没有照护记录。</td></tr>')

    report_rows = []
    for r in reports:
        date = r.get('date')
        if not date or (date_from and date < date_from) or (date_to and date > date_to):
            continue
        stats = r.get('stats') if isinstance(r.get('stats'), dict) else {}
        turns = (stats.get('turnL') or 0) + (stats.get('turnR') or 0)
        near = (stats.get('nearL') or 0) + (stats.get('nearR') or 0)
        report_rows.append(
            '<tr>'
            f"<td>{esc(date)}</td><td>{esc(_fmt_seconds(r.get('seconds') if r.get('seconds') is not None else None))}</td>"
            f"<td>{esc(stats.get('body') or 0)}</td><td>{esc(turns)}</td>"
            f"<td>{esc(near)}</td><td>{esc(stats.get('multi') or 0)}</td>"
            '</tr>')
    if not report_rows:
        report_rows.append('<tr><td colspan="6" class="empty">所选范围与设备近 7 天看护统计无交集。</td></tr>')

    clip_rows = []
    for c in clips[:20]:
        labels = c.get('labels') or ev.clip_labels(c.get('why'))
        sec = max(0, ((c.get('last') or 0) - (c.get('first') or 0)) / 1000)
        clip_rows.append(
            '<tr>'
            f"<td>{esc(full_time8(c.get('ts') or 0))}</td><td>{esc(ev.level_name(c.get('level', 0)))}</td>"
            f"<td>{esc('、'.join(labels))}</td><td>{sec:.1f} 秒</td>"
            '</tr>')
    clip_note = ''
    if len(clips) > 20:
        clip_note = f'<p class="note">共 {len(clips)} 段，上表仅列出最近的 20 段；完整清单请导出录像抽帧 ZIP。</p>'

    demo_banner = ('<div class="demo">演示模式：本摘要使用合成模拟数据，不含真实拍摄或照护记录。</div>'
                   if ctx.get('demo') else '')

    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>BabyMind 看护摘要 {esc(date_from)} 至 {esc(date_to)}</title>
<style>
@page {{ size: A4; margin: 13mm 13mm 15mm; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; color: #2c342f; font: 11.5px/1.65 "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif; }}
header {{ display: flex; align-items: flex-end; justify-content: space-between; gap: 12px;
  padding-bottom: 10px; border-bottom: 3px solid #286554; }}
.brand {{ font-size: 21px; font-weight: 700; color: #1e4f42; letter-spacing: .3px; }}
.brand small {{ display: block; font-size: 11px; color: #74857a; font-weight: 500; letter-spacing: 0; }}
.head-right {{ text-align: right; font-size: 10.5px; color: #6d7b72; }}
h1 {{ font-size: 18px; margin: 14px 0 2px; color: #24342d; }}
.sub {{ color: #6d7b72; font-size: 11px; margin-bottom: 10px; }}
.demo {{ background: #fff3df; border: 1px solid #f0d6ae; color: #8c4d24; padding: 7px 10px; border-radius: 8px; margin: 8px 0; font-weight: 600; }}
h2 {{ font-size: 13px; color: #1e4f42; margin: 15px 0 6px; padding-left: 8px; border-left: 3px solid #b9633f; }}
.metrics {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 8px 0 4px; }}
.metric {{ background: #f8f4ea; border: 1px solid #ebe0cf; border-radius: 9px; padding: 7px 10px; }}
.m-label {{ display: block; font-size: 10px; color: #7a8790; }}
.metric b {{ display: block; font-size: 14px; color: #24342d; line-height: 1.4; }}
.metric small {{ display: block; font-size: 9.5px; color: #7c8980; }}
table {{ width: 100%; border-collapse: collapse; margin: 4px 0 4px; font-size: 10.5px; }}
th {{ background: #eef3ee; color: #284b3e; font-weight: 600; text-align: left; padding: 5px 6px; border-bottom: 1px solid #d8e2da; }}
td {{ padding: 5px 6px; border-bottom: 1px solid #eee7db; vertical-align: top; }}
tr {{ page-break-inside: avoid; }}
td.empty {{ text-align: center; color: #8a948d; padding: 12px; }}
.note {{ font-size: 10px; color: #7c8980; margin: 3px 0 0; }}
.disclaimer {{ margin-top: 16px; padding-top: 8px; border-top: 1px dashed #d9cfbf; font-size: 9.5px; color: #76827a; line-height: 1.7; }}
</style></head><body>
<header>
  <div class="brand">BabyMind 松果看护<small>看护摘要 · 电脑端导出</small></div>
  <div class="head-right">统计范围：{esc(date_from)} 至 {esc(date_to)}<br>导出时间：{esc(full_time8(ctx.get('generated_at') or time.time()))}</div>
</header>
<h1>{esc(baby_name)} · 看护摘要</h1>
<div class="sub">{esc(' · '.join(baby_bits))}　｜　数据来源：松果 CAM 设备端（照护记录、日统计与录像片段）</div>
{demo_banner}
<h2>照护概览</h2>
<div class="metrics">{metric_html}</div>
<h2>每日照护明细</h2>
<table><thead><tr><th>日期</th><th>喂奶</th><th>亲喂(分)</th><th>瓶喂(ml)</th><th>小便</th><th>大便</th><th>睡眠</th><th>体温(℃)</th><th>生长</th><th>用药</th></tr></thead>
<tbody>{''.join(care_rows)}</tbody></table>
<p class="note">仅列出所选范围内有照护记录的日期（共 {len(active)} 天 / 范围 {len(days)} 天）。</p>
<h2>看护统计（设备近 7 天）</h2>
<table><thead><tr><th>日期</th><th>已记录看护</th><th>身体活动</th><th>转头</th><th>手近脸</th><th>多人入镜</th></tr></thead>
<tbody>{''.join(report_rows)}</tbody></table>
<h2>录像与提醒片段</h2>
<table><thead><tr><th>时间</th><th>级别</th><th>触发原因</th><th>时长</th></tr></thead>
<tbody>{''.join(clip_rows) or '<tr><td colspan="4" class="empty">所选范围内相机上没有仍保留的录像片段。</td></tr>'}</tbody></table>
{clip_note}
<p class="note">最近设备事件（落在所选范围内）：{int(ctx.get('recent_event_count') or 0)} 条。</p>
<div class="disclaimer">
  说明：本摘要由电脑端按需生成，电脑不保存主数据；照护记录的权威副本保存在松果 CAM 的 care.db，看护统计与录像保存在相机运行目录。相机点位提醒来自姿态与关键点的规则判断，属于候选提醒；AI 复核与相机提醒分开显示，互不替代。汇总数字来自设备端按东八区自然日计算的日统计，可能因记录补录或仍在进行中的睡眠而变化。本摘要仅供家庭照护记录与沟通使用，不作为医疗诊断依据。
</div>
</body></html>'''
