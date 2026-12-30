"""Local rendering only. Coordinates are relative to the physical display."""
from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache
from pathlib import Path
import math
import os

FONT='/maixapp/share/font/SourceHanSansCN-Regular.otf' if os.name!='nt' else 'C:/Windows/Fonts/msyh.ttc'
FONTS=Path(__file__).resolve().parent
if os.name=='nt':FONTS=FONTS.parents[1]/'outputs/camera'
LEAF='#286554'
CREAM='#fff9ef'
MINT='#93ebce'
GOLD='#ffda99'

@lru_cache(maxsize=24)
def font(size,medium=False):
    weight='Medium' if medium else 'Regular'
    try:return ImageFont.truetype(str(FONTS/f'ResourceHanRoundedCN-{weight}.ttf'),size)
    except OSError:return ImageFont.truetype(FONT,size)

@lru_cache(maxsize=3)
def wordmark(width):
    """Rounded monoline lettering on a 256 x 60 grid."""
    scale=4
    im=Image.new('RGBA',(256*scale,60*scale))
    d=ImageDraw.Draw(im)
    cocoa='#85462e'
    apricot='#f28754'
    def dot(x,y,r,color):
        x+=shift
        d.ellipse(tuple(round(v*scale) for v in (x-r,y-r,x+r,y+r)),fill=color)
    def stroke(color,start,*segments):
        points=[start]
        for seg in segments:
            if len(seg)==2:
                points.append(seg)
                continue
            x,y=points[-1]
            a,b,c,e,f,g=seg
            for i in range(1,21):
                t=i/20
                u=1-t
                points.append((u**3*x+3*u*u*t*a+3*u*t*t*c+t**3*f,
                               u**3*y+3*u*u*t*b+3*u*t*t*e+t**3*g))
        d.line([(round((x+shift)*scale),round(y*scale)) for x,y in points],fill=color,width=8*scale,joint='curve')
        for x,y in (points[0],points[-1]):dot(x,y,4,color)

    # Two small ears sit on the capital B.
    shift=0
    for x in (8,27):
        dot(x,10,6,cocoa)
        dot(x,10,3,apricot)
    stroke(cocoa,(8,42),(8,13),(32,7,36,27,16,27),(37,24,37,47,8,42))
    def bowl(x,color):
        stroke(color,(x+19,32),(x+19,17,x,17,x,32),(x,47,x+19,47,x+19,32))
    shift=2
    bowl(39,cocoa)
    stroke(cocoa,(58,22),(58,42))
    bowl(73,cocoa)
    stroke(cocoa,(73,11),(73,40))
    stroke(cocoa,(102,22),(111,42))
    stroke(cocoa,(121,22),(113,44),(111,51,108,54,103,53))
    shift=5
    stroke(LEAF,(132,42),(134,14),(135,8,139,10,140,14),(148,31),
           (156,14),(158,9,162,10,162,14),(165,42))
    dot(148,31,4,LEAF)
    stroke(LEAF,(178,24),(178,42))
    dot(175,11,4.3,apricot)
    dot(181,11,4.3,apricot)
    d.polygon([((x+shift)*scale,y*scale) for x,y in [(171,12),(185,12),(178,19)]],fill=apricot)
    stroke(LEAF,(191,22),(191,42))
    stroke(LEAF,(191,32),(191,18,209,16,209,31),(209,42))
    shift=8
    bowl(220,LEAF)
    stroke(LEAF,(239,11),(239,42))
    return im.resize((width,round(width*60/256)),Image.Resampling.LANCZOS)

@lru_cache(maxsize=4)
def bear(size,blink=False):
    # Oversample the mascot once, then reuse it on status refreshes.
    im=Image.new('RGBA',(400,400))
    d=ImageDraw.Draw(im)
    def oval(x,y,a,b,c):
        d.ellipse((x-a,y-b,x+a,y+b),fill=c)
    dark='#563a30'
    fur='#db9d69'
    oval(200,192,182,182,'#ffda97')
    for x in (88,312):
        oval(x,98,53,53,'#ba805b')
        oval(x,98,31,31,'#ffc7aa')
    d.rounded_rectangle((45,59,355,321),radius=124,fill=fur)
    for x in (142,258):
        if blink:d.arc((x-14,164,x+14,183),0,180,fill=dark,width=6)
        else:
            oval(x,176,11,13,dark)
            oval(x-3,171,3,3,'white')
        oval(106 if x<200 else 294,209,22,12,'#f48e77')
    oval(200,225,58,47,CREAM)
    oval(200,204,18,11,dark)
    d.line((200,214,200,229),dark,6)
    for x in (185,215):d.arc((x-16,210,x+16,238),10,170,fill=dark,width=6)
    for x,y,r in [(61,335,60),(151,335,72),(247,334,74),(338,338,61)]:
        oval(x,y,r,51,'#fffefa')
    for x in (90,310):oval(x,299,46,32,fur)
    return im.resize((size,size),Image.Resampling.LANCZOS)

