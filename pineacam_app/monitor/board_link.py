"""Discover and pair with the BabyMind camera over the local network.

Device-specific values (camera IP, mDNS name and paired identity) are read
from a local runtime configuration file or environment variables; they are
never hard-coded in the source or shipped in the release package.
"""
import ipaddress
import http.client
import json
import os
import socket
import ssl
import subprocess
import sys
import time
import threading
from pathlib import Path
from urllib.error import HTTPError

ENV_IP = 'BABYMIND_CAM_IP'
ENV_IDENTITY = 'BABYMIND_CAM_IDENTITY'
ENV_MDNS = 'BABYMIND_CAM_MDNS'
ENV_CONFIG_DIR = 'BABYMIND_CONFIG_DIR'
LAN_NETS = ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12')


def _lan(raw):
    """Return normalized LAN IPv4 text, or '' when the value is not a LAN address."""
    try:
        ip = ipaddress.IPv4Address(str(raw).strip())
    except ValueError:
        return ''
    return str(ip) if any(ip in ipaddress.IPv4Network(net) for net in LAN_NETS) else ''


def config_path(env=None):
    env = os.environ if env is None else env
    base = (env.get(ENV_CONFIG_DIR) or '').strip()
    if not base:
        home = env.get('HOME') or str(Path.home())
        if sys.platform == 'win32':
            base = env.get('LOCALAPPDATA') or env.get('APPDATA') or os.path.join(home, 'AppData', 'Local')
        elif sys.platform == 'darwin':
            base = os.path.join(home, 'Library', 'Application Support')
        else:
            base = env.get('XDG_CONFIG_HOME') or os.path.join(home, '.config')
        base = os.path.join(base, 'BabyMind')
    return Path(base) / 'camera.json'


