"""Versioned in-place upgrade of an already paired Pinea CAM. No reboot."""
import argparse
import base64
from hashlib import sha256
import io
import re
from pathlib import Path
import subprocess
import time
import zipfile

from pineacam_app.monitor import board_link

ROOT=Path(__file__).resolve().parents[2]
PACKAGE=ROOT/'outputs/camera/babymind.zip'
FILES=('app.yaml','icon.png','panel.png','rocking.png','main.py','appearance.py','service.py','watch.py','motion.py',
       'observations.py','tracking.py','feed.py','sound.py','cry.py','cry_weights.py','pairing.py','qrcodegen.py','questions.py','clips.py','daily.py','carelog.py','speaker.py','index.html')


def package():
    raw=PACKAGE.read_bytes()
    app=Path(__file__).resolve().parent
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sorted(z.namelist())!=sorted(FILES):raise ValueError('Unexpected archive')
        for name in FILES:
            if name=='icon.png':continue
            if name in ('panel.png','rocking.png'):
                if (app/name).read_bytes()!=z.read(name):
                    raise ValueError('Rebuild package first: '+name)
                continue
            path=app/name if name in ('app.yaml','main.py','appearance.py') else app.parent/'monitor'/('monitor.py' if name=='service.py' else name)
            if path.read_text(encoding='utf-8-sig').encode()!=z.read(name):
                raise ValueError('Rebuild package first: '+name)
    return raw


