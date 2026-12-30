"""PC discovery preferences for an already paired camera."""
import ipaddress
import json
import os
import shutil

from .ai.settings import atomic_write
from .device import DeviceError


def lan_address(value):
    if not isinstance(value, str):
        raise ValueError('请输入相机的局域网 IPv4 地址。')
    if value == '':
        return ''
    try:
        address = ipaddress.IPv4Address(value.strip())
        if any(address in ipaddress.IPv4Network(net)
               for net in ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12')):
            return str(address)
    except ValueError:
        pass
    raise ValueError('请填写相机的局域网 IPv4 地址，不要带端口或网址。')


def _optional_address(cfg, key):
    value = cfg.get(key)
    if value is None:
        return ''
    if not isinstance(value, str):
        raise ValueError(key)
    return lan_address(value.strip())


class ConnectionPreferences:
    def __init__(self, demo):
        self.demo = demo
        self._example = {}

    def _read(self):
        if self.demo:
            return self._example.copy()
        from pineacam_app.monitor import board_link
        try:
            data = json.loads(board_link.config_path().read_text(encoding='utf-8-sig'))
            if not isinstance(data, dict):
                raise ValueError()
            # Reject malformed values instead of letting discovery silently
            # fall back to an unpinned address. Legacy omitted/blank values
            # still mean automatic discovery; unrelated keys remain intact.
            _optional_address(data, 'ip')
            _optional_address(data, 'identity')
            name = data.get('mdns_name')
            if name is not None and not isinstance(name, str):
                raise ValueError('mdns_name')
            return data
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            raise DeviceError('config', '无法读取 camera.json，请检查本机配置文件。原文件已保留。', 409) from None

    def status(self):
        warning = ''
        try:
            cfg = self._read()
        except DeviceError as exc:
            cfg, warning = {}, exc.message
        ip = _optional_address(cfg, 'ip')
        managed = not self.demo and bool(os.getenv('BABYMIND_CAM_IP','').strip())
        configured = (self.demo or managed or ip or _optional_address(cfg, 'identity') or (cfg.get('mdns_name') or '').strip()
                      or os.getenv('BABYMIND_CAM_IDENTITY') or os.getenv('BABYMIND_CAM_MDNS'))
        return dict(ip=ip, first=not configured, qr='qr_credential' in cfg,
                    override=managed,
                    mdns=bool((cfg.get('mdns_name') or '').strip() or not self.demo and os.getenv('BABYMIND_CAM_MDNS')),
                    ssh=self.demo or bool(shutil.which('ssh')), warning=warning)

    def save(self, ip, expected, *, verified_host=None, credential=None, admin=False):
        ip = lan_address(ip)
        cfg = self._read()
        if not self.demo and os.getenv('BABYMIND_CAM_IP','').strip():
            raise DeviceError('config', '地址由环境变量 BABYMIND_CAM_IP 管理。', 409)
        if not isinstance(expected, str) or _optional_address(cfg, 'ip') != expected:
            raise DeviceError('stale', '相机地址已变化，请刷新后重试。', 409)
        if ip:
            cfg['ip'] = ip
        else:
            cfg.pop('ip', None)
        if admin:
            cfg.pop('qr_credential',None)
        if credential:
            cfg['qr_credential']=credential
            cfg['identity']=ip
            cfg.pop('mdns_name',None)
        if verified_host and not _optional_address(cfg, 'identity') and not (os.getenv('BABYMIND_CAM_IDENTITY') or '').strip():
            cfg['identity'] = lan_address(verified_host)
        if self.demo:
            self._example = cfg
            return
        from pineacam_app.monitor import board_link
        try:
            atomic_write(board_link.config_path(), json.dumps(cfg,ensure_ascii=False,indent=2).encode())
        except OSError:
            raise DeviceError('config', '无法保存相机地址，请检查本机配置目录权限。', 503) from None
