"""Offline contracts for the desktop AI service. All credentials and images are synthetic."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from host_app.ai.key_store import ENV_NAME, KeyStore
from host_app.ai.settings import Settings, SettingsStore
from host_app.ai.types import AIError, VISION_MODELS

FAKE = 'offline-test-only-' + 'q' * 18


class TemporarySettings(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.keys = KeyStore(self.root, env={})
        self.store = SettingsStore(self.root)

    def error(self, code, fun, *args, **kwargs):
        with self.assertRaises(AIError) as ctx:
            fun(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code)
        self.assertNotIn(FAKE, str(ctx.exception))


class TestSettings(TemporarySettings):
    def test_closed_defaults_and_roundtrip(self):
        defaults = self.store.load()
        self.assertEqual(VISION_MODELS[0], 'MiniCPM-V-4.7-35B-A3B')
        self.assertEqual(defaults.model, 'MiniCPM-V-4.7-35B-A3B')
        self.assertEqual((defaults.provider, defaults.cloud, defaults.scopes), ('local', False, set()))
        self.error('consent_required', defaults.change, dict(cloudEnabled=True))
        active = defaults.consent(dict(granted=True, scopes=['text', 'frames'])).change(
            dict(provider='map', cloudEnabled=True, map=dict(model=VISION_MODELS[1])))
        self.store.save(active)
        self.assertEqual(self.store.load(), active)
        self.assertFalse(active.consent(dict(granted=False)).cloud)
        self.assertFalse(active.consent(dict(granted=True, scopes=['frames'])).cloud)
        self.assertEqual(set(active.public()), {'active', 'cloudEnabled', 'map', 'consent'})

    def test_invalid_scopes_unknown_fields_text_models_and_mock(self):
        s = Settings()
        for data in (dict(provider='mock'), dict(map=dict(model='MiniCPM5-1B'))):
            self.error('unsupported', s.change, data)
        self.assertEqual(s.change(dict(provider='mock'), demo=True).provider, 'mock')
        for data in (dict(cloudEnabled=1), dict(key=FAKE), dict(map={'baseUrl': 'https://invalid/'}), {}):
            self.error('invalid', s.change, data)
        for scopes in ([], ['audio'], ['care'], ['video'], ['text', 'text'], [[]], 'text'):
            self.error('invalid', s.consent, dict(granted=True, scopes=scopes))
        self.error('invalid', s.consent, dict(granted='yes', scopes=['text']))

    def test_invalid_persisted_settings_fail_closed(self):
        data = Settings().consent(dict(granted=True, scopes=['text'])).change(
            dict(provider='map', cloudEnabled=True)).public()
        data['consent']['policyVersion'] = 0
        for bad in ('{', '[]', 'x' * 4097, json.dumps(data), json.dumps(dict(data, key=FAKE))):
            self.store.path.write_text(bad, encoding='utf-8')
            self.assertEqual(self.store.load(), Settings())
            self.assertTrue(self.store.warning)

    def test_session_key_never_written_or_echoed(self):
        self.error('no_key', self.keys.read)
        result = self.keys.set(FAKE)
        self.assertEqual(result['keySource'], 'session')
        self.assertNotIn(FAKE[-4:], json.dumps(result))
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.keys.read(), FAKE)
        for bad in ('', 'x y', 'x\ny', 'x\r\nHTTP', 'x' * 257, '密钥', None, 1):
            self.error('invalid', self.keys.set, bad)
        self.assertEqual(self.keys.read(), FAKE)
        self.keys.close()
        self.error('no_key', self.keys.read)

    def test_env_priority_and_no_plaintext_fallback(self):
        keys = KeyStore(self.root, env={ENV_NAME: FAKE})
        self.assertEqual(keys.status()['keySource'], 'env')
        self.assertEqual(keys.read(), FAKE)
        self.error('key_managed', keys.set, 'other')
        self.error('key_managed', keys.clear)
        self.error('key_store', KeyStore(env={}).set, FAKE, True)
        with patch('host_app.ai.key_store._dpapi', side_effect=OSError('dpapi failed')):
            self.error('key_store', self.keys.set, FAKE, True)
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows current-user DPAPI')
    def test_windows_protected_roundtrip_corruption_and_clear(self):
        self.assertEqual(self.keys.set(FAKE, True)['keySource'], 'dpapi')
        path = self.root / 'ai.dpapi'
        self.assertNotIn(FAKE.encode(), path.read_bytes())
        again = KeyStore(self.root, env={})
        self.assertEqual(again.read(), FAKE)
        again.set('other')
        self.assertFalse(path.exists())
        self.assertEqual(again.read(), 'other')
        again.set(FAKE, True)
        path.write_bytes(b'not-protected')
        self.error('key_store', again.read)
        self.assertFalse(again.clear()['keyConfigured'])
        self.assertEqual(list(self.root.iterdir()), [])


def sample_clip(count=8, size=(1120, 800), cid='1234567890abcdef', comment='synthetic-private-marker'):
    import base64
    import io
    from PIL import Image
    im = Image.new('RGB', size, (241, 153, 73))
    exif = Image.Exif()
    exif[270] = comment
    buf = io.BytesIO()
    im.save(buf, 'JPEG', exif=exif, comment=comment.encode())
    frame = base64.b64encode(buf.getvalue())
    meta = dict(id=cid, ts=1797123456, count=count, why=['synthetic-private-marker'], private=comment)
    rows = [json.dumps(meta).encode()] + [str((i - 2) * 1200).encode() + b' ' + frame for i in range(count)]
    return b'\n'.join(rows) + b'\n'


class TestGate(TemporarySettings):
    cid = '1234567890abcdef'

    def prepare(self, raw):
        from host_app.ai.gate import prepare
        return prepare(self.cid, raw, 3, 4, VISION_MODELS[0], lambda: 10.0)

    def test_exact_previews_strip_metadata_ids_and_offsets(self):
        import base64
        from io import BytesIO
        from PIL import Image
        raw = sample_clip()
        preview = self.prepare(raw)
        public = preview.public()
        self.assertEqual(len(public['frames']), 6)
        self.assertEqual(public['totalBytes'], len(preview.body))
        self.assertLessEqual(public['textChars'], 2000)
        self.assertEqual(public['expiresIn'], 60)
        for marker in (self.cid, 'synthetic-private-marker', '1797123456', '"offset"', '"ts"', '"why"'):
            self.assertNotIn(marker.encode(), preview.body)
        payload = json.loads(preview.body)
        contents = payload['messages'][0]['content']
        self.assertEqual(contents[0]['text'], public['text'])
        self.assertEqual(len(contents), 7)
        for seen, item in zip(public['frames'], contents[1:]):
            self.assertEqual(item, {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + seen['jpeg']}})
            data = base64.b64decode(seen['jpeg'], validate=True)
            self.assertLessEqual(len(data), 120000)
            self.assertEqual(len(data), seen['bytes'])
            self.assertNotIn(b'synthetic-private-marker', data)
            with Image.open(BytesIO(data)) as im:
                self.assertEqual(im.format, 'JPEG')
                self.assertEqual(max(im.size), 640)
                self.assertFalse(im.getexif())
                self.assertNotIn('comment', im.info)
        preview.verify(raw, 69.9)
        self.error('preview_expired', preview.verify, raw, 70.0)
        self.error('preview_expired', preview.verify, raw + b' ', 20.0)

    def test_small_malformed_and_wrong_id_clips(self):
        self.assertEqual(len(self.prepare(sample_clip(2, (32, 32))).frames), 2)
        for raw in (b'', b'invalid', sample_clip(cid='0' * 16), sample_clip(count=0),
                    sample_clip(count=1).split(b'\n')[0] + b'\n0 YQ==\n'):
            self.error('invalid_clip', self.prepare, raw)
        self.error('too_large', self.prepare, b'\n' * 102)

    def test_cloud_requires_all_scopes_and_key(self):
        from host_app.ai.gate import require_cloud
        from host_app.ai.types import REVIEW_SCOPES
        s = Settings()
        self.error('cloud_disabled', require_cloud, s, self.keys, REVIEW_SCOPES)
        s = s.consent(dict(granted=True, scopes=['text'])).change(dict(cloudEnabled=True))
        self.error('consent_required', require_cloud, s, self.keys, REVIEW_SCOPES)
        s = s.consent(dict(granted=True, scopes=['text', 'frames']))
        self.error('no_key', require_cloud, s, self.keys, REVIEW_SCOPES)
        self.keys.set(FAKE)
        require_cloud(s, self.keys, REVIEW_SCOPES)
        self.error('consent_required', require_cloud, s, self.keys, {'audio'})


def reply(data, status=200, delay=''):
    from host_app.ai.transport import Response
    return Response(status, json.dumps(data).encode(), delay)


def complete(content='pong', model=VISION_MODELS[0]):
    return dict(model=model, choices=[{'message': {'content': content}}],
                usage={'total_tokens': 43})


def rows(count=6):
    return {'frames': [dict(index=n, pose='side', hands='near', object='hand' if n in (3, 4) else 'none',
                            face='B' if n in (3, 4) else 'U') for n in range(1, count + 1)],
            'highlight': 1}


class StubTransport:
    """Cannot open sockets. Enforces the same last-moment gate as the real transport."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.attempts = []
        self.sent = []
        self.before_send = None
        self.after_send = None

    def request(self, path, body, job, authorize, timeout):
        self.attempts.append(path)
        if self.before_send:
            self.before_send()
        if authorize() != FAKE:
            raise AssertionError('unexpected stub credential')
        job.check()
        self.sent.append((path, body))
        if self.after_send:
            self.after_send()
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class TestMap(TemporarySettings):
    def setUp(self):
        from host_app.ai.limits import Limits
        from host_app.ai.map import MapProvider
        from host_app.ai.types import Job
        from host_app.ai.usage import Counts
        super().setUp()
        self.now = 0.0
        self.transport = StubTransport()
        self.provider = MapProvider(Limits(lambda: self.now), self.transport, lambda: self.now)
        self.job = Job('map', VISION_MODELS[0], 1, 'test')
        self.counts = Counts()

    def invoke(self, *responses):
        self.transport.responses.extend(responses)
        self.now += 30
        return self.provider.run(self.job, lambda job, send: FAKE if send else None, self.counts)

    def test_fixed_ping_and_capabilities(self):
        self.assertTrue(self.invoke(reply(complete()))['ok'])
        path, body = self.transport.sent[0]
        self.assertEqual(path, '/v1/chat/completions')
        self.assertEqual(json.loads(body)['messages'], [{'role': 'user', 'content': 'ping'}])
        self.assertEqual(self.counts.tokens, 43)
        self.job.task = 'models'
        available = [VISION_MODELS[1], 'MiniCPM5-1B', FAKE, 'unknown']
        result = self.invoke(reply(dict(data=[{'id': m} for m in available])))
        self.assertEqual(self.transport.sent[-1], ('/v1/models', None))
        self.assertFalse(result['selectedAvailable'])
        self.assertEqual([r['supportsReview'] for r in result['models']], [True, False])
        self.assertNotIn(FAKE, json.dumps(result))
        self.error('invalid_response', self.invoke, reply({'data': [{}]}))

    def test_status_and_bounded_retry(self):
        for status, code in ((301, 'redirect'), (302, 'redirect'), (307, 'redirect'), (308, 'redirect'),
                             (401, 'auth'), (403, 'auth'), (404, 'model_not_found'), (429, 'rate_limited'),
                             (408, 'timeout'), (413, 'too_large'), (500, 'provider_error'), (503, 'provider_error')):
            with self.subTest(status=status):
                self.error(code, self.invoke, reply({'detail': FAKE}, status))
        self.error('rate_limited', self.invoke, reply({}, 429, '11'))
        self.error('rate_limited', self.invoke, reply({}, 429, '0'), reply({}, 429, '0'))
        self.assertTrue(self.invoke(reply({}, 503, '0'), reply(complete()))['ok'])
        self.assertEqual(len(self.transport.sent), self.counts.attempts)
        self.assertEqual(self.counts.frames, 0)
        self.assertEqual(self.counts.textChars, 4 * self.counts.attempts)

    def test_timeout_network_bad_responses(self):
        from host_app.ai.transport import Response
        from host_app.ai.types import MAX_RESPONSE
        self.error('network', self.invoke, OSError(FAKE))
        self.error('timeout', self.invoke, TimeoutError(FAKE))
        self.error('too_large', self.invoke, Response(200, b'x' * (MAX_RESPONSE + 1)))
        for raw in (b'', b'\xff', b'{"choices":[]}', b'{}', b'null', b'{"a":1,"a":2}'):
            self.error('invalid_response', self.invoke, Response(200, raw))
        self.error('invalid_response', self.invoke, reply(complete('pong', 'other')))

    def test_frame_indices_only_no_raw_model_claims(self):
        from host_app.ai.gate import prepare
        from host_app.ai.map import parse_review
        preview = prepare('1234567890abcdef', sample_clip(), 3, 1, VISION_MODELS[0], lambda: 0)
        self.job.preview = preview
        self.job.task = 'clip_review'
        result = self.invoke(reply(complete(json.dumps(rows()))))
        self.assertEqual(result['offsets'], [f.offset for f in preview.frames])
        self.assertEqual(result['face']['status'], 'candidate')
        self.assertIsNone(result['highlight'])
        self.assertEqual(self.transport.sent[0][1], preview.body)
        self.assertEqual(self.counts.frames, 6)
        for change in (dict(index=2), dict(index=True), dict(face='ok'), dict(time=11),
                       dict(hands=[]), dict(object=FAKE), dict(diagnosis='safe')):
            bad = rows()
            bad['frames'][0].update(change)
            self.error('invalid_response', parse_review, complete(json.dumps(bad)), preview)
        for bad in (rows(5), rows(7), dict(rows(), highlight=7), dict(rows(), note=FAKE), {}):
            self.error('invalid_response', parse_review, complete(json.dumps(bad)), preview)
        for value in ('markdown', '{"frames":[{}]}', '请打开文件', '诊断为正常'):
            self.error('invalid_response', parse_review, complete(value), preview)

    def test_side_or_turning_face_never_counts_as_clearly_visible(self):
        from host_app.ai.gate import PROMPT, prepare
        from host_app.ai.map import parse_review
        self.assertIn('不得取 V', PROMPT)
        self.assertIn('只有明确正面无遮挡才取 V', PROMPT)
        self.assertIn('不要因婴儿闭眼睡觉', PROMPT)
        self.assertIn('未挡住口鼻时取 none', PROMPT)
        preview = prepare('1234567890abcdef', sample_clip(), 3, 1, VISION_MODELS[0], lambda: 0)
        payload = rows()
        cases = (('front', 'V', 'none'), ('front', 'V', 'blanket'), ('side', 'V', 'none'),
                 ('side', 'B', 'toy'), ('away', 'V', 'none'), ('unknown', 'V', 'none'))
        for row, (pose, face, obj) in zip(payload['frames'], cases):
            row.update(pose=pose, face=face, object=obj)
        payload['highlight'] = 4
        result = parse_review(complete(json.dumps(payload)), preview)
        self.assertEqual(''.join(result['face']['states']), 'VUUBUU')
        self.assertIsNone(result['highlight'])
        self.assertEqual(result['face']['focus'], 3)
        self.assertIn('能看到口鼻区域', result['notes'][0])
        for index in (1, 2, 4, 5):
            self.assertIn('口鼻区域看不清', result['notes'][index])
        self.assertIn('玩具可能挡住了镜头里的口鼻区域', result['notes'][3])

    def test_cancellation_on_both_sides_of_send(self):
        self.transport.before_send = self.job.cancel.set
        self.error('cancelled', self.invoke, reply(complete()))
        self.assertEqual(self.transport.sent, [])
        self.job.cancel.clear()
        self.transport.before_send = None
        self.transport.after_send = self.job.cancel.set
        self.error('cancelled', self.invoke)
        self.assertEqual(len(self.transport.sent), 1)

    def test_concurrency_rate_and_statistics(self):
        from host_app.ai.usage import Usage
        limits = self.provider.limits
        with limits.slot('map'):
            with self.assertRaises(AIError) as err, limits.slot('map'):
                self.fail('parallel MAP slot')
            self.assertEqual(err.exception.code, 'busy')
        limits.consume()
        limits.consume()
        self.now += 9.9
        self.error('rate_limited', limits.consume)
        self.now += 0.1
        limits.consume()
        usage = Usage(lambda: self.now)
        with usage.track('map', 'test'):
            self.now += 0.25
        for code in ('timeout', 'cancelled'):
            with self.assertRaises(AIError), usage.track('map', 'test'):
                raise AIError(code)
        result = usage.public()[0]
        self.assertEqual([result[k] for k in ('requests', 'success', 'failed', 'timeouts', 'cancelled')],
                         [3, 1, 1, 1, 1])
        self.assertEqual(result['totalMs'], 250)
        with usage.track('local', 'clip_review'):
            usage.reset()
        self.assertEqual(usage.public(), [])