REMOTE=r"""
from pathlib import Path
import base64,hashlib,io,os,re,shutil,subprocess,sys,tempfile,time,zipfile
apps=Path('/maixapp/apps')
dest=apps/'babymind'
registry=apps/'app.info'
data=Path('/root/babymind-b-1218/monitor')
auto=apps.parent/'auto_start.txt'
def check(ok,msg):
    if not ok:raise RuntimeError(msg)
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def atomic(path,raw):
    tmp=path.with_name('.restore-'+path.name)
    tmp.write_bytes(raw)
    shutil.copymode(path,tmp)
    tmp.replace(path)
def verify(path):
    for name in ('main.py','app.yaml','service.py','appearance.py','icon.png'):
        check((path/name).is_file(), 'missing application file')
before=registry.read_bytes()
check(before.count(b'[babymind]')==1,'Expected paired BabyMind')
entry=before.split(b'[babymind]',1)[-1].split(b'\n[',1)[0]
auto_before=auto.read_bytes() if auto.exists() else b''
check(auto_before.strip()==b'babymind','Check autostart first')
verify(dest)
models=('/root/models/yolo11n_pose.mud',) if (data/'use-stock').is_file() else ('../640/b.mud','../640/b.axmodel')
for name in ('token','cert.pem','key.pem')+models:
    check((data/name).is_file(),'Missing camera setup')
check(shutil.disk_usage(data).free>150*1024**2,'Low storage')
check(not dest.is_symlink() and not registry.is_symlink(),'Unexpected app link')
pid=(data/'pid').read_text().strip()
version=re.search(rb'(?m)^version=([0-9.]+)',entry).group(1).decode()
print('installed',version,'autostart OK','runtime active',Path('/proc',pid).is_dir(),flush=True)
if mode=='check':
    sys.exit(0)
if mode=='rollback':
    check(re.fullmatch('before-bm03(?:[1-9][0-9]{0,3})?-[0-9]+',label),'Invalid backup name')
    backup=data.parent/label
    verify(backup/'babymind')
    check((backup/'installed.sha256').read_text()==digest(registry),'Registry changed')
    releases={'bm03':'0.3.0','bm031':'0.3.1','bm032':'0.3.2','bm033':'0.3.3','bm034':'0.3.4','bm035':'0.3.5','bm036':'0.3.6','bm037':'0.3.7','bm038':'0.3.8','bm039':'0.3.9','bm0310':'0.3.10','bm0311':'0.3.11','bm0312':'0.3.12'}
    check(version==releases.get(label.split('-')[1],'0.3.'+label.split('-')[1][4:]),'Wrong current version')
    restore=(backup/'app.info').read_bytes()
    check(b'[babymind]' in restore,'Invalid registry backup')
    with tempfile.TemporaryDirectory(dir=apps.parent) as work:
        stage=Path(work)/'babymind'
        shutil.copytree(backup/'babymind',stage)
        verify(stage)
        old=Path(work)/'previous'
        dest.rename(old)
        try:
            stage.rename(dest)
            atomic(registry,restore)
        except BaseException:
            if dest.exists():dest.rename(stage)
            old.rename(dest)
            raise
    os.sync()
    print('Rollback staged. Restart separately.')
    sys.exit(0)
target=globals().get('target_version','0.3.12')
allowed=(source_version,) if 'source_version' in globals() else ('0.2.0','0.3.0','0.3.1','0.3.2','0.3.3','0.3.4','0.3.5','0.3.6','0.3.7','0.3.8','0.3.9','0.3.10','0.3.11')
check(mode=='install' and version in allowed,'Unrecognised or current release, refusing overwrite')
check(hashlib.sha256(raw).hexdigest()==expected,'Transfer failed')
check(Path('/proc',pid).is_dir(),'Camera worker not running')
with tempfile.TemporaryDirectory(dir=apps.parent) as work:
    stage=Path(work)/'babymind'
    stage.mkdir()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        check(sorted(z.namelist())==sorted(files),'Wrong release contents')
        for n in files:
            body=z.read(n)
            if n.endswith('.py'):compile(body,n,'exec')
            (stage/n).write_bytes(body)
    for font in dest.glob('ResourceHanRoundedCN-*.ttf'):
        shutil.copy2(font,stage/font.name)
    check(len(list(stage.glob('ResourceHanRoundedCN-*.ttf')))>=2 or Path('/maixapp/share/font/SourceHanSansCN-Regular.otf').is_file(),'Missing installed fonts')
    probe='''
from PIL import Image
import main,watch,feed,clips,questions,daily,sound,ssl,carelog,speaker
from unittest.mock import Mock
from pathlib import Path
Image.open('icon.png').verify()
Image.open('panel.png').verify()
Image.open('rocking.png').verify()
d=Mock()
d.width.return_value=640
d.height.return_value=480
p=main.Panel(d,Mock(),Mock(),Mock())
p.show('check','请检查镜头和光线')
p.light=15
p.night=True
p.show('settings',options=p.options(0),metrics=('01:28','51.3 °C','38.6 FPS'))
p.show('activity',today=('0',)*4)
assert d.show.call_count==3
from maix import image
from time import monotonic
frame=image.from_bytes(640,640,image.Format.FMT_RGB888,bytes([110])*640*640*3)
for night in (False,True):
    viewer=main.Viewfinder(image,640,480,night)
    def draw():
        return viewer.draw(frame,[40,40,600,600],'已入镜',True)
    draw()
    begin=monotonic()
    for _ in range(16):draw()
    print('preview ms',night,round((monotonic()-begin)*1000/16,2))
    assert draw().to_bytes()[3*(100*640+100)]==(46 if night else 110)
    edit=main.RegionEdit([0,0,640,640],480)
    edit.begin(10,10)
    edit.move(70,70)
    assert edit.box==(80,80,640,640)
    edited=viewer.draw(frame,edit.box,'',True,editing=True).to_bytes()
    assert edited[3*(70*640+70):3*(70*640+70)+3]==bytes((147,235,206))
    assert frame.to_bytes()[0]==110
w=watch.Watch()
body=[320,115,345,100,295,100,360,120,280,120,400,190,240,190,425,250,215,250,450,300,190,300,380,400,260,400,380,490,260,490,380,580,260,580]
for i in range(48):
    state,events=w.update(i/12,[body] if i<20 else [[],body])
    assert state['inside']
assert state['obs']['track']=='retained'
assert not sound.Audio().thread
import pairing,cry
p.pairing=pairing.Pairing()
p.ip=main.connected()
p.network=True
p.pairing.start=lambda ip:'BM1|'+ip+'|'+ip+'|'+'a'*64+'|'+'b'*32
p.change('pair',monotonic())
assert p.pair_pic is not None, p.message
p.show('pairing',options=(p.pair_pic,60,False,0))
model=cry.Cry()
begin=monotonic()
for _ in range(50):assert model.feed(bytes(1280))==0
print('cry ms/40ms',round((monotonic()-begin)*20,2))
carelog.init('care.db')
assert carelog.profiles('care.db')['items'][0]['name']=='宝宝'
print('Synthetic runtime checks passed')
'''
    subprocess.run([sys.executable,'-B','-c',probe],cwd=stage,check=True,timeout=35)
    check(registry.read_bytes()==before and auto.read_bytes()==auto_before,'Configuration changed')
    check((data/'pid').read_text().strip()==pid,'Worker changed')
    check('version: '+target in (stage/'app.yaml').read_text().splitlines(),'Unexpected manifest')
    backup=data.parent/('before-bm03'+target[4:]+'-'+str(time.time_ns()))
    backup.mkdir(mode=0o700)
    shutil.copytree(dest,backup/'babymind')
    verify(backup/'babymind')
    shutil.copy2(registry,backup/'app.info')
    shutil.copy2(auto,backup/'auto_start.txt')
    prefix,rest=before.split(b'[babymind]',1)
    revised=prefix+b'[babymind]'+rest.replace(b'version='+version.encode(),b'version='+target.encode(),1)
    check(revised!=before,'No version marker')
    (backup/'installed.sha256').write_text(hashlib.sha256(revised).hexdigest())
    print('backup',backup.name,flush=True)
    os.sync()
    # Never rename or replace the runtime/data folder or its recording directory.
    # Keep an on-device rollback copy even if the SSH connection is lost.
    previous=Path(work)/'previous'
    dest.rename(previous)
    try:
        stage.rename(dest)
        atomic(registry,revised)
        check(verify(dest) is None and registry.read_bytes()==revised,'Postflight failed')
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for n in files:check((dest/n).read_bytes()==z.read(n),'File verification failed')
        check(auto.read_bytes()==auto_before,'Boot policy changed')
        os.sync()
    except BaseException:
        if dest.exists():dest.rename(stage)
        previous.rename(dest)
        atomic(registry,before)
        os.sync()
        raise
    print(target,'installed. Worker unchanged:',(data/'pid').read_text().strip()==pid,flush=True)
"""


