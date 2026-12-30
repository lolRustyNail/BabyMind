"""Build the Maix desktop entry, without camera credentials or household data."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from main import mark,render
from appearance import wordmark, RockingBear, POSES
from PIL import Image
import io

here=Path(__file__).resolve().parent
out=here.parents[1]/'outputs'/'camera'
out.mkdir(parents=True,exist_ok=True)
wordmark(1024).save(out/'BabyMind.png')
with ZipFile(out/'babymind.zip','w',ZIP_DEFLATED) as z:
    files = [(here/n,n) for n in ('appearance.py','main.py','app.yaml')]
    files.append((here.parent/'monitor/monitor.py','service.py'))
    files.extend((here.parent/'monitor'/n,n) for n in (
        'motion.py','observations.py','tracking.py','watch.py','clips.py',
        'questions.py','daily.py','sound.py','cry.py','cry_weights.py','pairing.py','qrcodegen.py','carelog.py','feed.py','speaker.py','index.html'))
    for src,name in files:
        raw=src.read_text(encoding='utf-8-sig').replace('\r\n','\n')
        if name.endswith('.py'):compile(raw,name,'exec')
        z.writestr(name,raw)
    icon=io.BytesIO()
    mark(128).save(icon,format='PNG')
    z.writestr('icon.png',icon.getvalue())
    z.write(here/'panel.png','panel.png')
    z.write(here/'rocking.png','rocking.png')
    manifest={row[4:] for row in (here/'app.yaml').read_text(encoding='utf8').splitlines() if row.startswith('  - ')}
    if set(z.namelist())!=manifest:raise ValueError('Manifest mismatch')
# Synthetic examples rendered by the same functions as the touchscreen.
for w, h in [(640, 480), (480, 640)]:
    for night in (False, True):
        opts = dict(clock='09:41', network='局域网可用', night=night,
                    metrics=('01:28', '51.3 °C', '38.6 FPS'))
        suffix = '-night' if night else ''
        scene = RockingBear(render(w, h, 'live', '轻微活动 · 本机分析', animate=True, **opts), night)
        live = scene.draw(0)
        live.save(out/f'preview-{w}{suffix}.png')
        if w == 640 and not night:
            # Stable palette across the loop, just as on the device.
            palette = live.quantize(colors=256)
            loop = [scene.draw(i).quantize(palette=palette, dither=Image.Dither.NONE)
                    for i in range(POSES)]
            loop[0].save(out/'watch.gif', save_all=True, append_images=loop[1:],
                         duration=[120,130]*(POSES//2), loop=0)
            del loop
        suffix = ('-480' if w == 480 else '')+suffix
        render(w, h, 'settings', options=dict(light=15 if night else 60, delay=30,
               auto='已开启', ip='192.0.2.12'), **opts).save(out/f'settings{suffix}.png')
        render(w, h, 'activity', today=('52','12','28','18'), recent=(
            ('12-25 09:41:05', '挥手', False), ('12-25 09:38:12', '踢腿', False),
            ('12-25 09:25:50', '靠近区域边缘', True), ('12-25 09:21:48', '扭头', False)),
            **opts).save(out/f'activity{suffix}.png')
        render(w, h, 'check', '鼻眼点位不清', **opts).save(out/f'alert{suffix}.png')
        render(w, h, 'live', '安静 · 本机分析', pending=('record', False),
               **opts).save(out/f'confirm{suffix}.png')
frames=[render(640,480,'boot',phase=i/23) for i in range(24)]
frames.append(render(640,480,'loading'))
frames.append(render(640,480,'camera'))
frames.append(render(640,480,'live','轻微活动 · 本机分析','局域网可用',clock='09:41'))
frames[0].save(out/'startup.gif',save_all=True,append_images=frames[1:],duration=[55]*24+[500,400,2300],loop=0)
print(out)