class TestLoopbackOnly(TemporarySettings):
    def test_real_transport_sends_expected_headers_and_stops_redirect(self):
        import http.client
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading
        from host_app.ai.transport import Transport
        from host_app.ai.types import Job, MAX_RESPONSE

        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers['Authorization'] == 'Bearer ' + FAKE))
                self.send_response(302)
                self.send_header('Location', '/should-not-follow')
                self.end_headers()

            def do_POST(self):
                content = self.rfile.read(int(self.headers['Content-Length']))
                seen.append((self.path, content, self.headers['Content-Type']))
                self.send_response(200)
                self.send_header('Content-Length', str(MAX_RESPONSE + 1 if content == b'big' else 2))
                self.end_headers()
                self.wfile.write(b'{}')

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            class Loopback(Transport):
                def _connection(self, timeout):
                    return http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=timeout)

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                t = Loopback()
                job = Job('map', VISION_MODELS[0], 0, 'models')
                args = (job, lambda: FAKE, 2)
                self.assertEqual(t.request('/v1/models', None, *args).status, 302)
                self.assertEqual(seen, [('/v1/models', True)])
                self.assertEqual(t.request('/v1/chat/completions', b'{}', *args).body, b'{}')
                self.assertEqual(seen[-1], ('/v1/chat/completions', b'{}', 'application/json'))
                self.error('too_large', t.request, '/v1/chat/completions', b'big', *args)
                self.error('invalid', t.request, '//unknown', None, *args)
                self.assertEqual(len(seen), 3)
            finally:
                server.shutdown()
                thread.join(2)