def install_verified(device,raw,current,target):
    """Install a previously signature-checked compatible app on the paired admin host."""
    if (not re.fullmatch(r'0\.3\.[1-9][0-9]{0,3}',current)
            or not re.fullmatch(r'0\.3\.[1-9][0-9]{1,3}',target)
            or int(target[4:])<=int(current[4:]) or int(current[4:])<9):
        raise ValueError('此版本需要使用配套的新版电脑端或手动升级。')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if sorted(z.namelist())!=sorted(FILES) or sum(i.file_size for i in z.infolist())>24*1024**2:
            raise ValueError('相机包结构已变化，请先升级电脑端。')
        if ('version: '+target) not in z.read('app.yaml').decode().splitlines():
            raise ValueError('相机包版本不一致。')
    def idle():
        audio=device.audio_status()
        clips=device.clips()
        if (device.health().get('version')!=current or device.state().get('obs',{}).get('audio')!='off'
                or clips.get('enabled') is not False or clips.get('pending')!=0
                or audio.get('listen',{}).get('allowed') is not False
                or audio.get('state') in ('playing','talking')):
            raise ValueError('请确认相机版本，关闭哭声、听音和录像，等待对讲、播音和录像保存完成。')
    host=device.host
    idle()
    script=(f"source_version={current!r}\ntarget_version={target!r}\nmode='install'\nfiles={FILES!r}\nlabel=None\nexpected={sha256(raw).hexdigest()!r}\n"
            f"import base64\nraw=base64.b64decode({base64.b64encode(raw)!r})\n"+REMOTE)
    # Keep the remote installer local and fixed. Accept only this connection's
    # installed version and a signed target with the same app layout.
    compile(script,'remote','exec')
    subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                    '-o','HostKeyAlias='+board_link.identity(host,strict=True),'-o','ConnectTimeout=5',
                    'root@'+host,'python3 -B -'],input=script.encode(),check=True,timeout=110,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    idle()
    board_link.remote(host,"grep -qx 'version: "+target.replace('.','[.]')+
                      "' /maixapp/apps/babymind/app.yaml && grep -qx babymind /maixapp/auto_start.txt && sync && reboot")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--install',action='store_true')
    group.add_argument('--rollback',metavar='BACKUP')
    args=parser.parse_args()
    mode='install' if args.install else 'rollback' if args.rollback else 'check'
    raw=package() if args.install else b''
    script=(f"mode={mode!r}\nfiles={FILES!r}\nlabel={args.rollback!r}\n"
            f"expected={sha256(raw).hexdigest()!r}\n"
            f"import base64\nraw=base64.b64decode({base64.b64encode(raw)!r})\n"+REMOTE)
    compile(script,'remote','exec')
    host=board_link.discover()
    subprocess.run(['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes',
                    '-o','HostKeyAlias='+board_link.identity(host),'-o','ConnectTimeout=5','root@'+host,
                    'python3 -B -'],input=script.encode(),check=True,timeout=110)


if __name__=='__main__':main()