def load_config(env=None, *, strict=False):
    """Read local camera identity settings (never packaged with the app)."""
    try:
        data = json.loads(config_path(env).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if strict:
            raise ValueError('invalid camera configuration') from None
        return {}
    if not isinstance(data, dict):
        if strict:
            raise ValueError('invalid camera configuration')
        return {}
    return data


def identity(host='', *, strict=False):
    """SSH known_hosts alias / TLS name; never weaken an invalid pin during actual pairing."""
    override = os.getenv(ENV_IDENTITY, '')
    configured = _lan(override)
    if configured:
        return configured
    saved = load_config(strict=strict).get('identity')
    # A valid existing pin remains authoritative even if an invalid override
    # was supplied. Missing/blank legacy fields preserve first-pairing behavior.
    configured = _lan(saved) if isinstance(saved, str) else ''
    if configured:
        return configured
    if strict and ((isinstance(override, str) and override.strip()) or
                   (saved is not None and (not isinstance(saved, str) or saved.strip()))):
        raise ValueError('invalid paired camera identity')
    return _lan(host)


def mdns_name():
    raw = (os.getenv(ENV_MDNS) or '').strip()
    if not raw:
        raw = load_config().get('mdns_name') or ''
    return str(raw).strip().rstrip('.') if isinstance(raw, str) else ''


# Backwards-compatible module attributes for older provisioning scripts.
IDENTITY = identity()
NAME = mdns_name()


def _safe_hostname(name):
    labels = [part for part in str(name).rstrip('.').split('.') if part]
    if not labels or any(not part or len(part) > 63 for part in labels):
        return b''
    try:
        encoded = [part.encode('ascii') for part in labels]
    except UnicodeError:
        return b''
    return b''.join(bytes([len(part)]) + part for part in encoded) + b'\0'


def remote(host, command):
    return subprocess.check_output(
        ['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
         '-o', 'HostKeyAlias=' + identity(host, strict=True), '-o', 'ConnectTimeout=5', 'root@' + host,
         'cd /root/babymind-b-1218/monitor || exit 1; ' + command],
        stderr=subprocess.PIPE, timeout=10).decode().strip()


def paired(host, *, attempts=8):
    for attempt in range(1, attempts + 1):
        try:
            raw = remote(host, 'cat cert.pem token')
            cert, token = raw.rsplit('\n', 1)
            if len(token) < 32:
                raise ValueError()
            return ssl.create_default_context(cadata=cert + '\n'), token
        except subprocess.CalledProcessError as exc:
            msg = (exc.stderr or b'').lower()
            if b'host key' in msg or b'identification has changed' in msg:
                raise SystemExit('设备身份校验失败，请核对松果 CAM 的 SSH 主机密钥。')
            if b'permission denied' in msg or exc.returncode != 255:
                raise SystemExit('设备拒绝访问，请检查 SSH 密钥及板端 monitor 目录。')
        except subprocess.TimeoutExpired:
            pass
        except (ValueError, ssl.SSLError):
            raise SystemExit('板端证书或访问码无效。')
        except OSError:
            raise SystemExit('无法运行 SSH，请检查 Windows OpenSSH 客户端。')
        if attempt < attempts:
            print(f'等待松果 CAM 联网（{host}），第 {attempt}/{attempts} 次未连接，3 秒后重试…', flush=True)
            time.sleep(3)
    raise SystemExit(f'连接 {host} 超时。请检查设备供电、Wi-Fi 和路由器分配的地址，再运行 Monitor.cmd。')


def ready(get, run):
    started = False
    for attempt in range(30):
        try:
            get('state')
            return
        except HTTPError as exc:
            raise SystemExit(f'板端看板返回 HTTP {exc.code}，请核对访问配置。')
        except OSError as exc:
            err = getattr(exc, 'reason', exc)
            if isinstance(err, ssl.SSLError):
                raise SystemExit('看板证书校验失败，请核对设备地址。')
            if not started and (isinstance(err, ConnectionRefusedError) or getattr(err, 'errno', None) == 10061):
                print('松果 CAM 已连接，等待看护服务就绪…', flush=True)
                run('if ! grep -qx babymind /maixapp/auto_start.txt 2>/dev/null; then '
                    'umask 077; nohup python3 -u monitor.py </dev/null >>server.log 2>&1 & fi')
                started = True
            if attempt < 29:
                time.sleep(1)
    raise SystemExit('已连接设备，请确认相机桌面的宝宝看护应用正在运行。')


def discover(*, automatic=False):
    custom = (os.getenv(ENV_IP) or '').strip()
    if custom:
        if not _lan(custom):
            raise ValueError('BABYMIND_CAM_IP must be a LAN IPv4 address')
        return custom
    cfg_ip = _lan(load_config().get('ip', ''))
    if cfg_ip and not automatic:
        return cfg_ip
    name = mdns_name()
    if name:
        label = _safe_hostname(name)
        if label:
            # Some desktop proxy DNS implementations return a synthetic IP for .local.
            query = b'\x42\x4d\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00' + label + b'\x00\x01\x00\x01'
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
                    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton('0.0.0.0'))
                    sock.bind(('', 0))
                    sock.sendto(query, ('224.0.0.251', 5353))
                    end = time.monotonic() + 0.8
                    while time.monotonic() < end:
                        sock.settimeout(max(0.01, end - time.monotonic()))
                        raw, (ip, port) = sock.recvfrom(4096)
                        if port == 5353 and label.lower() in raw.lower() and socket.inet_aton(ip) in raw[12:]:
                            found = _lan(ip)
                            if found:
                                return found
            except OSError:
                pass
        try:
            ip = socket.gethostbyname(name)
            found = _lan(ip)
            if found:
                return found
        except OSError:
            pass
    fallback = identity()
    if fallback:
        return fallback
    raise SystemExit(
        '未找到松果 CAM：请将相机与电脑接入同一局域网，并设置环境变量 '
        'BABYMIND_CAM_IP（相机当前地址）；如曾配对过，可在 %s 中填写 '
        '"identity" 与 "mdns_name"。' % config_path())


# The paired camera always returns a Content-Length JSON response. Keep
# high-frequency reads bounded even if a peer is buggy or sends malformed HTTP.
_WATCH_LIMITS = {'pose': 64 * 1024, 'preview': 2 * 1024 * 1024}