class HostCase(TemporarySettings):
    cid = 'd0de000000000001'

    def setUp(self):
        import time
        from host_app.ai.service import AIService
        from host_app.demo import DemoDevice
        from host_app.service import Service
        super().setUp()
        self.clock = time.monotonic
        self.transport = StubTransport()
        self.device = DemoDevice()
        self.addCleanup(self.device.close)
        self.ai = AIService(demo=True, directory=self.root, env={ENV_NAME: FAKE}, transport=self.transport)
        self.service = Service(device=self.device, ai=self.ai)
        self.addCleanup(self.service.stop)
        self.service.poll_once()
        self.source = sample_clip(cid=self.cid, size=(128, 128))
        self.device.clip = lambda cid: self.source

    def configure(self, scopes=('text', 'frames')):
        self.service.ai_change('settings', dict(provider='map'))
        self.service.ai_change('key', {'key': FAKE})
        self.service.ai_change('consent', dict(granted=True, scopes=list(scopes)))
        self.service.ai_change('settings', dict(cloudEnabled=True))

    def preview(self):
        return self.service.review_preview(self.cid)['previewId']

    def done(self):
        import time
        deadline = time.monotonic() + 4
        while self.clock() < deadline:
            value = self.service.clip_review(self.cid)
            if value['status'] == 'done':
                return value['result']
            time.sleep(0.01)
        self.fail('review never completed')

    def mock_local(self):
        self.ai.local.analyst = lambda cid, raw: dict(notes=['仅供本机测试'], offsets=[0])


