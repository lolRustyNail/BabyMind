"""Device client for the PC companion app.

Every read and write goes through the paired camera HTTPS API (port 8843).
The PC never stores business data; only the request callable and the last
health version needed for capability checks are held in memory.
"""
import json
import re
import ssl
from urllib.error import HTTPError

CARE_VERSION = (0, 3, 2)


class DeviceError(Exception):
    """A failure that maps directly onto a local API error response."""

    def __init__(self, code, message, status=502):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def version_tuple(text):
    parts = []
    for chunk in str(text or '').split('.'):
        digits = ''
        for ch in chunk:
            if not ch.isdigit():
                break
            digits += ch
        if not digits:
            break
        parts.append(int(digits))
        if len(parts) == 3:
            break
    return tuple(parts)


def supports_care(version):
    return version_tuple(version) >= CARE_VERSION


def care_upgrade_message(version):
    return (f"相机固件 {version or '未知版本'} 还不支持记录功能，"
            "升级到 0.3.2 后可在电脑端录入，记录会保存在相机端。")


class Device:
    """JSON wrapper over board_link.client()'s request(path, data, timeout) callable."""

    demo = False

    def __init__(self, request, host=''):
        self._request = request
        self.host = host
        self.version = None

    @staticmethod
    def _map_http(exc):
        if exc.code == 400:
            return DeviceError('invalid', '填写的内容不符合要求，请检查后再试。', 400)
        if exc.code == 404:
            return DeviceError('not_found', '记录或宝宝档案不存在，可能已被删除。', 404)
        if exc.code == 403:
            return DeviceError('forbidden', '相机拒绝了访问，请检查配对和访问码。', 403)
        return DeviceError('device', '相机返回了异常状态，请稍后再试。', 502)

    def _call(self, path, payload=None, timeout=None, no_content=False):
        data = None if payload is None else json.dumps(payload).encode('utf-8')
        try:
            raw = self._request(path, data, timeout=timeout)
        except HTTPError as exc:
            raise self._map_http(exc) from None
        except (OSError, TimeoutError):
            raise DeviceError('offline', '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。', 503) from None
        if no_content:
            if raw != b'':
                raise DeviceError('device', '相机未确认设置，请刷新状态。', 502)
            return
        try:
            body = json.loads(raw)
        except (TypeError, ValueError):
            raise DeviceError('device', '相机返回了无法识别的内容。', 502) from None
        if not isinstance(body, dict):
            raise DeviceError('device', '相机返回了无法识别的内容。', 502)
        return body

    def _bytes(self, path, timeout=None):
        try:
            raw = self._request(path, None, timeout=timeout)
        except HTTPError as exc:
            if exc.code == 404:
                raise DeviceError('not_found', '录像片段不存在或已从相机移除。', 404) from None
            raise self._map_http(exc) from None
        except (OSError, TimeoutError):
            raise DeviceError('offline', '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。', 503) from None
        if not isinstance(raw, (bytes, bytearray)):
            raise DeviceError('device', '相机返回了无法识别的内容。', 502)
        return bytes(raw)

    def health(self):
        body = self._call('health', timeout=3)
        if body.get('version'):
            self.version = str(body['version'])
        return body

    def state(self):
        return self._call('state')

    def pose_state(self):
        return self._call('pose') if version_tuple(self.version) >= (0, 3, 11) else self.state()

    def preview(self):
        return self._call('preview') if version_tuple(self.version) >= (0, 3, 11) else self.live()

    def video_frames(self):
        if version_tuple(self.version)<(0,3,12):
            raise DeviceError('upgrade','连续视频需要 CAM 0.3.12 或更新版本。',409)
        try:
            with self._request('stream',timeout=4,stream=True) as source:
                if source.headers.get_content_type()!='application/x-ndjson':
                    raise ValueError()
                while True:
                    line=source.readline(2*1024*1024)
                    if not line:return
                    if not line.endswith(b'\n'):raise ValueError()
                    frame=json.loads(line)
                    if not isinstance(frame,dict):raise ValueError()
                    yield frame
        except HTTPError as exc:
            raise self._map_http(exc) from None
        except (OSError,ValueError):
            raise DeviceError('stream','视频连接中断，请重新打开实景。',503) from None

    def close_watch(self):
        close = getattr(self._request, 'close_watch', None)
        if close:
            close()

    def live(self):
        return self._call('live')

    def reports(self):
        return self._call('reports')

    def clips(self):
        return self._call('clips')

    def save_region(self, box):
        self._call('roi', box, timeout=4, no_content=True)

    def record_control(self, op):
        if op not in ('on', 'off', 'mark'):
            raise ValueError('record')
        data = dict(op=op, consent=True) if op == 'on' else dict(op=op)
        self._call('record', data, timeout=4, no_content=True)

    def clip(self, clip_id):
        if not isinstance(clip_id, str) or not re.fullmatch(r'[0-9a-f]{16}', clip_id):
            raise DeviceError('invalid', '录像编号无效。', 400)
        return self._bytes('clip/' + clip_id, timeout=20)

    def ask(self, payload):
        """Ask the camera's read-only question rules about its event records."""
        if not isinstance(payload, dict):
            raise DeviceError('invalid', '问题内容不符合要求。', 400)
        return self._call('ask', payload, timeout=8)

    def ensure_care(self):
        if self.version is None:
            raise DeviceError('offline', '正在读取相机状态，请稍后再试。', 503)
        if not supports_care(self.version):
            raise DeviceError('upgrade', care_upgrade_message(self.version), 409)

    def care_profiles(self):
        self.ensure_care()
        return self._call('care/profiles')

    def care_records(self, start, end, baby=None):
        self.ensure_care()
        path = f'care/records?from={int(start)}&end={int(end)}'
        if baby is not None:
            path += f'&baby={int(baby)}'
        return self._call(path)

    def care_summary(self, end, days=1):
        self.ensure_care()
        return self._call(f'care/summary?end={int(end)}&days={int(days)}')

    def care_post(self, payload):
        self.ensure_care()
        return self._call('care', payload, timeout=6)

    def audio_status(self):
        try:
            return self._call('audio/status', timeout=6)
        except DeviceError as exc:
            if exc.code in ('forbidden', 'not_found'):
                raise DeviceError('upgrade','当前相机未提供播音接口，请升级看护应用。',409) from None
            raise

    def listen(self):
        try:
            return self._request('audio/listen', b'', timeout=4, stream=True)
        except HTTPError as exc:
            if exc.code == 409:
                raise DeviceError('consent','请先在相机的设备设置中允许电脑听音，等待麦克风就绪。',409) from None
            if exc.code == 423:
                raise DeviceError('busy','已有电脑正在听音。',409) from None
            raise DeviceError('upgrade','实时听音需要相机端 0.3.9 或更新版本。',409) from None
        except (OSError,SystemExit) as exc:
            raise _offline(exc) from None

    def talk(self, data):
        try:
            return self._request.talk(data)
        except HTTPError as exc:
            if exc.code in (403,404):
                raise DeviceError('upgrade','对讲需要相机端 0.3.9 或更新版本。',409) from None
            raise DeviceError('busy','扬声器正在使用或本次对讲已结束，请重试。',409) from None
        except (OSError,ValueError,SystemExit) as exc:
            raise _offline(exc) from None

    def audio_play(self, wav_bytes, volume=60):
        if not isinstance(wav_bytes, (bytes, bytearray)) or not wav_bytes:
            raise DeviceError('invalid', '音频内容为空。', 400)
        try:
            vol = max(0, min(100, int(volume)))
        except (TypeError, ValueError):
            vol = 60
        try:
            raw = self._request('audio/play', bytes(wav_bytes), timeout=20,
                                headers={'Content-Type': 'audio/wav', 'X-Volume': str(vol)})
            res = json.loads(raw)
        except HTTPError as exc:
            if exc.code in (403, 404):
                raise DeviceError('upgrade', '请升级松果 CAM 固件至支持睡前故事播音的版本。', 409) from None
            if exc.code == 400:
                raise DeviceError('invalid', '相机无法播放该音频格式或时长超出限制。', 400) from None
            raise DeviceError('device', '相机播音失败，请稍后重试。', 502) from None
        except DeviceError:
            raise
        except (TypeError,ValueError):
            raise DeviceError('device','相机返回的播放状态无效。',502) from None
        except (Exception,SystemExit) as exc:
            raise _offline(exc) from None
        if not isinstance(res, dict):
            raise DeviceError('device', '相机返回了无法识别的播音状态。', 502)
        return res

    def audio_stop(self):
        return self._call('audio/stop', {}, timeout=6)