@lru_cache(maxsize=3)
def night_wordmark(width):
    logo=wordmark(width).copy()
    data=logo.get_flattened_data() if hasattr(logo,'get_flattened_data') else logo.getdata()
    logo.putdata([(247,194,147,a) if r>g else (155,222,195,a) for r,g,b,a in data])
    return logo


# BabyMonitor's daily artwork (art.svg and panels.svg) packed at camera
# resolution. The board needs only Pillow and this small indexed PNG.
@lru_cache(maxsize=1)
def atlas():
    with Image.open(Path(__file__).with_name('panel.png')) as sheet:
        return sheet.convert('RGBA')


@lru_cache(maxsize=24)
def sprite(name, width, night):
    boxes = {'scene': (0, 0, 300, 252), 'camera': (300, 0, 480, 125),
             'movie': (300, 126, 380, 206), 'chart': (380, 126, 460, 206)}
    if name in boxes:
        box = boxes[name]
    else:
        x = ('lens', 'bell', 'sun', 'sleep', 'gear', 'clock').index(name) * 80
        box = (x, 252, x + 80, 332)
    art = atlas().crop(box)
    art = art.resize((width, round(width * art.height / art.width)), Image.Resampling.LANCZOS)
    if night:
        opacity = .48 if name in ('scene', 'camera') else .72
        art.putalpha(art.getchannel('A').point(lambda value: round(value * opacity)))
    return art