class TestHostAI(HostCase):
    def test_demo_is_not_inference_and_local_failure_is_not_mock(self):
        status = self.ai.status(self.device)
        self.assertEqual(status['active'], 'local')
        self.assertFalse(status['map']['keyConfigured'])
        self.assertFalse(status['map']['canPersist'])
        self.assertFalse(status['cloudEnabled'])
        with patch.object(self.ai.local, 'available', return_value=False), \
                patch.object(self.device, 'review_clip') as simulated:
            self.service.clip_review(self.cid, start=True)
            failure = self.done()
            self.assertEqual(failure['code'], 'provider_unavailable')
            self.assertFalse(failure['simulated'])
            simulated.assert_not_called()
        self.mock_local()
        self.service.clip_review(self.cid, start=True)
        local = self.done()
        self.assertTrue(local['synthetic'])
        self.assertFalse(local['simulated'])
        self.assertEqual(local['provider'], 'local')
        self.service.ai_change('settings', {'provider': 'mock'})
        self.assertEqual(self.service.clip_review(self.cid)['status'], 'none')
        self.service.clip_review(self.cid, start=True)
        mock = self.done()
        self.assertTrue(mock['simulated'] and mock['synthetic'])
        self.assertEqual(mock['provider'], 'mock')
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.transport.attempts, [])

    def test_no_grant_zero_requests_including_status_probe_and_preview(self):
        self.ai.configure(dict(provider='map'))
        self.ai.status(self.device)
        self.error('cloud_disabled', self.ai.probe, 'test', {})
        self.error('cloud_disabled', self.ai.probe, 'models', {})
        self.error('cloud_disabled', self.preview)
        self.error('cloud_disabled', self.service.clip_review, self.cid, True)
        self.configure(('text',))
        self.error('consent_required', self.preview)
        self.error('consent_required', self.service.clip_review, self.cid, True)
        self.ai.key(None)
        self.error('no_key', self.ai.probe, 'test', {})
        self.assertEqual(self.transport.attempts, [])

    def test_one_confirmation_one_send_exact_body(self):
        self.configure()
        self.error('preview_required', self.service.clip_review, self.cid, True)
        preview = self.service.review_preview(self.cid)
        self.assertEqual(self.transport.sent, [])
        self.transport.responses.append(reply(complete(json.dumps(rows()))))
        first = self.service.clip_review(self.cid, True, preview['previewId'])
        self.assertTrue(first['requestId'])
        result = self.done()
        self.assertEqual((result['provider'], result['model']), ('map', VISION_MODELS[0]))
        self.assertFalse(result['simulated'] or result['degraded'])
        self.assertEqual([f['offset'] for f in preview['frames']], [r['offsetMs'] for r in result['evidence']])
        self.assertEqual(result['usage']['tokens'], 43)
        self.assertEqual(len(self.transport.sent), 1)
        self.assertEqual(len(self.transport.sent[0][1]), preview['totalBytes'])
        self.error('preview_expired', self.service.clip_review, self.cid, True, preview['previewId'])
        self.assertEqual(len(self.transport.attempts), 1)
        self.assertEqual(self.service.clip_review(self.cid)['result'], result)
        self.service.ai_change('settings', {'map': {'model': VISION_MODELS[1]}})
        self.assertEqual(self.service.clip_review(self.cid)['status'], 'none')

    def test_old_preview_invalid_after_configuration_reconnect_deletion_or_cancel(self):
        self.configure()
        for action in (
            lambda: self.service.ai_change('settings', {'map': {'model': VISION_MODELS[1]}}),
            lambda: self.service.ai_change('key', {'key': 'another-session-test'}),
            self.service._reset_device_caches,
            lambda: self.service._sync_clip_state([]),
            lambda: self.service.ai_change('cancel', {'previewId': pid}),
        ):
            pid = self.preview()
            action()
            self.error('preview_expired', self.service.clip_review, self.cid, True, pid)
        pid = self.preview()
        self.error('preview_expired', self.service.clip_review, 'b' * 16, True, pid)
        self.error('preview_expired', self.service.clip_review, self.cid, True, pid)
        self.assertEqual(self.transport.attempts, [])

    def test_clip_substitution_after_confirmation_stops_before_connection(self):
        self.configure()
        pid = self.preview()
        self.source = sample_clip(cid=self.cid, comment='different')
        self.service.clip_review(self.cid, True, pid, True)
        result = self.done()
        self.assertEqual(result['code'], 'preview_expired')
        self.assertFalse(result['degraded'])
        self.assertEqual(self.transport.attempts, [])

    def test_permission_revocation_between_connect_and_write_stops_send(self):
        self.configure()
        self.transport.before_send = lambda: self.service.ai_change('consent', {'granted': False})
        self.service.clip_review(self.cid, True, self.preview(), True)
        self.wait_idle()
        self.assertEqual(self.transport.sent, [])
        self.assertEqual(self.service.clip_review(self.cid), {'status': 'none'})
        self.assertFalse(self.ai.status()['cloudEnabled'])

    def wait_idle(self):
        import time
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if self.ai.usage.public():
                return
            time.sleep(0.01)
        self.fail('provider did not exit')

    def test_cancel_after_dispatch_discards_response_and_suppresses_retry(self):
        self.configure()
        self.mock_local()
        self.transport.after_send = lambda: self.service.ai_change(
            'cancel', {'requestId': self.ai.status()['running'][0]['requestId']})
        self.transport.responses.append(reply({}, 429, '0'))
        self.service.clip_review(self.cid, True, self.preview(), True)
        self.wait_idle()
        self.assertEqual(len(self.transport.sent), 1)
        self.assertEqual(self.service.clip_review(self.cid), {'status': 'none'})
        self.assertEqual(self.ai.usage.public()[0]['cancelled'], 1)

    def test_late_success_after_deletion_is_not_displayed(self):
        self.configure()
        self.transport.after_send = lambda: self.service._sync_clip_state([])
        self.transport.responses.append(reply(complete(json.dumps(rows()))))
        self.service.clip_review(self.cid, True, self.preview())
        self.wait_idle()
        self.assertEqual(self.service.clip_review(self.cid), {'status': 'none'})
        self.assertFalse(self.service._review_results)

    def test_explicit_fallback_only_and_source_is_local(self):
        self.configure()
        self.mock_local()
        self.transport.responses.extend([reply({}, 401), reply({}, 401)])
        self.service.clip_review(self.cid, True, self.preview())
        failed = self.done()
        self.assertEqual(failed['code'], 'auth')
        self.assertFalse(failed['simulated'] or failed['degraded'])
        self.service.clip_review(self.cid, True, self.preview(), True)
        result = self.done()
        self.assertEqual((result['provider'], result['degraded_reason']), ('local', 'auth'))
        self.assertTrue(result['degraded'])
        self.assertFalse(result['simulated'])
        stats = self.ai.status()['usage']
        self.assertEqual({s['provider']: s['failed'] for s in stats}, {'map': 2, 'local': 0})