def _offline(exc):
    if isinstance(exc, DeviceError):
        return exc
    if isinstance(exc, SystemExit):
        code = getattr(exc, 'code', None)
        message = code if isinstance(code, str) and code else '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。'
        return DeviceError('offline', message, 503)
    return DeviceError('offline', '连接松果 CAM 失败，请确认相机与电脑在同一局域网并已配对。', 503)


def verify_camera(ip, *, admin=False):
    """Check a proposed endpoint once, without changing saved discovery settings."""
    from pineacam_app.monitor import board_link
    try:
        host = ip or board_link.discover(automatic=True)
        from .pairing import saved_client
        request = (None if admin else saved_client(host)) or board_link.client(*board_link.paired(host, attempts=1), host)
        device = Device(request, host)
        if not device.health().get('version'):
            raise DeviceError('device', '未收到相机版本，请确认已打开宝宝看护。')
        device._call('state', timeout=5)
        return device
    except SystemExit as exc:
        if '未找到松果' in str(exc):
            raise DeviceError('offline', '自动查找未找到相机，请输入设备页显示的局域网 IP。', 503) from None
        if '超时' in str(exc):
            raise DeviceError('offline', '连接超时，请核对相机地址和局域网连接。', 503) from None
        raise _offline(exc) from None
    except Exception as exc:
        raise _offline(exc) from None


def connect():
    """Discover and pair with the camera. Raises DeviceError instead of SystemExit.

    A camera may answer mDNS on an interface where its HTTPS service is not
    listening. When the paired certificate works but the read probe fails,
    retry once on the configured paired address.
    """
    from pineacam_app.monitor import board_link

    try:
        primary = board_link.discover()
    except (Exception, SystemExit) as exc:
        raise _offline(exc) from None
    candidates = [primary]
    try:
        configured = board_link.identity()
    except Exception:
        configured = ''
    if configured and configured not in candidates:
        candidates.append(configured)
    last = None
    for host in candidates:
        try:
            from .pairing import saved_client
            request = saved_client(host) or board_link.client(*board_link.paired(host, attempts=1), host)
        except (Exception, SystemExit) as exc:
            mapped = _offline(exc)
            if host == primary:
                raise mapped from None
            last = mapped
            continue
        try:
            device = Device(request, host)
            device.health()
            return device
        except DeviceError as exc:
            last = exc
        except Exception as exc:
            last = _offline(exc)
    raise last
