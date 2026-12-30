"""In-process Windows desktop companion. Only non-sensitive status reaches the shell."""
import os
import sys
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

WIDTH, HEIGHT = 308, 82
COMMANDS = {'hide': 1, 'restore': 2, 'floating': 3, 'notify': 4}


def validate_action(data):
    op = data.get('op')
    if op in ('hide', 'restore') and len(data) == 1:
        return COMMANDS[op], False
    if op in ('floating', 'notify') and len(data) == 2 and type(data.get('value')) is bool:
        return COMMANDS[op], data['value']
    raise ValueError('desktop')


def summary(status, now=None):
    """Build the card from metadata only. Don't show an old frame rate as live."""
    alerts = status['alerts']
    unread = sum(not row['read'] for row in alerts['items'])
    pending = any(not row['read'] and not row.get('resolved') and
                  not row.get('previous_source') for row in alerts['items'])
    quiet = (alerts['quiet'] + 59) // 60
    now = time.time() if now is None else now
    stale = (not status.get('updated') or now - status['updated'] > 10
             or (status.get('age') or 0) > 3)
    fps = status.get('fps')
    demo = status.get('mode') == 'demo'
    if not status.get('online'):
        title, tone = ('连接中', 'idle') if status.get('connecting') else ('相机离线', 'warn')
    elif stale:
        title, tone = '数据延迟', 'warn'
    elif isinstance(fps, (int, float)) and 0 <= fps < 1:
        title, tone = '帧率偏低', 'warn'
    else:
        title, tone = ('演示设备' if demo else '相机在线'), 'ok'
    label = f'{fps:.1f} fps' if status.get('online') and not stale and isinstance(fps, (float, int)) else ''
    info = f'{unread} 条未读' if unread else '暂无未读'
    if quiet:
        info += f'  ·  静音 {quiet} 分钟'
    elif unread:
        info += '  ·  点箭头查看'
    else:
        info += '  ·  松果看护'
    return title, label, info, tone, bool(pending and not quiet)


def new_notification(status, after):
    a = status['alerts']
    if a['quiet'] or after is None:
        return None
    for row in a['items']:
        if row['id'] <= after:
            break
        if row['read'] or row['silent'] or row.get('resolved') or row.get('previous_source'):
            continue
        if row['kind'] == 'test':
            return '测试提醒已送达。'
        if status['mode'] != 'demo':
            return '有新的看护提醒，请打开松果看护查看。'
    return None


@lru_cache(maxsize=6)
def _font(size, bold=False):
    from PIL import ImageFont
    fonts = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts'
    try:
        return ImageFont.truetype(str(fonts / ('msyhbd.ttc' if bold else 'msyh.ttc')), size)
    except OSError:
        return ImageFont.truetype(str(fonts / 'simsun.ttc'), size)


def _face(draw, x, y, size):
    def dot(cx, cy, r, color):
        draw.ellipse([x + (cx-r)*size, y + (cy-r)*size, x + (cx+r)*size, y + (cy+r)*size], fill=color)
    dot(.5, .5, .50, '#ffcc97')
    dot(.5, .54, .33, '#fff5e2')
    dot(.39, .51, .045, '#60412f')
    dot(.61, .51, .045, '#60412f')
    draw.arc([x+size*.42, y+size*.55, x+size*.58, y+size*.68],
             15, 165, fill='#60412f', width=max(2, int(size*.035)))


def tray_art(tone):
    from PIL import Image, ImageDraw
    image = Image.new('RGBA', (96, 96))
    draw = ImageDraw.Draw(image)
    _face(draw, 0, 0, 94)
    draw.ellipse((56, 56, 95, 95), fill='#fff8ee')
    draw.ellipse((61, 61, 90, 90), fill=tone)
    return image.resize((32, 32), Image.Resampling.LANCZOS)


def card_image(details):
    from PIL import Image, ImageDraw
    title, fps, info, tone, pending = details
    ink = {'ok':'#205e4b', 'warn':'#a7422a', 'idle':'#716b5e'}[tone]
    image = Image.new('RGB', (WIDTH*2, HEIGHT*2), '#fffcf5')
    pen = ImageDraw.Draw(image)
    pen.rounded_rectangle((1,1,WIDTH*2-2,HEIGHT*2-2), radius=36, outline='#e2d9c7', width=3)
    _face(pen, 28, 34, 96)
    pen.ellipse((94,99,126,131), fill=ink, outline='#fffcf5', width=5)
    pen.text((148, 51), title, fill=ink, font=_font(32, True), anchor='lm')
    pen.text((304, 52), fps, fill='#6b776f', font=_font(26), anchor='lm')
    pen.text((148, 110), info, fill='#a7422a' if pending else '#5a6c62', font=_font(25), anchor='lm')
    pen.ellipse((462, 50, 526,114), fill='#e0eee5')
    pen.line([(486,68),(501,82),(486,96)], fill='#205e4b', width=5)
    for d in (-1,1):
        pen.line([(555,82+d*11),(577,82-d*11)], fill='#6b776f',width=4)
    return image.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)


@contextmanager
def attach(service, pid):
    """The main window owns the tray. A shell failure must leave it accessible."""
    tray = None
    if service is not None and sys.platform == 'win32':
        try:
            from .win_tray import WindowsTray
            tray = WindowsTray(service, pid)
            tray.start()
            service.desktop = tray
        except Exception as exc:
            print('桌面托盘暂不可用，主窗口仍可使用。', type(exc).__name__, flush=True)
    try:
        yield tray
    finally:
        if tray is not None:
            service.desktop = None
            tray.stop()