class TestAIRoutes(HostCase):
    def setUp(self):
        from host_app.server import HostServer
        super().setUp()
        self.server = HostServer(self.service).start()
        self.addCleanup(self.server.close)

    def call(self, path, data=None, *, method=None, allowed=True, status=200):
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', self.server.port, timeout=5)
        try:
            headers = {'Content-Type': 'application/json'}
            if allowed:
                headers['Authorization'] = 'Bearer ' + self.server.token
            body = json.dumps(data).encode() if data is not None else None
            conn.request(method or ('GET' if body is None else 'POST'), '/api/' + path, body=body, headers=headers)
            res = conn.getresponse()
            out = res.read()
            self.assertEqual(res.status, status, path)
            self.assertNotIn(FAKE.encode(), out)
            self.assertNotIn(self.server.token.encode(), out)
            self.assertEqual(res.getheader('Cache-Control'), 'no-store')
            return json.loads(out)
        finally:
            conn.close()

    def test_paths_require_auth_and_reject_unknown_data(self):
        for path in ('status', 'key', 'settings', 'consent', 'test', 'models', 'preview', 'cancel', 'usage/reset'):
            self.call('ai/' + path, {} if path != 'status' else None, allowed=False, status=403)
        self.call('ai/key', method='DELETE', allowed=False, status=403)
        self.call('ai/status?key=x', status=400)
        self.call('ai/key', {'key': FAKE, 'extra': 'x'}, status=400)
        self.call('ai/key', {'key': 'x' * 1500}, status=400)
        self.call('ai/settings', {'map': {'baseUrl': 'https://invalid/'}}, status=400)
        self.call('ai/settings', {'cloudEnabled': True}, status=403)
        self.call('ai/consent', {'granted': True, 'scopes': ['care']}, status=400)
        self.call('ai/test', {'provider': 'map', 'text': 'unexpected'}, status=400)
        self.call('events/review', {'id': self.cid, 'provider': 'map'}, status=400)
        self.call('ai/preview', {'id': self.cid, 'audio': True}, status=400)
        self.call('ai/usage/reset', {'foo': 1}, status=400)
        self.assertEqual(self.transport.attempts, [])

    def test_key_session_and_offline_settings_end_to_end(self):
        status = self.call('ai/status')
        self.assertEqual((status['active'], status['cloudEnabled']), ('local', False))
        self.assertEqual(status['map']['model'], 'MiniCPM-V-4.7-35B-A3B')
        self.assertEqual(status['map']['candidates'],
                         ['MiniCPM-V-4.7-35B-A3B', 'MiniCPM-V-4.7-1B'])
        self.assertEqual(self.call('ai/key', {'key': FAKE})['keySource'], 'session')
        self.call('ai/consent', {'granted': True, 'scopes': ['text']})
        self.call('ai/settings', {'provider': 'map', 'cloudEnabled': True})
        self.call('ai/preview', {'id': self.cid}, status=403)
        self.transport.responses = [reply(complete()), reply(dict(data=[dict(id=VISION_MODELS[0])]))]
        result = self.call('ai/test', {})
        self.assertTrue(result['ok'])
        self.assertTrue(self.call('ai/models', {})['selectedAvailable'])
        self.assertEqual(len(self.call('ai/status')['usage']), 2)
        self.assertEqual(self.call('ai/usage/reset', {})['usage'], [])
        self.assertFalse(self.call('ai/key', method='DELETE')['keyConfigured'])
        self.call('ai/test', {}, status=409)
        self.assertEqual(len(self.transport.sent), 2)

    def test_preview_review_cancel_and_confirmation_replay(self):
        self.configure()
        self.call('events/review', {'id': self.cid}, status=409)
        pid = self.call('ai/preview', {'id': self.cid})['previewId']
        self.assertTrue(self.call('ai/cancel', {'previewId': pid})['cancelled'])
        self.call('events/review', {'id': self.cid, 'previewId': pid}, status=409)
        preview = self.call('ai/preview', {'id': self.cid})
        self.assertEqual(len(self.transport.sent), 0)
        self.transport.responses = [reply(complete(json.dumps(rows())))]
        request = {'id': self.cid, 'previewId': preview['previewId'], 'allowLocalFallback': False}
        self.assertIn('requestId', self.call('events/review', request))
        self.done()
        status = self.call('events/review?id=' + self.cid)
        self.assertEqual(status['result']['provider'], 'map')
        self.call('events/review', request, status=409)
        self.call('ai/consent', {'granted': False})
        self.assertEqual(self.call('events/review?id=' + self.cid), {'status': 'none'})
        self.assertEqual(len(self.transport.sent), 1)


