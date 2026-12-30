"""Local-only HTTP server hosting the PC UI and its JSON API.

Binds 127.0.0.1 only. The page and static assets carry no data; every API
call needs the per-run bearer token printed in the launch URL.
"""
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .ai.settings import fields
from .ai.types import AIError
from .device import DeviceError

UI_DIR = Path(__file__).resolve().parent / 'ui'
STATIC = {
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/devices.js': ('devices.js', 'text/javascript; charset=utf-8'),
    '/devices.css': ('devices.css', 'text/css; charset=utf-8'),
    '/system.js': ('system.js', 'text/javascript; charset=utf-8'),
    '/jsQR.js': ('jsQR.js', 'text/javascript; charset=utf-8'),
    '/setup.js': ('setup.js', 'text/javascript; charset=utf-8'),
    '/report.js': ('report.js', 'text/javascript; charset=utf-8'),
    '/trends.js': ('trends.js', 'text/javascript; charset=utf-8'),
    '/workspace.css': ('workspace.css', 'text/css; charset=utf-8'),
    '/nursery.js': ('nursery.js', 'text/javascript; charset=utf-8'),
    '/baby_rig.js': ('baby_rig.js', 'text/javascript; charset=utf-8'),
    '/avatar.js': ('avatar.js', 'text/javascript; charset=utf-8'),
    '/pose_continuity.js': ('pose_continuity.js', 'text/javascript; charset=utf-8'),
    '/care.js': ('care.js', 'text/javascript; charset=utf-8'),
    '/events.js': ('events.js', 'text/javascript; charset=utf-8'),
    '/ai.js': ('ai.js', 'text/javascript; charset=utf-8'),
    '/ai.css': ('ai.css', 'text/css; charset=utf-8'),
    '/export.js': ('export.js', 'text/javascript; charset=utf-8'),
    '/diary.js': ('diary.js', 'text/javascript; charset=utf-8'),
    '/qa.js': ('qa.js', 'text/javascript; charset=utf-8'),
    '/story.js': ('story.js', 'text/javascript; charset=utf-8'),
    '/intercom.js': ('intercom.js', 'text/javascript; charset=utf-8'),
    '/intercom.css': ('intercom.css', 'text/css; charset=utf-8'),
    '/capture.js': ('capture.js', 'text/javascript; charset=utf-8'),
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "media-src 'self' data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
MAX_BODY = 4096


class HostServer:
    def __init__(self, service, port=0):
        self.service = service
        from .updates import Updates
        self.updates = Updates(service)
        self.token = secrets.token_hex(24)
        self._ui = {name: (UI_DIR / name).read_bytes()
                    for name in ('index.html',) + tuple(f for f, _ in STATIC.values())}
        app = self
        self._thread = None

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status, body, mime, csp=False):
                if isinstance(body, str):
                    body = body.encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('X-Frame-Options', 'DENY')
                if csp:
                    self.send_header('Content-Security-Policy', CSP)
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(body)

            def _json(self, payload, status=200):
                self._send(status, json.dumps(payload, ensure_ascii=False),
                           'application/json; charset=utf-8')

            def _error(self, status, code, message):
                self._json({'error': code, 'message': message}, status)

            def _read_json(self, limit=MAX_BODY):
                if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length', [])) != 1:
                    raise ValueError('body')
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                except ValueError:
                    length = -1
                if not 0 < length <= limit:
                    raise ValueError('body')
                try:
                    payload = json.loads(self.rfile.read(length))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    raise ValueError('body') from None
                if not isinstance(payload, dict):
                    raise ValueError('body')
                return payload

            def _download(self, body, mime, filename):
                self.send_response(200)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Content-Disposition', f'attachment; filename="{filename}"')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.end_headers()
                self.wfile.write(body)

            def _authorized(self):
                got = self.headers.get('Authorization', '').encode()
                want = ('Bearer ' + app.token).encode()
                return secrets.compare_digest(got, want)

            def do_GET(self):
                self._handle('GET')

            def do_POST(self):
                self._handle('POST')

            def do_DELETE(self):
                self._handle('DELETE')

            def _ai(self, method, path, query):
                if query:
                    raise AIError('invalid')
                service = app.service
                action = path[len('/api/ai/'):]
                if method == 'GET' and action == 'status':
                    return self._json(service.ai.status(service.device))
                if method == 'DELETE' and action == 'key':
                    return self._json(service.ai_change(action))
                if method == 'POST':
                    if action in ('settings', 'consent', 'key', 'usage/reset', 'cancel'):
                        return self._json(service.ai_change(action, self._read_json(1024)))
                    if action in ('test', 'models'):
                        return self._json(service.ai.probe(action, self._read_json(256), service.device))
                    if action == 'preview':
                        data = self._read_json(128)
                        fields(data, ('id',), ('id',))
                        return self._json(service.review_preview(data['id']))
                return self._error(404, 'not_found', '接口不存在。')

            def _story(self, method, path):
                import base64
                service = app.service
                action = path[len('/api/story/'):]
                if method == 'GET' and action == 'templates':
                    from .story import TEMPLATES
                    settings = service.ai.settings
                    from .ai.types import TEXT_MODELS, LOCAL_MODEL
                    return self._json({'templates': list(TEMPLATES), 'voice': service.story.voice_status(),
                                       'localText': service.ai.local.available(), 'localName': LOCAL_MODEL,
                                       'cloudModels': TEXT_MODELS, 'demo': service.demo,
                                       'cloudText': not service.demo and settings.cloud and 'text' in settings.scopes})
                if method == 'GET' and action == 'voice':
                    return self._json(service.story.voice_status())
                if method == 'DELETE' and action == 'voice':
                    return self._json(service.story.delete_voice())
                if method == 'POST' and action == 'voice':
                    data = self._read_json(14 * 1024 * 1024)
                    raw_b64 = data.get('wavBase64')
                    if not isinstance(raw_b64, str) or not raw_b64:
                        raise ValueError('wav')
                    return self._json(service.story.save_voice(base64.b64decode(raw_b64, validate=True)))
                if method == 'POST' and action == 'generate':
                    data = self._read_json(1024)
                    return self._json(service.story.generate_text(
                        data.get('theme'), ai_service=service.ai, model=data.get('model'),provider=data.get('provider','template'),
                        cloud_confirmed=data.get('cloudConfirmed') is True and not service.demo))
                if method == 'POST' and action == 'import':
                    return self._json(service.story.import_story(self._read_json(8*1024*1024).get('wavBase64')))
                if method == 'POST' and action == 'synthesize':
                    data = self._read_json(4096)
                    return self._json(service.story.synthesize(
                        data.get('text'), mode=data.get('mode', 'clone'),
                        voice_desc=data.get('voiceDesc') or '温柔缓慢、轻声细语的睡前讲故事声音'))
                if method == 'GET' and action == 'status':
                    return self._json(service.audio_status())
                if method == 'POST' and action == 'play':
                    data = self._read_json(256)
                    return self._json(service.story_play(volume=data.get('volume', 20),
                                                         audio_id=data.get('audioId'), epoch=data.get('epoch')))
                if method == 'POST' and action == 'stop':
                    return self._json(service.story_stop(self._read_json(128).get('epoch')))
                return self._error(404, 'not_found', '接口不存在。')

            def _stream(self):
                frames=app.service.video_frames()
                first=next(frames,None)
                if not first:return self._error(503,'stream','实景暂不可用。')
                try:
                    self.close_connection=True
                    self.connection.settimeout(3)
                    self.send_response(200)
                    self.send_header('Content-Type','application/x-ndjson')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.send_header('Connection','close')
                    self.end_headers()
                    item=first
                    while item:
                        self.wfile.write(json.dumps(item,separators=(',',':')).encode()+b'\n')
                        item=next(frames,None)
                except (DeviceError,OSError,ValueError):
                    pass
                finally:
                    frames.close()

            def _listen(self):
                exchange = app.service.intercom
                source, epoch = exchange.listen(self._read_json(128))
                try:
                    self.send_response(200)
                    self.send_header('Content-Type','application/octet-stream')
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Connection','close')
                    self.end_headers()
                    self.close_connection = True
                    self.connection.settimeout(3)
                    while exchange.active(epoch):
                        # Forward 40 ms of mono PCM at a time. A partial read
                        # can be sent immediately without waiting for more.
                        pcm = getattr(source, 'read1', source.read)(1280)
                        if not pcm or not exchange.active(epoch):
                            break
                        self.wfile.write(pcm)
                except OSError:
                    pass
                finally:
                    source.close()

            def _handle(self, method):
                if self.headers.get('Host', '') != app.addr:
                    return self._error(403, 'forbidden', '非法的主机名。')
                parts = urlsplit(self.path)
                path = parts.path
                if path in ('/', '/index.html'):
                    return self._send(200, app._ui['index.html'], 'text/html; charset=utf-8', csp=True)
                if path in STATIC:
                    name, mime = STATIC[path]
                    return self._send(200, app._ui[name], mime)
                if not path.startswith('/api/'):
                    return self._error(404, 'not_found', '页面不存在。')
                if not self._authorized():
                    return self._error(403, 'forbidden', '访问凭据无效，请从启动窗口重新打开页面。')
                try:
                    if path.startswith('/api/ai/'):
                        return self._ai(method, path, parts.query)
                    if path.startswith('/api/story/'):
                        return self._story(method, path)
                    if method == 'POST' and path == '/api/audio/listen':
                        return self._listen()
                    if method == 'POST' and path == '/api/audio/talk':
                        return self._json(app.service.intercom.talk(self._read_json(12000)))
                    if method == 'POST' and path == '/api/audio/soothe':
                        return self._json(app.service.intercom.soothe(self._read_json(256)))
                    if method == 'GET' and path == '/api/pose':
                        return self._json(app.service.pose())
                    if method == 'GET' and path == '/api/device':
                        return self._json(app.service.device_status())
                    if method == 'GET' and path == '/api/updates':
                        return self._json(app.updates.status())
                    if method == 'POST' and path == '/api/updates':
                        return self._json(app.updates.action(self._read_json(1024)))
                    if method == 'GET' and path == '/api/system':
                        return self._json(app.service.system_status())
                    if method == 'POST' and path == '/api/setup':
                        return self._json(app.service.setup_camera(self._read_json(512)))
                    if method == 'GET' and path == '/api/report':
                        date = parse_qs(parts.query).get('date', [None])[0]
                        return self._json(app.service.daily_report(date))
                    if method == 'POST' and path == '/api/system':
                        return self._json(app.service.system_action(self._read_json(512)))
                    if method == 'GET' and path == '/api/trends':
                        query = parse_qs(parts.query)
                        return self._json(app.service.care_trends(query.get('end',[None])[0],query.get('days',['7'])[0]))
                    if method == 'POST' and path == '/api/device':
                        return self._json(app.service.device_action(self._read_json(512)))
                    if method == 'POST' and path == '/api/alerts':
                        return self._json(app.service.alert_action(self._read_json(256)))
                    if method == 'POST' and path == '/api/desktop':
                        return self._json(app.service.desktop_action(self._read_json(128)))
                    if method == 'GET' and path == '/api/stream':
                        return self._stream()
                    if method == 'GET' and path == '/api/frame':
                        return self._json(app.service.preview_frame())
                    if method == 'GET' and path == '/api/overview':
                        live = parse_qs(parts.query).get('live', ['0'])[0] == '1'
                        return self._json(app.service.overview(live=live))
                    if method == 'GET' and path == '/api/care':
                        date = parse_qs(parts.query).get('date', [None])[0]
                        return self._json(app.service.care_day(date))
                    if method == 'POST' and path == '/api/care':
                        try:
                            payload = self._read_json()
                        except ValueError:
                            return self._error(400, 'invalid', '请求内容不符合要求。')
                        return self._json(app.service.care_action(payload))
                    if method == 'GET' and path == '/api/events':
                        return self._json(app.service.event_center())
                    if method == 'GET' and path == '/api/events/clip':
                        clip_id = parse_qs(parts.query).get('id', [''])[0]
                        return self._json(app.service.event_clip(clip_id))
                    if method == 'POST' and path == '/api/events/review':
                        try:
                            payload = self._read_json(512)
                        except ValueError:
                            return self._error(400, 'invalid', '请求内容不符合要求。')
                        fields(payload, ('id', 'previewId', 'allowLocalFallback'), ('id',))
                        return self._json(app.service.clip_review(
                            payload['id'], start=True, preview_id=payload.get('previewId'),
                            allow_fallback=payload.get('allowLocalFallback', False)))
                    if method == 'GET' and path == '/api/events/review':
                        clip_id = parse_qs(parts.query).get('id', [''])[0]
                        return self._json(app.service.clip_review(clip_id, start=False))
                    if method == 'GET' and path == '/api/events/search':
                        return self._json(app.service.search_status())
                    if method == 'POST' and path == '/api/events/search':
                        try:
                            payload = self._read_json(512)
                        except ValueError:
                            return self._error(400, 'invalid', '请求内容不符合要求。')
                        fields(payload, ('query', 'clipIds'), ('query',))
                        return self._json(app.service.search_clips(
                            payload['query'], clip_ids=payload.get('clipIds')))
                    if method == 'POST' and path == '/api/events/search/cancel':
                        return self._json(app.service.cancel_search())
                    if method == 'GET' and path == '/api/diary':
                        date = parse_qs(parts.query).get('date', [None])[0]
                        return self._json(app.service.diary_day(date))
                    if method == 'POST' and path == '/api/ask':
                        try:
                            payload = self._read_json(1024)
                        except ValueError:
                            return self._error(400, 'invalid', '请求内容不符合要求。')
                        return self._json(app.service.ask(payload.get('q'), payload.get('id')))
                    if method == 'GET' and path == '/api/export':
                        query = parse_qs(parts.query)
                        kind = query.get('kind', [''])[0]
                        date_from = query.get('from', [''])[0]
                        date_to = query.get('to', [''])[0]
                        name, mime, data = app.service.export_file(kind, date_from, date_to)
                        return self._download(data, mime, name)
                    return self._error(404, 'not_found', '接口不存在。')
                except (DeviceError, AIError) as exc:
                    return self._error(exc.status, exc.code, exc.message)
                except RuntimeError as exc:
                    return self._error(503, 'unavailable', str(exc)[:160] or '本地语音引擎暂不可用。')
                except (ValueError, TypeError, KeyError) as exc:
                    msg = str(exc) if isinstance(exc, ValueError) and str(exc) and any(ord(c) > 127 for c in str(exc)) else '请求内容不符合要求，请检查后再试。'
                    return self._error(400, 'invalid', msg)
                except LookupError:
                    return self._error(404, 'not_found', '没有找到对应内容。')
                except Exception:
                    return self._error(500, 'error', '本机服务暂时不可用，请稍后再试。')

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.port = self.server.server_port
        self.addr = f'127.0.0.1:{self.port}'
        self.url = f'http://{self.addr}/?t={self.token}'

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self.server.serve_forever, name='host-app-http', daemon=True)
            self._thread.start()
        return self

    def serve_forever(self):
        self.server.serve_forever()

    def close(self):
        self.service.stop()
        if self._thread is not None:
            self.server.shutdown()
            self._thread = None
        self.server.server_close()
        device = self.service.device
        if device is not None and hasattr(device, 'close'):
            try:
                device.close()
            except Exception:
                pass
