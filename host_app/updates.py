"""Manually requested, signed PC and camera updates. No ambient credentials."""
import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import urlsplit,urljoin

from . import __version__
from .ai.settings import atomic_write
from .device import DeviceError,version_tuple
from .update_key import PUBLIC_KEY
from pineacam_app.monitor import board_link

LIMITS={'pc':128*1024**2,'cam':16*1024**2}
VERIFY=r"""
$ErrorActionPreference='Stop'
$key=[Security.Cryptography.RSACryptoServiceProvider]::new()
$key.PersistKeyInCsp=$false
$key.FromXmlString([Console]::ReadLine())
$msg=[Convert]::FromBase64String([Console]::ReadLine())
$sig=[Convert]::FromBase64String([Console]::ReadLine())
if (!$key.VerifyData($msg,'SHA256',$sig)) {exit 1}
"""


def verify(raw):
    try:
        envelope=json.loads(raw)
        data,sig=envelope['data'],envelope['signature']
        payload=base64.b64decode(data,validate=True)
        if len(base64.b64decode(sig,validate=True))!=384:raise ValueError()
        shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        subprocess.run([str(shell),'-NonInteractive','-NoProfile','-Command',VERIFY],
                       input=(PUBLIC_KEY+'\n'+data+'\n'+sig+'\n').encode('ascii'),check=True,
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                       timeout=15,creationflags=subprocess.CREATE_NO_WINDOW)
        catalog=json.loads(payload)
        if not isinstance(catalog,dict) or not catalog or not set(catalog)<=LIMITS.keys():raise ValueError()
        for kind,meta in catalog.items():
            ver=meta['version']
            if not re.fullmatch(r'(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})\.(0|[1-9]\d{0,5})',ver):raise ValueError()
            name=f'BabyMind-Setup-{ver}.exe' if kind=='pc' else f'BabyMind-CAM-{ver}.zip'
            if (meta['file']!=name or type(meta['size'])!=int or not 0<meta['size']<=LIMITS[kind]
                    or not re.fullmatch('[0-9a-f]{64}',meta['sha256'])):raise ValueError()
        return catalog
    except Exception:
        raise ValueError('更新清单签名无效或格式不兼容，已停止更新。') from None


def validate(url):
    if (not isinstance(url,str) or len(url)>512 or not re.fullmatch(
            r'https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/[a-zA-Z0-9._/-]+\.json',url)
            or '..' in url):
        raise ValueError('请输入不含账号、参数或片段的 HTTPS 清单地址，文件名以 .json 结尾。')
    parsed=urlsplit(url)
    if not parsed.hostname or parsed.port==0:raise ValueError('更新地址无效。')
    return url


def fetch(url,limit):
    p=urlsplit(url)
    conn=http.client.HTTPSConnection(p.hostname,p.port,timeout=12)
    try:
        conn.request('GET',p.path,headers={'Accept-Encoding':'identity'})
        res=conn.getresponse()
        if res.status!=200 or (res.length or 0)>limit:raise ValueError()
        start=time.monotonic()
        buf=bytearray()
        while len(buf)<=limit:
            if time.monotonic()-start>110:raise TimeoutError()
            chunk=res.read1(min(65536,limit+1-len(buf)))
            if not chunk:return bytes(buf)
            buf.extend(chunk)
        raise ValueError()
    except (OSError,ValueError,http.client.HTTPException):
        raise ValueError('无法下载更新，请检查 HTTPS 地址和网络。更新源不支持重定向。') from None
    finally:
        conn.close()


def artifact(url,kind,meta):
    raw=fetch(urljoin(url,meta['file']),meta['size'])
    if len(raw)!=meta['size'] or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(),meta['sha256']):
        raise ValueError('升级包内容与签名清单不符，已丢弃。')
    return raw


class Updates:
    def __init__(self,service):
        self.service=service
        self.path=board_link.config_path().with_name('update-source.txt')
        self.lock=threading.Lock()
        self.catalog={}
        self.url=''

    def status(self):
        if self.service.demo:return dict(url='',demo=True)
        try:return dict(url=validate(self.path.read_text(encoding='ascii')))
        except (OSError,ValueError):return dict(url='')

    def action(self,body):
        if self.service.demo or not isinstance(body,dict):
            raise ValueError('演示模式不联网更新。')
        if not self.lock.acquire(blocking=False):
            raise DeviceError('busy','已有更新任务正在进行。',409)
        try:
            op=body.get('op')
            if op=='clear':
                self.catalog={}
                self.url=''
                atomic_write(self.path,b'')
                return dict(url='')
            url=validate(body.get('url'))
            if op=='check':
                self.catalog={}
                catalog=verify(fetch(url,32768))
                atomic_write(self.path,url.encode('ascii'))
                self.url,self.catalog=url,catalog
                status=self.service.system_status()
                items={}
                for kind,meta in catalog.items():
                    current=__version__ if kind=='pc' else status.get('camera')
                    items[kind]=dict(sha256=meta['sha256'],version=meta['version'],size=meta['size'],current=current,
                        newer=bool(current and version_tuple(meta['version'])>version_tuple(current)))
                return dict(items=items,epoch=status['epoch'])
            kind=body.get('kind')
            if op!='install' or body.get('confirm') is not True or kind not in self.catalog or url!=self.url:
                raise ValueError('请先重新检查更新。')
            meta=self.catalog[kind]
            if meta['version']!=body.get('version') or meta['sha256']!=body.get('sha256'):
                raise ValueError('清单已变化，请重新检查更新。')
            if kind=='cam':
                return self.camera(meta,body.get('epoch'))
            if version_tuple(meta['version'])<=version_tuple(__version__):
                raise ValueError('当前版本无需升级。')
            raw=artifact(url,kind,meta)
            dest=self.path.parent/'updates'/meta['file']
            atomic_write(dest,raw)
            if hashlib.sha256(dest.read_bytes()).hexdigest()!=meta['sha256']:
                raise ValueError('安装文件校验失败。')
            subprocess.Popen([str(dest)],cwd=dest.parent)
            return dict(message='已验证并启动安装向导，请在向导中确认安装。')
        except OSError:
            raise ValueError('无法保存或启动更新，请检查权限及磁盘空间。') from None
        finally:
            self.lock.release()

    def camera(self,meta,epoch):
        from pineacam_app.babymind.deploy import install_verified
        if type(epoch) is not int:raise ValueError('请重新检查相机连接。')
        svc=self.service
        with svc._setup_lock, svc._device_write_lock, svc._care_write_lock:
            device,_=svc._online()
            with svc._lock:svc._check_device_locked(device,epoch)
            if svc.connection.status()['qr']:
                raise ValueError('相机升级需要管理电脑上的 SSH 配对。扫码连接只授予看护权限。')
            current=device.health().get('version','')
            if not current or version_tuple(meta['version'])<=version_tuple(current):
                raise ValueError('相机无需升级。')
            raw=artifact(self.url,'cam',meta)
            with svc._lock:svc._check_device_locked(device,epoch)
            try:
                install_verified(device,raw,current,meta['version'])
            except (OSError,subprocess.SubprocessError,SystemExit):
                raise ValueError('无法确认相机升级结果，请检查管理电脑的 SSH 配对和相机版本。') from None
            return dict(message='安装已校验，相机正在重启。重新上线后请核对版本。')