class TestReviewAudit(HostCase):
    def test_out_of_band_key_rotation_never_sends_old_preview(self):
        self.configure()
        pid = self.preview()
        self.ai.keys.set('new-stub-credential')
        self.service.clip_review(self.cid, True, pid, True)
        self.assertEqual(self.done()['code'], 'preview_expired')
        self.assertFalse(self.transport.attempts)

    def test_local_timeout_returns_error_instead_of_disappearing(self):
        self.mock_local()
        with patch('host_app.ai.local.LOCAL_TIMEOUT', 0):
            self.service.clip_review(self.cid, True)
            result = self.done()
        self.assertEqual(result['code'], 'timeout')
        self.assertEqual(self.ai.usage.public()[0]['timeouts'], 1)

    def test_failed_storage_revocation_closes_current_session(self):
        self.configure()
        pid = self.preview()
        with patch.object(self.ai.store, 'save', side_effect=AIError('settings_store')):
            self.error('settings_store', self.service.ai_change, 'consent', {'granted': False})
        self.assertFalse(self.ai.settings.cloud)
        self.error('preview_expired', self.service.clip_review, self.cid, True, pid)
        self.assertFalse(self.transport.attempts)

    def test_cancel_or_change_during_preview_generation(self):
        self.configure()
        original = self.device.clip

        def change(cid):
            self.service.ai_change('settings', {'map': {'model': VISION_MODELS[1]}})
            return original(cid)

        self.device.clip = change
        self.error('preview_expired', self.preview)
        self.assertFalse(self.transport.attempts)
        self.assertFalse(self.service._clip_reads)

    def test_map_rejects_expired_confirmation_even_without_polling(self):
        self.configure()
        pid = self.preview()
        self.ai.clock = lambda: self.clock() + 61
        self.error('preview_expired', self.service.clip_review, self.cid, True, pid)
        self.assertFalse(self.transport.attempts)

    def test_corrupt_settings_no_real_config_and_mock_rejected(self):
        from host_app.ai.service import AIService
        local = AIService(directory=self.root, env={})
        self.addCleanup(local.close)
        self.assertFalse(any(p['simulated'] for p in local.status()['providers']))
        self.error('unsupported', local.configure, {'provider': 'mock'})
        self.error('unsupported', local.probe, 'test', {'provider': 'mock'})
        local.configure({'provider': 'map'})
        local.consent({'granted': True, 'scopes': ['text']})
        local.configure({'cloudEnabled': True})
        again = AIService(directory=self.root, env={})
        self.addCleanup(again.close)
        self.assertTrue(again.settings.cloud)
        self.assertFalse(again.status()['map']['keyConfigured'])
        self.error('no_key', again.probe, 'test', {})


class TestDiaryProvenance(HostCase):
    def test_source_metadata_and_export_escaping(self):
        today = self.service.overview()['today']
        cid = self.service.diary_day(today)['clips'][0]['id']
        for provider, flags, expected in (
                ('map', {'synthetic': True}, 'MAP 云端 · 合成画面'),
                ('local', {'degraded': True}, '本机模型 · 云端失败后转本机'),
                ('mock', {'simulated': True}, '演示模拟')):
            with self.subTest(provider=provider):
                self.service._store_review(cid, dict(provider=provider, **flags,
                                            notes=['观察记录\n![x](https://invalid.test/img)<b>']))
                row = self.service.diary_day(today)['excerpts'][0]
                self.assertEqual(row['source'], expected)
                self.assertEqual(row['simulated'], provider == 'mock')
                exported = self.service.export_file('diary', today, today)[2].decode('utf-8-sig')
                self.assertIn(expected, exported)
                self.assertNotIn('![x](', exported)
                self.assertNotIn('<b>', exported)
                self.assertNotIn('不保存到电脑', exported)