def mark(n):
    im = Image.new('RGB', (n, n), '#eef3ff')
    camera = sprite('camera', round(n*1.2), False)
    im.paste(camera, ((n-camera.width)//2, (n-camera.height)//2), camera)
    return im


MIN_LIGHT, MAX_LIGHT = 1, 100
DELAYS = (15, 30, 60, 120, 0)
PAGES = ('home', 'activity', 'settings')
LIVE = ('live', 'wait', 'lost', 'check')


def body(w, h):
    # Keep a full-width work area on the portrait display.
    return (96, 58, w - 12, h - 12) if w > h else (12, 62, w - 12, h - 100)


@lru_cache(maxsize=16)
def controls(w, h, page):
    """One set of pixel bounds for drawing and touch, including modal screens."""
    if page in ('finder','region'):
        edit = page == 'region'
        names = ('discard','center','full','save') if edit else ('back','edit','grid')
        if w > h:
            tops = (14, 192, 276, 394) if edit else (16, 258, 380)
            return {key:(h+10, y, w-10, y+(72 if edit else 84)) for key,y in zip(names,tops)}
        return {key:(6+i*w//len(names), w+58, (i+1)*w//len(names)-6, h-14)
                for i,key in enumerate(names)}
    if page == 'pairing':
        return {'unpair': (18,h-78,w//2-6,h-18), 'pair_back': (w//2+6,h-78,w-18,h-18)}
    if page == 'error':
        return {'exit': (w//5, h-94, 4*w//5, h-20)}
    if page == 'confirm':
        # The confirm key must not overlap either shortcut that opened it.
        mid, y = w//2, controls(w, h, 'home')['record'][1]-80
        span = min(238, mid-28)
        return {'cancel': (mid-span, y, mid-6, y+66),
                'confirm': (mid+6, y, mid+span, y+66)}
    rects = {}
    for i, name in enumerate((*PAGES, 'theme')):
        if w > h:
            top = 88 + (h-92)*i//4
            rects[name] = (6, top, 78, 88+(h-92)*(i+1)//4-6)
        else:
            rects[name] = (6+w*i//4, h-81, w*(i+1)//4-6, h-7)
    x, y, r, b = body(w, h)
    if page == 'home':
        for i, name in enumerate(('preview', 'record', 'mic')):
            step = (r-x+10)/3
            rects[name] = (x+round(i*step), y+round((b-y)*.57), x+round((i+1)*step)-10, b)
    if page == 'settings':
        step = (b-y)//6
        a, z = x+144, r-14
        rects['brightness'] = (a, y, z-56, y+step)
        for i, v in enumerate(DELAYS):
            rects[('delay', v)] = (a+(z-a)*i//len(DELAYS), y+step,
                                   a+(z-a)*(i+1)//len(DELAYS), y+2*step)
        rects['auto'] = (x, y+2*step, r, y+3*step)
        rects['pair'] = (x, y+3*step+10, r, y+3*step+55)
        mid = (x+r)//2
        rects['exit'] = (x, b-step+6, mid-5, b)
        rects['listen'] = (mid+5, b-step+6, r, b)
    return rects


def light_track(rect):
    x, y, r, b = rect
    return x+15, r-15, (y+b)//2


def light_at(w, h, x):
    a, z, _ = light_track(controls(w, h, 'settings')['brightness'])
    ratio = max(0, min(1, (x-a)/(z-a)))
    return MIN_LIGHT + round(ratio*(MAX_LIGHT-MIN_LIGHT))


def hit(w, h, page, x, y):
    for key, (l, t, r, b) in controls(w, h, page).items():
        if l <= x < r and t <= y < b:
            return key
    return None


def scene_box(w, h):
    x, y, r, _ = body(w, h)
    bottom = controls(w, h, 'home')['preview'][1]-12
    width = min(round((bottom-y)*300/252), (r-x)//2)
    return r-width, bottom-round(width*252/300), r, bottom


POSES = 48


@lru_cache(maxsize=1)
def motion_sheet():
    # Keep 48 indexed poses (~2.7 MiB), not 48 full RGB screen buffers.
    with Path(__file__).with_name('rocking.png').open('rb') as stream:
        sheet = Image.open(stream)
        sheet.load()
    return sheet


class RockingBear:
    """Only the scene changes between status updates. Reuse the text and controls."""
    def __init__(self, canvas, night):
        self.canvas = canvas
        box = scene_box(*canvas.size)
        self.origin = box[:2]
        self.background = canvas.crop(box)
        self.night = night

    def draw(self, index):
        x, y = (index % 8)*264, (index // 8)*222
        frame = motion_sheet().crop((x, y, x+264, y+222)).convert('RGBA')
        if frame.size != self.background.size:
            frame = frame.resize(self.background.size, Image.Resampling.BILINEAR)
        if self.night:
            frame.putalpha(frame.getchannel('A').point(lambda v: round(v*.48)))
        self.canvas.paste(self.background, self.origin)
        self.canvas.paste(frame, self.origin, frame)
        return self.canvas


@lru_cache(maxsize=20)
def symbol(name, color):
    # Monochrome navigation glyphs at 4x for clean edges on the small panel.
    im = Image.new('RGBA', (128, 128))
    d = ImageDraw.Draw(im)
    def line(*points):
        d.line([(4*x, 4*y) for x, y in points], fill=color, width=9, joint='curve')
    if name == 'home':
        line((2, 15), (16, 3), (30, 15))
        line((6, 12), (6, 28), (13, 28), (13, 19), (19, 19), (19, 28), (26, 28), (26, 12))
    elif name == 'activity':
        line((4, 4), (4, 28), (29, 28))
        for x, y in ((11, 14), (18, 6), (25, 11)):
            line((x, y), (x, 23))
    elif name == 'settings':
        points = []
        for i in range(32):
            angle = math.pi * (i-.5)/16
            rad = 14 if i%4 < 2 else 11
            points.append((16+rad*math.cos(angle), 16+rad*math.sin(angle)))
        line(*points, points[0])
        d.ellipse((46, 46, 82, 82), outline=color, width=8)
    elif name == 'wifi':
        for rad in (60, 40, 21):
            d.arc((64-rad, 108-rad, 64+rad, 108+rad), 222, 318, fill=color, width=10)
        d.ellipse((57, 101, 71, 115), fill=color)
    elif name == 'moon':
        d.ellipse((13, 14, 111, 112), outline=color, width=9)
        d.ellipse((46, -11, 142, 85), fill=(0, 0, 0, 0))
        d.arc((46, -11, 142, 85), 68, 208, fill=color, width=9)
        line((24, 3), (24, 12))
        line((19, 7), (29, 7))
    elif name == 'sun':
        d.ellipse((36, 36, 92, 92), outline=color, width=9)
        for i in range(8):
            a = math.pi*i/4
            line(*[(16+r*math.cos(a), 16+r*math.sin(a)) for r in (10, 15)])
    return im.resize((28, 28), Image.Resampling.LANCZOS)


class Screen:
    def __init__(self, w, h, night, canvas=None):
        self.w, self.h, self.night = w, h, night
        self.paper, self.card, self.line, self.ink, self.muted, self.accent, self.soft, self.ok, self.danger = (
            ('#0d1018', '#191f2a', '#2b3342', '#eee3d0', '#c3bcb5', '#f1c28b', '#384153', '#8bbba0', '#e9897f')
            if night else
            ('#eef3ff', '#fffefc', '#dce4ef', '#1d304c', '#415571', '#315588', '#dfeafb', '#277662', '#ad3b40'))
        self.im = canvas if canvas is not None else Image.new('RGB', (w, h), self.paper)
        self.d = ImageDraw.Draw(self.im)
        self.area = body(w, h)

    def text(self, x, y, value, size, color=None, anchor='mm', limit=None, bold=False):
        f = font(size, bold)
        while limit and size > 13 and self.d.textlength(value, font=f) > limit:
            size -= 1
            f = font(size, bold)
        self.d.text((round(x), round(y)), value, font=f, fill=color or self.ink, anchor=anchor)

    def box(self, rect, fill=None, radius=16, outline=None):
        self.d.rounded_rectangle(rect, radius, fill or self.card, outline=outline)

    def paste(self, image, x, y):
        self.im.paste(image, (round(x-image.width/2), round(y-image.height/2)), image)

    def icon(self, name, width, x, y):
        self.paste(sprite(name, width, self.night), x, y)

    def button(self, rect, label, primary=False, size=21):
        x, y, r, b = rect
        self.box(rect, self.accent if primary else self.soft, 12)
        self.text((x+r)/2, (y+b)/2, label, size, self.paper if primary else self.accent,
                  limit=r-x-10, bold=True)

    def shell(self, page, clock, network):
        x, y, r, b = self.area
        if self.w > self.h:
            self.d.rectangle((0, 0, 83, self.h), self.card)
            self.d.line((83, 0, 83, self.h), self.line)
            self.icon('camera', 94, 42, 41)
        else:
            self.d.rectangle((0, b+12, self.w, self.h), self.card)
            self.d.line((0, b+12, self.w, b+12), self.line)
        keys = controls(self.w, self.h, page)
        for name, label in zip((*PAGES, 'theme'), ('看护', '动态', '设备', '日间' if self.night else '夜间')):
            l, t, a, z = keys[name]
            cx, cy = (l+a)/2, (t+z)/2
            color = self.muted
            if name == page:
                self.box(keys[name], self.soft if self.night else self.accent, 14)
                color = self.accent if self.night else self.card
            glyph = ('sun' if self.night else 'moon') if name == 'theme' else name
            self.paste(symbol(glyph, color), cx, cy-12)
            self.text(cx, cy+17, label, 19, color, bold=True)
        self.text(x+4, y/2, {'home':'松果看护', 'settings':'设备设置', 'activity':'看护动态'}[page],
                  23, anchor='lm', bold=True)
        self.text((x+r)/2, y/2, clock, 30, bold=True)
        color = self.ok if network == '局域网可用' else self.muted
        self.paste(symbol('wifi', color), r-108, y/2-3)
        self.text(r-4, y/2, network, 17, color, 'rm')
        return keys

    def home(self, keys, key, detail, elapsed, privacy, animate):
        x, y, r, _ = self.area
        bottom = keys['preview'][1]-12
        height = bottom-y
        warning = key in ('lost', 'check')
        sky = ('#39232a' if self.night else '#7b3640') if warning else ('#182235' if self.night else '#2a466f')
        fg, sub = ('#eee3d0', '#c3bcb5') if self.night else ('#fffaf0', '#deebff')
        self.box((x, y, r, bottom), sky, 18)
        ax, ay, _, _ = scene_box(self.w, self.h)
        if not animate:
            art = sprite('scene', r-ax, self.night)
            self.im.paste(art, (ax, ay), art)
        left, limit = x+22, ax-x-26
        dot = '#ffd18a' if key != 'live' else '#8de2bc'
        cy = y+round(height*.18)
        self.d.ellipse((left, cy-5, left+10, cy+5), dot)
        state_label = {'live':'看护中', 'wait':'取景状态', 'lost':'相机连接', 'check':'看护提醒'}
        self.text(left+20, cy, state_label[key], 20, fg, 'lm', bold=True)
        if key == 'live':
            headline, _, note = detail.partition('·')
            title, note = headline.strip() or '正在观察', note.strip() or '本机分析'
        else:
            title = {'wait':'等待入镜', 'lost':'画面中断', 'check':'请查看现场'}[key]
            note = detail or ('正在恢复相机' if key == 'lost' else '请检查位置和看护区域')
        self.text(left-2, y+height*.45, title, 48, fg, 'lm', limit, True)
        self.text(left, y+height*.69, note, 20, '#ffdfab' if warning else sub, 'lm', limit)
        self.text(left, y+height*.86, '已运行  '+elapsed, 17, sub, 'lm', limit)

        colors = (('#182826', '#233e39'), ('#261e23', '#402a30'), ('#27241e', '#403829')) if self.night else (
                  ('#f5fbf8', '#daefe7'), ('#fff6f4', '#f8e3e3'), ('#fffaee', '#f8ecd0'))
        for i, (action, icon, name, value) in enumerate((
                ('preview', 'lens', '取景预览', '查看画面'),
                ('record', 'movie', '事件录像', privacy[0]),
                ('mic', 'bell', '哭声提示', privacy[1]))):
            rect = keys[action]
            a, t, z, b = rect
            cx, h = (a+z)/2, b-t
            bg, strip = colors[i]
            self.box(rect, bg, outline=self.line)
            self.icon(icon, min(76, round(h*.4)), cx, t+.25*h)
            self.text(cx, t+h*.57, name, 25, bold=True)
            self.box((a+10, b-49, z-10, b-10), strip, 10)
            color = self.ok if value in ('监听中','正在录制','保存中') else self.muted
            if '异常' in value or '重试' in value or value == '队列已满':
                color = self.danger
            self.text(cx, b-30, value, 18, color, limit=z-a-26, bold=True)

    def activity(self, today, recent):
        x, y, r, b = self.area
        top = y+round((b-y)*.34)
        self.box((x, y, r, top-12), outline=self.line)
        self.icon('chart', 32, x+30, y+25)
        self.text(x+54, y+25, '今日动作', 20, anchor='lm', bold=True)
        self.text(r-16, y+25, '姿态估算', 16, self.muted, 'rm')
        for i, (name, value) in enumerate(zip(('活动段', '扭头', '挥手', '踢腿'), today)):
            a, cx = x+(r-x)*i//4, x+(r-x)*(2*i+1)//8
            if i:
                self.d.line((a, y+52, a, top-26), self.line)
            self.text(cx, (y+top)//2+1, value, 30, self.accent, limit=(r-x)//4-8, bold=True)
            self.text(cx, top-34, name, 17, self.muted)
        self.box((x, top, r, b), outline=self.line)
        self.icon('clock', 32, x+30, top+26)
        self.text(x+54, top+26, '最近记录', 20, anchor='lm', bold=True)
        if not recent:
            self.text((x+r)//2, (top+b)//2+18, '暂无活动记录', 20, self.muted)
        for i, (stamp, label, alert) in enumerate(recent):
            step = (b-top-56)/4
            ty = round(top+50+i*step)
            cy = round(ty+step/2)
            self.d.line((x+16, ty, r-16, ty), self.line)
            self.d.ellipse((x+22, cy-4, x+30, cy+4), self.danger if alert else self.accent)
            self.text(x+44, cy, label, 19, self.danger if alert else self.ink, 'lm', r-x-220)
            self.text(r-18, cy, stamp, 17, self.muted, 'rm')

    def brightness(self, value):
        rect = controls(self.w, self.h, 'settings')['brightness']
        a, z, cy = light_track(rect)
        cx = a+round((z-a)*(value-MIN_LIGHT)/(MAX_LIGHT-MIN_LIGHT))
        self.d.rectangle((rect[0], cy-18, self.area[2]-6, cy+18), self.card)
        self.box((a-6, cy-5, z+6, cy+5), '#414b5e' if self.night else '#ccd9ed', 5)
        self.box((a-6, cy-5, cx+4, cy+5), self.accent, 5)
        self.d.ellipse((cx-14, cy-14, cx+14, cy+14), fill=self.card, outline=self.accent, width=3)
        self.text(self.area[2]-16, cy, f'{value}%', 18, self.muted, 'rm', bold=True)

    def delay_picker(self, keys, delay):
        a, y, _, b = keys[('delay', DELAYS[0])]
        r = keys[('delay', DELAYS[-1])][2]
        cy = (y+b)//2
        self.box((a, cy-23, r, cy+23), self.paper, 13, self.line)
        for i, v in enumerate(DELAYS):
            x, _, z, _ = keys[('delay', v)]
            label = f'{v} 秒' if 0 < v < 60 else f'{v//60} 分' if v else '常亮'
            if v == delay:
                self.box((x+3, cy-20, z-3, cy+20), self.accent, 10)
            elif i and DELAYS[i-1] != delay:
                self.d.line((x, cy-9, x, cy+9), '#414b5e' if self.night else '#c8d5e9')
            self.text((x+z)/2, cy, label, 16, self.paper if v == delay else self.muted,
                      limit=z-x-10, bold=v == delay)

    def settings(self, keys, options, metrics, hold):
        x, y, r, b = self.area
        step = (b-y)//6
        self.box((x, y, r, y+3*step), outline=self.line)
        for i, (icon, label) in enumerate((('sun','屏幕亮度'), ('sleep','自动息屏'), ('gear','开机自启'))):
            top = y+i*step
            cy = top+step//2
            if i:
                self.d.line((x+12, top, r-12, top), self.line)
            self.icon(icon, 34, x+27, cy)
            self.text(x+50, cy-10 if i < 2 else cy, label, 19, anchor='lm', bold=True)
            if i < 2:
                note = ('夜间模式' if self.night else '日间模式') if i == 0 else '轻触屏幕唤醒'
                self.text(x+50, cy+14, note, 14, self.muted, 'lm')
        self.brightness(options['light'])
        self.delay_picker(keys, options['delay'])
        status = options['auto']
        cy = y+step*2.5
        if status == '其他应用':
            self.text(r-18, cy, '其他应用已自启', 17, self.muted, 'rm')
        else:
            on = status == '已开启'
            self.text(r-90, cy, status, 17, self.muted, 'rm')
            self.box((r-74, cy-16, r-14, cy+16), self.ok if on else self.soft, 16)
            cx = r-31 if on else r-57
            self.d.ellipse((cx-12, cy-12, cx+12, cy+12), self.card)
        top = y+step*3+10
        end = keys['exit'][1]-10
        self.box((x, top, r, end), outline=self.line)
        self.text(x+16, top+23, '扫码配对电脑  ›', 19, self.accent, 'lm', bold=True)
        self.text(r-16, top+23, options['ip'] or '未连接', 18, self.muted, 'rm')
        self.d.line((x+16, top+45, r-16, top+45), self.line)
        for i, (name, value) in enumerate(zip(('已运行', '设备温度', '识别帧率'), metrics)):
            cx, cy = x+(2*i+1)*(r-x)//6, (top+45+end)//2
            self.text(cx, cy-15, name, 16, self.muted)
            self.text(cx, cy+10, value, 20, limit=(r-x)//3-10, bold=True)
        self.box(keys['exit'], '#39232a' if self.night else '#fff3f2', 14, self.line)
        edge = keys['exit'][2]
        self.text((x+edge)/2, (keys['exit'][1]+b)/2, '继续按住以停止' if hold else '长按停止并退出',
                  18, self.danger, bold=True)
        if hold:
            self.box((x+10, b-8, x+10+round((edge-x-20)*hold), b-4), self.danger, 2)
        self.button(keys['listen'], options.get('listen') or '允许电脑听音', bool(options.get('listen')))

    def dialog(self, action, enabled):
        keys = controls(self.w, self.h, 'confirm')
        x, y, _, b = keys['cancel']
        r = keys['confirm'][2]
        self.d = ImageDraw.Draw(self.im, 'RGBA')
        self.d.rectangle((0, 0, self.w, self.h), (8, 18, 34, 175))
        self.box((x-14, y-172, r+14, b+14), radius=20)
        if action == 'record':
            title = '关闭事件录像？' if enabled else '开启事件录像？'
            lines = ('将放弃尚未保存的片段。', '已保存的录像会保留。') if enabled else (
                '全画面录像，不含音频，本机最多保存 7 天。', '持访问码可查看和管理，重启后关闭。')
        elif action == 'listen':
            title = '允许电脑听音 15 分钟？'
            lines = ('将开启麦克风，已配对的电脑可实时听音。', '声音经局域网传送，不存录音，可随时关闭。')
        else:
            title = '开启 AI 哭声提示？'
            lines = ('本次使用麦克风，在本机分析，不保存音频。', 'AI 识别可能误报或漏报，请到现场核对。')
        self.icon('movie' if action == 'record' else 'bell', 48, x+28, y-135)
        self.text(x+64, y-135, title, 24, anchor='lm', bold=True)
        for i, line in enumerate(lines):
            self.text(x+6, y-84+i*34, line, 18, self.muted, 'lm', r-x-10)
        self.button(keys['cancel'], '取消')
        self.button(keys['confirm'], '确认关闭' if enabled else '确认开启', True)


def render(w, h, key, detail='', network='', button='', *, phase=1, metrics=None,
           options=None, night=False, clock='', privacy=('已关闭', '已关闭'),
           pending=None, today=(), recent=(), message='', hold=0, animate=False):
    s = Screen(w, h, night)
    if key in LIVE or key in PAGES:
        page = 'home' if key in LIVE else key
        keys = s.shell(page, clock, network)
        if page == 'settings':
            s.settings(keys, options, metrics, hold)
        elif page == 'activity':
            s.activity(today, recent)
        else:
            s.home(keys, key, detail, metrics[0] if metrics else '00:00', privacy, animate)
        if pending:
            s.dialog(*pending)
        if message:
            x, y, r, _ = s.area
            s.box((x, 4, r, y-4), s.danger, 12)
            s.text((x+r)/2, y/2, message, 19, s.paper, bold=True)
        return s.im
    if key == 'pairing':
        pic,seconds,ask,count=options
        keys=controls(w,h,key)
        s.text(w/2,26,'扫码配对电脑',26,bold=True)
        s.im.paste(pic,((w-pic.width)//2,(h-88-pic.height)//2))
        s.text(w/2,h-110,'请用看护台扫码 · %d 秒后失效'%seconds,19)
        s.button(keys['unpair'],'确认全部解除' if ask else '解除配对 (%d)'%count)
        s.button(keys['pair_back'],'关闭',True)
        return s.im
    if key == 'boot':
        t = 1-(1-phase)**3
        s.icon('camera', round(120+60*t), w/2, h*(.48-.12*t))
        if phase > .18:
            s.text(w/2, .58*h, '松果看护', 34, bold=True)
        if phase > .44:
            s.text(w/2, .68*h, 'BabyMind', 21, s.muted)
        s.box((w*.32, h*.82, w*.68, h*.835), s.soft, 4)
        s.box((w*.32, h*.82, w*(.32+.36*max(.04, phase)), h*.835), s.accent, 4)
        return s.im
    title, sub = {'loading':('正在准备','加载姿态识别模型'), 'camera':('连接相机','等待第一帧画面'),
                  'closing':('正在停止','保存活动记录'), 'error':('启动未完成','请检查相机或设备配置'),
                  'busy':('看护已在运行','请先从原入口停止看护'), 'retry':('正在恢复','重新启动看护服务')}[key]
    s.icon('camera', 180, w/2, h*.33)
    s.text(w/2, h*.56, title, 32, s.danger if key in ('error','busy') else s.ink, bold=True)
    s.text(w/2, h*.68, detail or sub, 20, s.muted)
    if button:
        s.button(controls(w, h, 'error')['exit'], button)
    return s.im


def roi_pixels(box,side):
    return tuple(max(0,min(side-1,round(v*side/640))) for v in box)


def handles(rect):
    # Inset the grips so full-frame corners remain reachable at the bezel.
    x,y,r,b=rect
    return ((x+10,y+10),(r-10,y+10),(x+10,b-10),(r-10,b-10))


@lru_cache(maxsize=6)
def finder_base(w, h, status, grid, night, editing=False):
    s = Screen(w, h, night)
    keys = controls(w, h, 'region' if editing else 'finder')
    side = min(w, h)
    s.d.rectangle((0, 0, side-1, side-1), '#182235')
    s.text(side//2, side//2, '等待画面', 22, '#c3bcb5' if night else '#deebff')
    if editing:
        for key,label in [('discard','取消'),('center','一键居中'),('full','全画面'),('save','保存')]:
            s.button(keys[key],label,key=='save',20)
        if w>h:
            s.text((w+h)//2,119,'调整区域',21,bold=True)
            s.text((w+h)//2,154,status or '拖动框内或四角',17,s.danger if status else s.muted,limit=w-h-14)
        else:
            s.text(w//2,w+29,status or '拖动框内移动，拖动四角缩放',19,s.danger if status else s.ink)
        return s.im
    for key, label in [('back','返回'), ('edit','调整区域'), ('grid','网格开' if grid else '网格关')]:
        l,t,r,b = keys[key]
        x,y = (l+r)//2,(t+b)//2
        active = key == 'grid' and grid
        s.box(keys[key], s.accent if key=='edit' else s.soft if active else s.card, 16, s.line)
        color = s.paper if key=='edit' else s.accent if active else s.ink
        if key == 'back':
            s.d.line((x+11,y-15,x-11,y-15,x-3,y-23),color,3)
            s.d.line((x-11,y-15,x-3,y-7),color,3)
        elif key == 'edit':
            for dx in (-1,1):
                for dy in (-1,1):
                    s.d.line((x+dx*5,y-15+dy*11,x+dx*14,y-15+dy*11,x+dx*14,y-15+dy*3),color,3)
        else:
            s.d.rounded_rectangle((x-13,y-26,x+13,y-4),4,outline=color,width=2)
            for offset in (-4,4):
                s.d.line((x+offset,y-25,x+offset,y-5),color,1)
                s.d.line((x-12,y-15+offset,x+12,y-15+offset),color,1)
        s.text(x,y+17,label,19,color,bold=True)
    color=s.ok if status in ('已入镜','区域已保存') else s.ink
    if w>h:
        x=(w+h)//2
        s.icon('lens',42,x,142)
        s.text(x,188,status,20,color,limit=w-h-12,bold=True)
        s.text(x,221,'取景预览',16,s.muted)
    else:
        s.text(w//2,w+29,'取景预览   ·   '+status,19,color,bold=True)
    return s.im


class Viewfinder:
    """Write only into the display buffer. Never draw on the recorder's frame."""
    def __init__(self, image, w, h, night):
        import cv2
        self.cv = cv2
        self.image, self.w, self.h, self.night = image, w, h, night
        self.side = min(w, h)
        self.status = None
        self.canvas = image.from_bytes(w,h,image.Format.FMT_RGB888,bytes(w*h*3))
        self.pixels = image.image2cv(self.canvas, False, False)
        self.view = self.pixels[:self.side,:self.side]

    def draw(self, frame, box, status, grid, editing=False):
        cv = self.cv
        side = self.side
        if self.status != (status,grid,editing):
            import numpy as np
            base = finder_base(self.w,self.h,status,grid,self.night,editing)
            if self.w > self.h:
                self.pixels[:,side:] = np.asarray(base.crop((side,0,self.w,self.h)))
            else:
                self.pixels[side:,:] = np.asarray(base.crop((0,side,self.w,self.h)))
            self.status = (status,grid,editing)
        src = self.image.image2cv(frame, False, False)
        dst = self.view
        cv.resize(src,(side,side),dst=dst,interpolation=cv.INTER_NEAREST)
        x,y,r,b = roi_pixels(box,side)
        if self.night:
            cv.convertScaleAbs(dst,dst=dst,alpha=.42)
        for part in (dst[:y],dst[b+1:],dst[y:b+1,:x],dst[y:b+1,r+1:]):
            if part.size:
                cv.convertScaleAbs(part,dst=part,alpha=.52)
        if grid:
            for n in (side//3,side*2//3):
                for line in (dst[n:n+1],dst[:,n:n+1]):
                    cv.convertScaleAbs(line,dst=line,alpha=.55,beta=112)
            c=side//2
            cv.line(dst,(c-9,c),(c+9,c),(255,218,153),2)
            cv.line(dst,(c,c-9),(c,c+9),(255,218,153),2)
        if editing or (x,y,r,b) != (0,0,side-1,side-1):
            cv.rectangle(dst,(x,y),(r,b),(147,235,206),2)
        if editing:
            for point in handles((x,y,r,b)):
                cv.circle(dst,point,10,(29,48,76),-1)
                cv.circle(dst,point,8,(147,235,206),-1)
        return self.canvas


def finder(w,h,jpeg,box,status,grid,night=False,editing=False):
    import io
    side=min(w,h)
    out=finder_base(w,h,status,grid,night,editing).copy()
    if jpeg is None:
        return out
    with Image.open(io.BytesIO(jpeg)) as src:
        if src.size!=(640,640):raise ValueError('Unexpected camera size')
        out.paste(src.resize((side,side),Image.Resampling.BILINEAR),(0,0))
    d=ImageDraw.Draw(out,'RGBA')
    if night:
        d.rectangle((0,0,side-1,side-1), fill=(0,0,0,148))
    if grid:
        for n in (side//3,side*2//3):
            d.line((0,n,side-1,n),fill=(255,255,255,145))
            d.line((n,0,n,side-1),fill=(255,255,255,145))
        c=side//2
        d.line((c-10,c,c+10,c),fill=GOLD,width=2)
        d.line((c,c-10,c,c+10),fill=GOLD,width=2)
    x,y,r,b=roi_pixels(box,side)
    for rect in [(0,0,side-1,y-1),(0,b+1,side-1,side-1),(0,y,x-1,b),(r+1,y,side-1,b)]:
        if rect[0]<=rect[2] and rect[1]<=rect[3]:d.rectangle(rect,fill=(0,12,25,115))
    if editing or (x,y,r,b)!=(0,0,side-1,side-1):
        d.rectangle((x,y,r,b),outline=MINT,width=3)
    if editing:
        for a,z in handles((x,y,r,b)):
            d.ellipse((a-10,z-10,a+10,z+10),fill=MINT,outline='#1d304c',width=2)
    return out