class _WatchReader:
    """One serial, short-lived HTTPS connection per high-frequency read path."""
    def __init__(self, factory):
        self.factory = factory
        self.link = None
        self.used = 0
        self.lock = threading.Lock()

    def _drop(self):
        link, self.link = self.link, None
        if link is not None:
            link.close()

    def _read_body(self, response, limit):
        lengths = response.headers.get_all('Content-Length') or []
        if (len(lengths) != 1 or response.headers.get_all('Transfer-Encoding') is not None
                or not 0 < len(lengths[0]) <= len(str(limit))
                or not lengths[0].isascii() or not lengths[0].isdecimal()):
            raise OSError('invalid watch response framing')
        remaining = int(lengths[0])
        if not 0 < remaining <= limit:
            raise OSError('invalid watch response size')

        # Read at most Content-Length, with a body deadline rather than
        # permitting a slow series of chunks to reset the socket timeout.
        deadline = time.monotonic() + 2
        sock = self.link.sock
        original_timeout = sock.gettimeout() if sock is not None else None
        parts = []
        try:
            while remaining:
                budget = deadline - time.monotonic()
                if budget <= 0:
                    raise TimeoutError('watch response timed out')
                if sock is not None:
                    sock.settimeout(min(budget, original_timeout) if original_timeout is not None else budget)
                part = response.read1(min(remaining, 65536))
                if not part:
                    raise http.client.IncompleteRead(b'', remaining)
                parts.append(part)
                remaining -= len(part)
            if time.monotonic() >= deadline:
                raise TimeoutError('watch response timed out')
            return b''.join(parts)
        finally:
            # The next request on a reused connection gets its normal timeout.
            if sock is not None:
                try:
                    sock.settimeout(original_timeout)
                except OSError:
                    pass

    def close(self):
        with self.lock:
            self._drop()

    def read(self, address, path, token):
        if path not in _WATCH_LIMITS:
            raise ValueError('watch path')
        with self.lock:
            if self.link and (self.link.host != address or time.monotonic() - self.used > 2):
                self._drop()
            for attempt in range(2):
                reused = self.link is not None
                if not reused:
                    self.link = self.factory(address)
                try:
                    self.link.request('GET', '/' + path, headers={
                        'Connection': 'keep-alive', 'Authorization': 'Bearer ' + token})
                    response = self.link.getresponse()
                    try:
                        if response.status != 200:
                            raise HTTPError(path, response.status, 'watch', response.headers, None)
                        body = self._read_body(response, _WATCH_LIMITS[path])
                    finally:
                        response.close()
                    self.used = time.monotonic()
                    if response.will_close:
                        self._drop()
                    return body
                except (OSError, http.client.HTTPException) as exc:
                    self._drop()
                    # Retry only a closed reused socket, never a timeout, rejected token or write.
                    if isinstance(exc, HTTPError):
                        raise
                    if reused and not attempt and isinstance(exc, (ConnectionError, http.client.IncompleteRead)):
                        continue
                    raise OSError('watch connection interrupted') from None


def client(ctx, token, host, *, tls_name=None):
    import socket

    from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

    tls_name = tls_name or identity(host, strict=True) or host

    class PairedConnection(http.client.HTTPSConnection):
        def connect(self):
            plain = socket.create_connection((self.host, self.port), timeout=self.timeout)
            plain.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock = ctx.wrap_socket(plain, server_hostname=tls_name)

    class Handler(HTTPSHandler):
        def https_open(self, req):
            return self.do_open(PairedConnection, req)

    from urllib.request import HTTPRedirectHandler
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kw):
            return None

    opener = build_opener(ProxyHandler({}), Handler(), NoRedirect())
    address = host
    next_lookup = 0
    readers = {path:_WatchReader(lambda ip: PairedConnection(ip,8843,context=ctx,timeout=1.5))
               for path in ('pose','preview')}

    def get(path, data=None, timeout=None, *, headers=None, stream=False):
        nonlocal address, next_lookup
        if path in readers and data is None and not headers and not stream:
            return readers[path].read(address, path, token)
        req = Request('https://' + address + ':8843/' + path, data=data,
                      headers={**(headers or {}), 'Authorization': 'Bearer ' + token})
        try:
            if stream:
                return opener.open(req, timeout=timeout or 4)
            with opener.open(req, timeout=timeout or (20 if path.startswith('clip/') else 4)) as r:
                return r.read()
        except HTTPError:
            raise
        except OSError:
            if time.monotonic() >= next_lookup:
                next_lookup = time.monotonic() + 5
                try:
                    address = discover()
                except (SystemExit, ValueError):
                    pass
            raise

    def close_watch():
        for reader in readers.values():
            reader.close()
    get.close_watch = close_watch

    # Intercom writes are serialized separately, without automatic retries.
    link = None
    def talk(payload):
        nonlocal link
        if link is None:
            link = PairedConnection(address,8843,context=ctx,timeout=2)
        try:
            link.request('POST','/audio/intercom',json.dumps(payload).encode(),
                         {'Authorization':'Bearer '+token,'Content-Type':'application/json','Connection':'keep-alive'})
            res=link.getresponse()
            body=res.read()
            if res.status!=200:
                raise HTTPError('audio/intercom',res.status,'intercom',res.headers,None)
            return json.loads(body)
        except Exception:
            link.close()
            link=None
            raise
        finally:
            if link is not None and payload.get('op') in ('finish','cancel'):
                link.close()
                link=None
    get.talk=talk
    return get
