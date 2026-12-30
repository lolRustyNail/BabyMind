import base64
import csv
import http.client
import io
import json
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from host_app import diary
from host_app import events as ev
from host_app.demo import DemoDevice
from host_app.device import Device, DeviceError, care_upgrade_message, connect, supports_care, version_tuple
from host_app.server import HostServer
from host_app.service import CLIP_CACHE_TTL, REVIEW_CACHE_TTL, Service, day_bounds, today_str

CHROME = Path(r'C:/Program Files/Google/Chrome/Application/chrome.exe')


class FakeDevice:
    """Device-shaped stub with a configurable version and online state."""

    def __init__(self, version='0.3.2', online=True):
        self.version = version
        self.host = '10.23.45.67'
        self.online = online
        self.calls = []
        self.state_data = {
            'now': int(time.time()), 'inside': True, 'people': 1, 'age': 0.08, 'fps': 41.5,
            'obs': {'face': 'clear', 'posture': 'front', 'flags': [], 'view': 'ok',
                    'visibility': 'landmarks', 'track': 'single', 'score': 22, 'near': []},
            'today': {'body': 4},
        }
        self.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': []}
        self.clip_data = {}
        self.care_items = []
        self.summary_days = None
        self.clips_error = None
        self.ask_result = {'answer': '今日记录到活动段 4 段、扭头 0 次、挥手 0 次、踢腿 0 次。',
                           'source': '今日统计', 'engine': '本地规则', 'clip': None}
        self.ask_error = None
        self.ask_payloads = []

    def _check(self):
        if not self.online:
            raise DeviceError('offline', '未连接到松果 CAM，请确认相机已开机并打开宝宝看护应用。', 503)

    def health(self):
        self._check()
        self.calls.append('health')
        return {'tick': time.monotonic(), 'fps': 41.5, 'version': self.version,
                'thumbnail_ok': True, 'age': 0.08}

    def state(self):
        self._check()
        self.calls.append('state')
        return dict(self.state_data)

    def live(self):
        self._check()
        self.calls.append('live')
        return dict(self.state_data, jpg='AAAA')

    def clips(self):
        self._check()
        self.calls.append('clips')
        if self.clips_error is not None:
            raise self.clips_error
        return dict(self.clips_data)

    def clip(self, clip_id):
        self._check()
        self.calls.append('clip')
        if clip_id in self.clip_data:
            return self.clip_data[clip_id]
        raise DeviceError('not_found', '录像片段不存在或已从相机移除。', 404)

    def reports(self):
        self._check()
        self.calls.append('reports')
        return [{'date': today_str(), 'stats': {'body': 4}, 'peak': None, 'seconds': 120, 'report': None}]

    def ensure_care(self):
        self._check()
        if not supports_care(self.version):
            raise DeviceError('upgrade', care_upgrade_message(self.version), 409)

    def care_profiles(self):
        self.ensure_care()
        return {'items': [{'id': 1, 'name': '宝宝', 'birthday': '', 'sex': ''}], 'active': 1}

    def care_records(self, start, end, baby=None):
        self.ensure_care()
        return {'items': list(self.care_items)}

    def care_summary(self, end, days=1):
        self.ensure_care()
        if self.summary_days is not None:
            return {'days': list(self.summary_days), 'last_feed': None}
        return {'days': [{'date': today_str(), 'feed_cnt': 0, 'breast_min': 0, 'bottle_ml': 0, 'pee': 0,
                          'poop': 0, 'sleep_min': 0, 'temp': None, 'growth': None, 'med': 0}], 'last_feed': None}

    def care_post(self, payload):
        self.ensure_care()
        if payload.get('op') == 'add' and (payload.get('record') or {}).get('kind') == 'bad':
            raise DeviceError('invalid', '填写的内容不符合要求，请检查后再试。', 400)
        return {'item': {'id': 5, **(payload.get('record') or {})}}

    def ask(self, payload):
        self._check()
        self.calls.append('ask')
        self.ask_payloads.append(payload)
        if self.ask_error is not None:
            raise self.ask_error
        return self.ask_result


def call(server, method, path, token=None, data=None, host=None, raw=None):
    conn = http.client.HTTPConnection('127.0.0.1', server.port, timeout=15)
    headers = {}
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    if data is not None:
        raw = json.dumps(data).encode('utf-8')
    if raw is not None:
        headers['Content-Type'] = 'application/json'
        headers['Content-Length'] = str(len(raw))
    if host is not None:
        headers['Host'] = host
    conn.request(method, path, body=raw, headers=headers)
    res = conn.getresponse()
    body = res.read()
    out = (res.status, {k.lower(): v for k, v in res.getheaders()}, body)
    conn.close()
    return out


def json_body(body):
    return json.loads(body.decode('utf-8'))


class TestDevice(unittest.TestCase):
    def test_version_compare(self):
        self.assertEqual(version_tuple('0.3.2'), (0, 3, 2))
        self.assertEqual(version_tuple('0.3.2-demo'), (0, 3, 2))
        self.assertFalse(supports_care('0.3.1'))
        self.assertFalse(supports_care('0.3.0'))
        self.assertFalse(supports_care(''))
        self.assertFalse(supports_care(None))
        self.assertTrue(supports_care('0.3.2'))
        self.assertTrue(supports_care('0.3.2-demo'))
        self.assertTrue(supports_care('0.3.10'))
        self.assertTrue(supports_care('0.10.0'))

    def test_call_errors(self):
        def requester(exc):
            def request(path, data=None, timeout=None):
                raise exc
            return request

        def device(exc, version='0.3.2'):
            d = Device(requester(exc), '10.23.45.67')
            d.version = version
            return d

        cases = [
            (HTTPError('https://x', 400, 'bad', {}, None), 'invalid', 400),
            (HTTPError('https://x', 404, 'missing', {}, None), 'not_found', 404),
            (HTTPError('https://x', 403, 'forbidden', {}, None), 'forbidden', 403),
            (HTTPError('https://x', 500, 'boom', {}, None), 'device', 502),
            (ConnectionRefusedError('refused'), 'offline', 503),
            (TimeoutError('slow'), 'offline', 503),
        ]
        for exc, code, status in cases:
            with self.subTest(exc=exc):
                with self.assertRaises(DeviceError) as ctx:
                    device(exc).state()
                self.assertEqual((ctx.exception.code, ctx.exception.status), (code, status))

        bad_json = Device(lambda path, data=None, timeout=None: b'not json', 'host')
        with self.assertRaises(DeviceError) as ctx:
            bad_json.state()
        self.assertEqual(ctx.exception.code, 'device')

    def test_care_flow_and_version_gate(self):
        state = {'version': '0.3.1'}
        seen = []

        def request(path, data=None, timeout=None):
            seen.append((path, data, timeout))
            if path == 'health':
                return json.dumps({'version': state['version']}).encode()
            if path.startswith('care/records'):
                return json.dumps({'items': []}).encode()
            if path == 'care':
                return json.dumps({'item': {'id': 9}}).encode()
            raise AssertionError(path)

        device = Device(request, '10.23.45.67')
        device.health()
        self.assertEqual(device.version, '0.3.1')
        with self.assertRaises(DeviceError) as ctx:
            device.care_records(100, 200)
        self.assertEqual(ctx.exception.code, 'upgrade')
        self.assertIn('0.3.1', ctx.exception.message)
        self.assertFalse(any(p.startswith('care/') for p, _, _ in seen))

        state['version'] = '0.3.2'
        device.health()
        self.assertEqual(device.version, '0.3.2')
        device.care_records(100, 200)
        self.assertEqual(seen[-1][0], 'care/records?from=100&end=200')
        device.care_records(100, 200, baby=3)
        self.assertEqual(seen[-1][0], 'care/records?from=100&end=200&baby=3')
        device.care_post({'op': 'delete', 'id': 9})
        self.assertEqual(seen[-1][0], 'care')
        self.assertEqual(json.loads(seen[-1][1]), {'op': 'delete', 'id': 9})

    def test_ask_request(self):
        seen = []

        def request(path, data=None, timeout=None):
            seen.append((path, json.loads(data), timeout))
            if path == 'ask':
                return json.dumps({'answer': '今天记录到活动段 4 段。', 'source': '今日统计',
                                   'engine': '本地规则', 'clip': None}).encode()
            raise AssertionError(path)

        device = Device(request, '10.23.45.67')
        self.assertEqual(device.ask({'q': '今天动了多少次？'})['answer'], '今天记录到活动段 4 段。')
        self.assertEqual(seen, [('ask', {'q': '今天动了多少次？'}, 8)])
        with self.assertRaises(DeviceError) as ctx:
            device.ask(['not', 'a', 'dict'])
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        self.assertEqual(len(seen), 1)

    def test_connect_failures(self):
        from pineacam_app.monitor import board_link
        with patch.object(board_link, 'discover', return_value='10.23.45.67'), \
                patch.object(board_link, 'paired', side_effect=SystemExit('等待松果 CAM 联网（10.23.45.67）')):
            with self.assertRaises(DeviceError) as ctx:
                connect()
            self.assertEqual(ctx.exception.code, 'offline')
            self.assertIn('等待松果 CAM 联网', ctx.exception.message)
        with patch.object(board_link, 'discover', return_value='10.23.45.67'), \
                patch.object(board_link, 'paired', side_effect=RuntimeError('ssh missing')):
            with self.assertRaises(DeviceError) as ctx:
                connect()
            self.assertEqual(ctx.exception.code, 'offline')

    def test_connect_falls_back_when_discovered_interface_refuses_https(self):
        from pineacam_app.monitor import board_link
        seen = []

        def fake_paired(host, *, attempts):
            self.assertEqual(attempts, 1)
            seen.append(('paired', host))
            return (object(), 't' * 32)

        def fake_client(ctx, token, host):
            def request(path, data=None, timeout=None):
                seen.append((host, path))
                if host == '10.220.185.1':
                    raise ConnectionRefusedError(10061, 'refused')
                return json.dumps({'version': '0.3.2'}).encode('utf-8')
            return request

        with patch.object(board_link, 'discover', return_value='10.220.185.1'), \
                patch.object(board_link, 'identity', return_value='192.168.5.67'), \
                patch.object(board_link, 'paired', side_effect=fake_paired), \
                patch.object(board_link, 'client', side_effect=fake_client):
            device = connect()
        self.assertEqual((device.host, device.version), ('192.168.5.67', '0.3.2'))
        self.assertEqual(seen, [('paired', '10.220.185.1'), ('10.220.185.1', 'health'),
                                ('paired', '192.168.5.67'), ('192.168.5.67', 'health')])

    def test_connect_uses_healthy_primary_without_fallback(self):
        from pineacam_app.monitor import board_link
        seen = []

        def fake_client(ctx, token, host):
            def request(path, data=None, timeout=None):
                seen.append((host, path))
                return json.dumps({'version': '0.3.2'}).encode('utf-8')
            return request

        with patch.object(board_link, 'discover', return_value='192.168.5.67'), \
                patch.object(board_link, 'identity', return_value='10.0.0.9'), \
                patch.object(board_link, 'paired', return_value=(object(), 't' * 32)), \
                patch.object(board_link, 'client', side_effect=fake_client):
            device = connect()
        self.assertEqual(device.host, '192.168.5.67')
        self.assertEqual(seen, [('192.168.5.67', 'health')])


class TestService(unittest.TestCase):
    def setUp(self):
        self.device = DemoDevice()
        self.service = Service(device=self.device, demo=True)
        self.service.poll_once()
        self.today = today_str()

    def tearDown(self):
        self.service.stop()
        self.device.close()

    def test_overview_snapshot(self):
        ov = self.service.overview()
        self.assertEqual(ov['mode'], 'demo')
        self.assertTrue(ov['demo'])
        self.assertTrue(ov['online'])
        self.assertEqual(ov['version'], '0.3.2-demo')
        self.assertTrue(ov['care_supported'])
        self.assertEqual(ov['care_hint'], '')
        self.assertTrue(ov['state']['inside'])
        self.assertEqual(len(ov['reports']), 7)
        self.assertEqual(ov['today'], self.today)
        self.assertEqual(ov['care_today']['date'], self.today)
        self.assertEqual(ov['care_today']['summary']['feed_cnt'], 5)
        self.assertEqual(ov['care_today']['profiles']['active'], 1)
        self.assertNotIn('jpg', ov['state'])
        self.assertIsNone(ov['image'])

    def test_live_request_marks_snapshot(self):
        self.service.overview(live=True)
        self.assertTrue(self.service._wants_live())
        self.service.poll_once()
        ov = self.service.overview()
        self.assertTrue(ov['live'])
        self.assertTrue(ov['image'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(ov['mode'], 'demo')
        self.assertTrue(ov['online'])

    def test_care_day_and_actions(self):
        bundle = self.service.care_day(self.today)
        self.assertTrue(bundle['supported'])
        self.assertEqual(len(bundle['records']), 16)
        self.assertEqual(bundle['summary']['feed_cnt'], 5)
        self.assertEqual(bundle['summary']['breast_min'], 30)
        self.assertEqual(bundle['summary']['bottle_ml'], 320)
        self.assertEqual(bundle['profiles']['items'][0]['name'], '宝宝')

        ts = int(time.time()) - 30
        added = self.service.care_action({'op': 'add', 'record': {
            'ts': ts, 'kind': 'feed', 'data': {'mode': 'bottle', 'type': 'breast', 'ml': 100}, 'note': '测试'}})
        self.assertTrue(added['ok'])
        rid = added['item']['id']
        self.assertEqual(added['item']['note'], '测试')

        bundle = self.service.care_day(self.today)
        self.assertEqual(len(bundle['records']), 17)
        self.assertEqual(bundle['summary']['feed_cnt'], 6)
        self.assertEqual(bundle['summary']['bottle_ml'], 420)
        self.assertEqual(bundle['last_feed']['id'], rid)

        self.service.poll_once()
        ov = self.service.overview()
        self.assertEqual(ov['care_today']['summary']['feed_cnt'], 6)

        updated = self.service.care_action({'op': 'update', 'id': rid, 'record': {
            'ts': ts, 'kind': 'feed', 'data': {'mode': 'breast', 'side': 'both', 'minutes': 20}, 'note': ''}})
        self.assertEqual(updated['item']['data']['minutes'], 20)
        bundle = self.service.care_day(self.today)
        self.assertEqual(bundle['summary']['breast_min'], 50)
        self.assertEqual(bundle['summary']['bottle_ml'], 320)

        self.service.care_action({'op': 'delete', 'id': rid})
        bundle = self.service.care_day(self.today)
        self.assertEqual(len(bundle['records']), 16)
        self.assertEqual(bundle['summary']['feed_cnt'], 5)

    def test_care_validation_and_profiles(self):
        with self.assertRaises(ValueError):
            self.service.care_day('2026-13-40')
        d = date.fromisoformat(self.today)
        with self.assertRaises(ValueError):
            self.service.care_day((d + timedelta(days=1)).isoformat())
        with self.assertRaises(ValueError):
            self.service.care_day((d - timedelta(days=370)).isoformat())
        with self.assertRaises(ValueError):
            self.service.care_action(['not', 'a', 'dict'])
        with self.assertRaises(ValueError):
            self.service.care_action({'op': 'zap'})
        with self.assertRaises(DeviceError) as ctx:
            self.service.care_action({'op': 'add', 'record': {'ts': int(time.time()), 'kind': 'nope', 'data': {}}})
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        with self.assertRaises(DeviceError) as ctx:
            self.service.care_action({'op': 'delete', 'id': 999999})
        self.assertEqual(ctx.exception.code, 'not_found')

        res = self.service.care_action({'op': 'profile', 'profile': {'name': '二宝', 'birthday': '2026-06-01', 'sex': 'girl'}})
        pid = res['profile']['id']
        self.assertGreater(pid, 1)
        self.service.care_action({'op': 'select', 'id': pid})
        bundle = self.service.care_day(self.today)
        self.assertEqual(bundle['records'], [])
        self.assertEqual(bundle['profiles']['active'], pid)
        self.service.poll_once()
        self.assertEqual(self.service.overview()['care_today']['summary']['feed_cnt'], 0)
        self.service.care_action({'op': 'select', 'id': 1})
        self.assertEqual(len(self.service.care_day(self.today)['records']), 16)


class TestServiceModes(unittest.TestCase):
    def test_pose_only_uses_selected_state_and_drops_ambiguous_points(self):
        fake=FakeDevice()
        svc=Service(device=fake)
        try:
            svc.poll_once()
            fake.calls.clear()
            points=DemoDevice._pose(.2)
            points[10]=[1050, 400]
            fake.state_data.update(points=points, tick=122.4, jpg='not-a-frame', poses=[[1,2,3]])
            obs=fake.state_data['obs']
            obs.update(track='single',view='ok')
            pose=svc.pose()
            self.assertEqual(set(pose),{'status','tick','age','points','demo','retained','back','epoch'})
            self.assertEqual(pose['status'],'ok')
            self.assertIsNone(pose['points'][10])
            self.assertEqual(pose['points'][5],[378,246])
            for track in ('ambiguous','acquiring','outside','changed','empty'):
                obs['track']=track
                self.assertEqual(svc.pose(),{'status':track,'epoch':pose['epoch']})
            obs['track']='retained'
            self.assertTrue(svc.pose()['retained'])
            obs['view']='shift'
            self.assertEqual(svc.pose(),{'status':'shift','epoch':pose['epoch']})
            obs['view']='ok'
            fake.state_data['age']=1.1
            self.assertEqual(svc.pose(),{'status':'stale','epoch':pose['epoch']})
            self.assertEqual(set(fake.calls),{'state'})
            self.assertFalse(svc._wants_live())
        finally:
            svc.stop()

    def test_upgrade_device(self):
        fake = FakeDevice(version='0.3.1')
        service = Service(device=fake)
        try:
            service.poll_once()
            ov = service.overview()
            self.assertEqual(ov['mode'], 'device')
            self.assertTrue(ov['online'])
            self.assertFalse(ov['care_supported'])
            self.assertIn('0.3.1', ov['care_hint'])
            self.assertIn('0.3.2', ov['care_hint'])
            self.assertIsNone(ov['care_today'])
            self.assertIsNone(ov['care_error'])
            self.assertEqual(ov['state']['people'], 1)
            with self.assertRaises(DeviceError) as ctx:
                service.care_day(today_str())
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('upgrade', 409))
            with self.assertRaises(DeviceError) as ctx:
                service.care_action({'op': 'add', 'record': {'ts': int(time.time()), 'kind': 'feed', 'data': {}}})
            self.assertEqual(ctx.exception.code, 'upgrade')
        finally:
            service.stop()

    def test_preview_warmup_stale_and_disconnect(self):
        fake = FakeDevice()
        service = Service(device=fake)
        try:
            service.poll_once()
            fake.live = lambda: dict(roi=[0,0,640,640])
            self.assertIsNone(service.preview_frame()['image'])
            fake.live = lambda: dict(jpg='OLD', age=3)
            self.assertIsNone(service.preview_frame()['image'])
            fake.live = lambda: dict(jpg='AAAA', age=.12, poses=[[11,33]], roi=[0,0,640,640])
            frame = service.preview_frame()
            self.assertEqual(frame['image'], 'data:image/jpeg;base64,AAAA')
            self.assertEqual(frame['poses'], [[11,33]])
            self.assertEqual(frame['roi'], [0,0,640,640])
            self.assertIsNone(service.overview()['image'])
            self.assertFalse(service._wants_live())
            def disconnected():
                service._reset_device_caches()
                return dict(jpg='OLD')
            fake.live = disconnected
            with self.assertRaises(DeviceError) as exc:
                service.preview_frame()
            self.assertEqual(exc.exception.code, 'stale')
        finally:
            service.stop()

    def test_live_frame_and_state_cleaning(self):
        fake = FakeDevice(version='0.3.2')
        service = Service(device=fake)
        try:
            service.poll_once()
            ov = service.overview()
            self.assertNotIn('live', fake.calls)
            self.assertIsNone(ov['image'])
            self.assertTrue(ov['care_supported'])
            service.overview(live=True)
            service.poll_once()
            ov = service.overview()
            self.assertIn('live', fake.calls)
            self.assertEqual(ov['image'], 'data:image/jpeg;base64,AAAA')
            self.assertIsInstance(ov['image_at'], int)
            self.assertNotIn('jpg', ov['state'])
            self.assertTrue(ov['live'])
        finally:
            service.stop()

    def test_offline_and_recovery(self):
        fake = FakeDevice(version='0.3.2', online=False)
        service = Service(device=fake)
        try:
            service.poll_once()
            ov = service.overview()
            self.assertFalse(ov['online'])
            self.assertFalse(ov['connecting'])
            self.assertIn('未连接到松果 CAM', ov['error'])
            with self.assertRaises(DeviceError) as ctx:
                service.care_day(today_str())
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('offline', 503))
            fake.online = True
            service.poll_once()
            self.assertTrue(service.overview()['online'])
        finally:
            service.stop()

    def test_repeated_link_failures_produce_one_link_alert_and_one_recovery(self):
        now = [0.]
        devices = [FakeDevice(), FakeDevice()]
        first, second = devices
        reconnect = Mock(side_effect=[first,DeviceError('offline','离线',503),second])
        service = Service(connector=reconnect,monotonic=lambda:now[0])
        self.addCleanup(service.stop)
        service.poll_once()
        start_epoch = service.device_status()['epoch']
        first.online = False
        for t in [2,4,5,6,7,8,9]:
            now[0] = t
            service.poll_once()
            self.assertFalse(service.device_status()['online'])
        self.assertEqual(reconnect.call_count,2)
        now[0] = 10
        service.poll_once()
        self.assertTrue(service.device_status()['online'])
        self.assertIs(service.device,second)
        self.assertGreater(service.device_status()['epoch'],start_epoch)
        link = service.system_status()['link']
        self.assertEqual((link['recoveries'],link['last_recovery']),(1,8))
        self.assertEqual([a['kind'] for a in service.device_status()['alerts']['items']],['restored','link'])
        self.assertNotIn('live',second.calls)

    def test_connector_offline_backoff(self):
        attempts = []

        def connector():
            attempts.append(1)
            if len(attempts) == 1:
                raise DeviceError('offline', '连接失败示例', 503)
            return FakeDevice(version='0.3.2')

        service = Service(connector=connector)
        try:
            service.poll_once()
            ov = service.overview()
            self.assertFalse(ov['online'])
            self.assertEqual(ov['error'], '连接失败示例')
            service.poll_once()
            self.assertEqual(len(attempts), 1)  # backoff before retrying a failed pair
            service._connect_fail_at = -1e9
            service.poll_once()
            self.assertEqual(len(attempts), 2)
            ov = service.overview()
            self.assertTrue(ov['online'])
            self.assertEqual(ov['host'], '10.23.45.67')
        finally:
            service.stop()


def make_clip(cid='abcdef0123456789', ts=None, why=('hidden', 'near'), offsets=(-2000, -1000, 0, 1000),
              jpeg=b'\xff\xd8fake\xff\xd9'):
    ts = int(time.time()) if ts is None else int(ts)
    offsets = list(offsets)
    meta = dict(id=cid, ts=ts, why=list(why), first=offsets[0], last=offsets[-1], count=len(offsets))
    frame = base64.b64encode(jpeg).decode('ascii')
    lines = [json.dumps(meta, ensure_ascii=False)] + [f'{o} {frame}' for o in offsets]
    return ('\n'.join(lines) + '\n').encode('utf-8')


class TestEventsModule(unittest.TestCase):
    def test_labels_and_levels(self):
        self.assertEqual(ev.kind_label('handR'), '右手活动')
        self.assertEqual(ev.kind_label('hidden'), '鼻眼点位丢失')
        self.assertEqual(ev.kind_label('unknown-kind'), 'unknown-kind')
        self.assertEqual(ev.kind_label(None), '其他事件')
        self.assertEqual(ev.kind_level('roll'), 2)
        self.assertEqual(ev.kind_level('turns'), 0)
        self.assertEqual(ev.kind_level('nope'), 0)
        self.assertEqual(ev.level_name(0), '仅记录')
        self.assertEqual(ev.level_name(1), '普通提醒')
        self.assertEqual(ev.level_name(2), '重点提醒')
        self.assertEqual(ev.level_name(99), '仅记录')
        self.assertEqual([r['kind'] for r in ev.reasons_for(['hidden', 7, 'near'])], ['hidden', 'near'])
        self.assertEqual(ev.reasons_for(['hidden', 'near'])[0],
                         dict(kind='hidden', label='鼻眼点位丢失', level=2))
        self.assertEqual(ev.clip_labels(['hidden', 'near', 'hidden']), ['鼻眼点位丢失', '持续手近脸'])
        self.assertEqual(ev.clip_labels(None), [])
        self.assertEqual(ev.clip_level(['turns', 'near', 'roll']), 2)
        self.assertEqual(ev.clip_level([]), 0)

    def test_normalize_listing(self):
        with self.assertRaises(ValueError):
            ev.normalize_listing([])
        with self.assertRaises(ValueError):
            ev.normalize_listing({'items': 'nope'})
        listing = ev.normalize_listing({
            'enabled': 1, 'pending': -2, 'error': 'x' * 300,
            'items': [
                {'id': '0123456789abcdef', 'ts': 100, 'why': ['roll'], 'first': -10, 'last': 20, 'count': 3},
                {'id': 'bad', 'ts': 100, 'why': ['roll']},
                {'id': 'aaaaaaaaaaaaaaaa', 'ts': -1, 'why': []},
                {'id': 'bbbbbbbbbbbbbbbb', 'ts': True, 'why': []},
                {'id': 'cccccccccccccccc', 'ts': 300, 'why': 'hidden', 'first': 'x', 'last': 2.5, 'count': -4},
                'not-a-dict',
                {'id': 'dddddddddddddddd', 'ts': 200, 'why': ['near', 3, 'x' * 40]},
            ],
        })
        self.assertTrue(listing['enabled'])
        self.assertEqual(listing['pending'], 0)
        self.assertEqual(len(listing['error']), 120)
        self.assertEqual([m['id'] for m in listing['items']],
                         ['cccccccccccccccc', 'dddddddddddddddd', '0123456789abcdef'])
        self.assertEqual(listing['items'][0], dict(id='cccccccccccccccc', ts=300, why=[], first=0, last=0, count=0))
        self.assertEqual(listing['items'][1]['why'], [])
        self.assertEqual(listing['items'][2]['count'], 3)

        many = ev.normalize_listing({'items': [
            {'id': f'{i:016x}', 'ts': i, 'why': []} for i in reversed(range(200))]})
        self.assertEqual(len(many['items']), 120)
        self.assertEqual(many['items'][0]['ts'], 199)
        self.assertEqual(many['items'][-1]['ts'], 80)

    def test_parse_clip(self):
        raw = make_clip('0123456789abcdef', ts=1700000000, why=('hidden', 'near'), offsets=(-2000, -1000, 0))
        meta, frames = ev.parse_clip(raw)
        self.assertEqual(meta, dict(id='0123456789abcdef', ts=1700000000, why=['hidden', 'near'],
                                    first=-2000, last=0, count=3))
        self.assertEqual([f['offset'] for f in frames], [-2000, -1000, 0])
        self.assertEqual(base64.b64decode(frames[0]['jpeg']), b'\xff\xd8fake\xff\xd9')
        meta2, frames2 = ev.parse_clip(raw.decode('utf-8'))
        self.assertEqual(meta2['count'], 3)
        self.assertEqual(len(frames2), 3)

        bad_cases = [
            b'',
            b'{"id":"0123456789abcdef","ts":1,"why":[]}\n',
            b'not-json\n0 AAAA\n',
            b'[]\n0 AAAA\n',
            b'{"id":"bad","ts":1,"why":[]}\n0 AAAA\n',
            b'{"id":"0123456789abcdef","ts":"x","why":[]}\n0 AAAA\n',
            b'{"id":"0123456789abcdef","ts":1,"why":[]}\nno-offset AAAA\n',
            b'{"id":"0123456789abcdef","ts":1,"why":[]}\n0 not*base64\n',
            b'{"id":"0123456789abcdef","ts":1,"why":[]}\n0\n',
            b'{"id":"0123456789abcdef","ts":1,"why":[]}\n0 AAAA\n0 AAAA\n',
            b'{"id":"0123456789abcdef","ts":1,"why":[],"count":5}\n0 AAAA\n',
        ]
        for raw_bad in bad_cases:
            with self.subTest(raw=raw_bad[:40]):
                with self.assertRaises(ValueError):
                    ev.parse_clip(raw_bad)
        with self.assertRaises(ValueError):
            ev.parse_clip(None)


class TestDiaryModule(unittest.TestCase):
    def setUp(self):
        self.t0 = day_bounds('2026-12-20')[0]

    def fixture(self):
        t0 = self.t0
        care = {
            'records': [
                {'id': 1, 'ts': t0 + 2 * 3600, 'kind': 'feed',
                 'data': {'mode': 'breast', 'side': 'left', 'minutes': 20}, 'note': '睡前'},
                {'id': 2, 'ts': t0 + 3 * 3600, 'kind': 'sleep',
                 'data': {'place': 'crib', 'minutes': 45}, 'note': ''},
                {'id': 3, 'ts': 'bad', 'kind': 'feed', 'data': {}},
            ],
            'summary': {'feed_cnt': 1, 'breast_min': 20, 'bottle_ml': 0, 'pee': 1, 'poop': 0,
                        'sleep_min': 45, 'med': 0, 'temp': {'celsius': 36.72, 'ts': t0 + 4 * 3600},
                        'growth': {'weight_kg': 6.351, 'height_cm': 62.5, 'ts': t0 + 5 * 3600}},
        }
        report = {'date': '2026-12-20', 'stats': {'body': 12, 'head': 3, 'handL': 2, 'handR': 4, 'leg': 1},
                  'peak': [9, 7], 'seconds': 3725, 'report': [t0 + 23 * 3600, 1]}
        clips = [
            {'id': 'aaaaaaaaaaaaaaaa', 'ts': t0 + 10 * 3600, 'why': ['hidden', 'near'],
             'first': -2000, 'last': 1000, 'count': 4},
            {'id': 'bbbbbbbbbbbbbbbb', 'ts': t0 + 11 * 3600, 'why': ['roll'], 'labels': ['自定义标签']},
            {'id': 'bad', 'ts': t0 + 11 * 3600},
        ]
        recent = [{'ts': t0 + 10 * 3600 + 5, 'kind': 'hidden', 'label': '鼻眼点位丢失', 'level': 2},
                  {'ts': t0 + 12 * 3600, 'kind': 'handR'}]
        excerpts = [
            {'id': 'aaaaaaaaaaaaaaaa', 'notes': ['第一点', '第二点', '第三点', '第四点'],
             'face_status': 'candidate', 'demo': True},
            {'id': 'bbbbbbbbbbbbbbbb', 'notes': [], 'face_status': 'visible'},
            {'id': 'cccccccccccccccc', 'notes': ['不在本日片段'], 'face_status': 'visible'},
        ]
        return diary.build_day('2026-12-20', care=care, report=report, clips=clips,
                               recent_events=recent, excerpts=excerpts)

    def test_build_day_full(self):
        t0 = self.t0
        day = self.fixture()
        self.assertEqual(day['date'], '2026-12-20')
        self.assertEqual(day['weekday'], '周日')
        self.assertFalse(day['demo'])
        self.assertFalse(day['empty'])
        records = day['care']['records']
        self.assertEqual([r['id'] for r in records], [1, 2])
        self.assertEqual(records[0]['detail'], '亲喂 · 左侧 · 备注：睡前 · 20 分钟')
        self.assertEqual(records[1]['detail'], '睡眠 · 婴儿床 · 45 分钟')
        self.assertEqual(day['care']['summary']['temp'], {'celsius': 36.7, 'ts': t0 + 4 * 3600})
        self.assertEqual(day['care']['summary']['growth'],
                         {'weight_kg': 6.35, 'height_cm': 62.5, 'ts': t0 + 5 * 3600})

        act = day['activity']
        self.assertEqual(act['stats'], [
            {'kind': 'body', 'label': '身体活动', 'count': 12},
            {'kind': 'handR', 'label': '右手活动', 'count': 4},
            {'kind': 'head', 'label': '头部活动', 'count': 3},
            {'kind': 'handL', 'label': '左手活动', 'count': 2},
            {'kind': 'leg', 'label': '腿部活动', 'count': 1},
        ])
        self.assertEqual((act['body'], act['head'], act['hand'], act['leg']), (12, 3, 6, 1))
        self.assertEqual(act['peak'], {'hour': 9, 'count': 7, 'label': '09:00–10:00'})
        self.assertEqual(act['focus'], 1)
        self.assertEqual(act['focus_label'], '活动集中的时间')
        self.assertEqual(act['focus_stamp'], t0 + 23 * 3600)

        self.assertEqual([c['id'] for c in day['clips']], ['aaaaaaaaaaaaaaaa', 'bbbbbbbbbbbbbbbb'])
        self.assertEqual(day['clips'][0]['labels'], ['鼻眼点位丢失', '持续手近脸'])
        self.assertEqual((day['clips'][0]['level'], day['clips'][0]['level_name']), (2, '重点提醒'))
        self.assertEqual(day['clips'][0]['duration_s'], 3)
        self.assertEqual(day['clips'][1]['labels'], ['自定义标签'])
        self.assertEqual((day['clips'][1]['level'], day['clips'][1]['level_name']), (2, '重点提醒'))

        self.assertEqual([r['label'] for r in day['recent_events']], ['右手活动', '鼻眼点位丢失'])
        self.assertEqual(day['recent_events'][0]['level'], 0)
        self.assertEqual(day['recent_events'][1]['level'], 2)

        self.assertEqual(len(day['excerpts']), 1)
        ex = day['excerpts'][0]
        self.assertEqual(ex['id'], 'aaaaaaaaaaaaaaaa')
        self.assertEqual(ex['face_status'], 'candidate')
        self.assertTrue(ex['demo'])
        self.assertEqual(ex['notes'], ['第一点', '第二点', '第三点'])

        narrated = day['narrative']
        self.assertEqual(len(narrated), 3)
        self.assertTrue(narrated[0].startswith('这一天共记录 2 条照护记录：'))
        for part in ('喂奶 1 次（亲喂共 20 分钟）', '小便 1 次', '睡眠 45 分', '体温 36.7 ℃',
                     '体重 6.35 kg', '身长 62.5 cm'):
            self.assertIn(part, narrated[0])
        self.assertNotIn('瓶喂', narrated[0])
        self.assertNotIn('用药', narrated[0])
        self.assertTrue(narrated[1].startswith('共记录 12 段活动，9 点这一小时最多（7 段）。'))
        self.assertIn('记录到扭头 3 次、挥手 6 次、踢腿 1 次。', narrated[1])
        self.assertIn('有效跟踪约 1 小时 2 分。', narrated[1])
        self.assertIn('相机上这一天仍保留 2 段录像片段：10:00 鼻眼点位丢失、持续手近脸；11:00 自定义标签。',
                      narrated[2])
        self.assertIn('本次会话已对其中 1 段做了解读', narrated[2])

    def test_markdown_full(self):
        t0 = self.t0
        day = self.fixture()
        text = diary.markdown([day], '2026-12-20', '2026-12-20', baby='小米', generated_at=t0 + 15 * 3600)
        self.assertTrue(text.startswith('# 2026-12-20 周日 · 成长日记\n'))
        self.assertIn('宝宝：小米', text)
        self.assertIn('生成时间：2026-12-20 15:00（东八区）', text)
        self.assertIn('数据来源：松果 CAM 设备端', text)
        self.assertIn('## 2026-12-20 周日', text)
        self.assertEqual(text.count('备注：'), 1)
        self.assertIn('- 02:00 亲喂 · 左侧 · 备注：睡前 · 20 分钟', text)
        self.assertIn('- 03:00 睡眠 · 婴儿床 · 45 分钟', text)
        self.assertIn('- 事件计数：身体活动 12；右手活动 4；头部活动 3；左手活动 2；腿部活动 1。', text)
        self.assertIn('- 活动高峰：09:00–10:00，共 7 段活动。', text)
        self.assertIn('- 有效跟踪：约 1 小时 2 分。', text)
        self.assertIn('- 设备端日报侧重点：活动集中的时间。', text)
        self.assertIn('- 10:00 鼻眼点位丢失、持续手近脸 · 重点提醒 · 3 秒 · 4 帧 · 片段 aaaaaaaaaaaaaaaa', text)
        self.assertIn('- 11:00 自定义标签 · 重点提醒 · 0 秒 · 0 帧 · 片段 bbbbbbbbbbbbbbbb', text)
        self.assertIn('### 片段解读摘录与来源', text)
        self.assertIn('- 10:00 片段 aaaaaaaaaaaaaaaa（演示模拟）：', text)
        self.assertIn('  - 第一点', text)
        self.assertIn('  - 第三点', text)
        self.assertNotIn('第四点', text)
        self.assertNotIn('不在本日片段', text)
        self.assertNotIn('演示模式：以下内容', text)
        self.assertTrue(text.rstrip().endswith('> ' + diary.DISCLAIMER))

        other = diary.build_day('2026-12-19', demo=True)
        multi = diary.markdown([other, day], '2026-12-19', '2026-12-20', demo=True)
        self.assertTrue(multi.startswith('# 成长日记（2026-12-19 至 2026-12-20）\n'))
        self.assertIn('> 演示模式：本文档由合成模拟数据生成，不含真实照护记录或真实画面。', multi)
        self.assertIn('> 演示模式：以下内容来自合成模拟数据，不是真实记录。', multi)
        self.assertEqual(multi.count('> 演示模式：以下内容来自合成模拟数据，不是真实记录。'), 1)
        self.assertEqual(multi.count('\n## '), 2)
        self.assertIn('## 2026-12-19 周六', multi)

    def test_empty_and_care_unsupported(self):
        day = diary.build_day('2026-12-19')
        self.assertTrue(day['empty'])
        self.assertFalse(day['demo'])
        self.assertEqual(day['care']['records'], [])
        self.assertEqual(day['clips'], [])
        self.assertEqual(day['excerpts'], [])
        self.assertEqual(day['narrative'], [
            '这一天还没有在相机端录入照护记录。',
            '这一天没有可用的看护统计：设备只提供近 7 天日统计与最近 80 条事件，'
            '更早的数据请以录像片段或设备端记录为准。',
            '相机上没有这一天仍保留的录像片段（事件录像仅保留最近 7 天、最多 80 段）。',
        ])

        t0 = self.t0
        old = diary.build_day('2026-12-19', care_supported=False,
                              recent_events=[{'ts': t0 + 60, 'kind': 'body'}])
        self.assertFalse(old['empty'])
        self.assertFalse(old['care_supported'])
        self.assertTrue(old['narrative'][0].startswith('看护侧收到 1 条最近设备事件；更早的逐条事件与日统计'))
        self.assertNotIn('照护记录', old['narrative'][0])
        md = '\n'.join(diary.day_markdown(old))
        self.assertIn('## 2026-12-19 周六', md)
        self.assertIn('> 演示模式', '\n'.join(diary.day_markdown(dict(old, demo=True))))
        self.assertIn('- 相机固件不支持照护记录（需要 0.3.2 及以上），本日未包含照护数据。', md)
        self.assertIn('- 这一天没有可用的设备日统计（设备只提供近 7 天）。', md)
        self.assertIn('看护侧收到 1 条最近设备事件', md)

    def test_activity_paragraph_focus_and_empty_counts(self):
        t0 = self.t0
        base = {'stats': {'head': 2}, 'peak': None, 'seconds': 0, 'report': [t0, 0]}
        first = diary.build_day('2026-12-20', report=base)
        self.assertTrue(first['narrative'][1].startswith('记录到扭头 2 次、挥手 0 次、踢腿 0 次。'))
        self.assertTrue(first['narrative'][1].endswith('有效跟踪时长未记录。'))

        third = diary.build_day('2026-12-20', report=dict(base, report=[t0, 2]))
        self.assertTrue(third['narrative'][1].startswith('有效跟踪时长未记录。'))
        self.assertIn('记录到扭头 2 次', third['narrative'][1])

        unknown = diary.build_day('2026-12-20', report=dict(base, report=[t0, 9]))
        self.assertIsNone(unknown['activity']['focus'])
        self.assertIsNone(unknown['activity']['focus_label'])
        self.assertTrue(unknown['narrative'][1].startswith('有效跟踪时长未记录。'))

        quiet = diary.build_day('2026-12-20', report={'stats': {}, 'seconds': 95, 'peak': None, 'report': None})
        self.assertEqual(quiet['activity']['stats'], [])
        self.assertFalse(quiet['empty'])
        self.assertEqual(quiet['narrative'][1], '看护侧这一天没有记录到活动事件，有效跟踪约 1 分 35 秒。')
        md = '\n'.join(diary.day_markdown(quiet))
        self.assertIn('- 没有记录到活动事件。', md)
        self.assertIn('- 有效跟踪约 1 分 35 秒。', md)

        idle = diary.build_day('2026-12-20', report={'stats': {}, 'seconds': 0})
        self.assertEqual(idle['narrative'][1], '看护侧这一天没有记录到活动事件。')

        # malformed stats / peak / report values are ignored rather than echoed
        weird = diary.build_day('2026-12-20', report={
            'stats': {'body': '12', 'head': True, 'hand': -3, 'handL': 2, 'handR': 4, 7: 9},
            'peak': [99, 5], 'seconds': -4, 'report': [t0, True]})
        self.assertEqual(weird['activity']['stats'], [{'kind': 'handR', 'label': '右手活动', 'count': 4},
                                                       {'kind': 'handL', 'label': '左手活动', 'count': 2}])
        self.assertEqual(weird['activity']['hand'], 6)
        self.assertIsNone(weird['activity']['peak'])
        self.assertEqual(weird['activity']['seconds'], 0)
        self.assertIsNone(weird['activity']['focus'])

    def test_format_helpers_and_cleaning(self):
        self.assertEqual(diary.fmt_minutes(0), '0 分')
        self.assertEqual(diary.fmt_minutes(-5), '0 分')
        self.assertEqual(diary.fmt_minutes(45), '45 分')
        self.assertEqual(diary.fmt_minutes(60), '1 小时')
        self.assertEqual(diary.fmt_minutes(75), '1 小时 15 分')
        self.assertEqual(diary.fmt_seconds(0), '0 秒')
        self.assertEqual(diary.fmt_seconds(-2), '0 秒')
        self.assertEqual(diary.fmt_seconds(59), '59 秒')
        self.assertEqual(diary.fmt_seconds(60), '1 分')
        self.assertEqual(diary.fmt_seconds(3725), '1 小时 2 分')
        self.assertEqual(diary.weekday8('2026-12-20'), '周日')
        self.assertEqual(diary.weekday8('bad'), '')
        self.assertIsNone(diary._activity('nope'))
        self.assertEqual(diary._clips([{'id': 5}, 'x', {'id': 'aaaaaaaaaaaaaaaa', 'ts': True,
                                                         'why': 'bad', 'labels': [1, '手势'],
                                                         'first': 'x', 'last': 5, 'count': -2}]),
                         [{'id': 'aaaaaaaaaaaaaaaa', 'ts': 0, 'time': '08:00', 'labels': ['手势'],
                           'level': 0, 'level_name': '仅记录', 'duration_s': 0, 'count': 0, 'ai': None}])
        clip_row = {'id': 'aaaaaaaaaaaaaaaa', 'ts': 0, 'time': '08:00', 'labels': []}
        self.assertEqual(diary._excerpts([{'id': 'aaaaaaaaaaaaaaaa', 'notes': []}], [clip_row]), [])
        self.assertEqual(diary._excerpts([{'id': 'bbbbbbbbbbbbbbbb', 'notes': ['未对应片段']}], [clip_row]), [])


class TestServiceEvents(unittest.TestCase):
    def test_demo_event_center_and_clip(self):
        device = DemoDevice()
        self.addCleanup(device.close)
        service = Service(device=device, demo=True)
        try:
            service.poll_once()
            bundle = service.event_center()
            self.assertEqual(bundle['mode'], 'demo')
            self.assertTrue(bundle['demo'])
            self.assertTrue(bundle['online'])
            self.assertEqual(bundle['version'], '0.3.2-demo')
            clips = bundle['clips']
            self.assertTrue(clips['enabled'])
            self.assertEqual(clips['pending'], 0)
            self.assertEqual(len(clips['items']), 10)
            stamps = [c['ts'] for c in clips['items']]
            self.assertEqual(stamps, sorted(stamps, reverse=True))
            top = clips['items'][0]
            self.assertEqual(top['id'], 'd0de000000000001')
            self.assertEqual(top['why'], ['hidden', 'near'])
            self.assertEqual(top['labels'], ['鼻眼点位丢失', '持续手近脸'])
            self.assertEqual(top['level'], 2)
            self.assertEqual(top['level_name'], '重点提醒')
            self.assertEqual([r['kind'] for r in top['reasons']], ['hidden', 'near'])
            self.assertIsNone(top['ai'])
            self.assertEqual(len(bundle['recent']), 48)
            self.assertEqual(bundle['recent'][0]['kind'], 'body')
            self.assertEqual(bundle['recent'][0]['label'], '身体活动')
            self.assertTrue(bundle['recent'][0]['ts'] >= bundle['recent'][-1]['ts'])
            self.assertTrue(bundle['today_counts'])
            self.assertTrue(all(c['count'] > 0 and c['label'] for c in bundle['today_counts']))
            self.assertEqual(len(bundle['reports']), 7)

            clip = service.event_clip('d0de000000000001')
            self.assertEqual(len(clip['frames']), 12)
            self.assertEqual(clip['duration_ms'], 12650)
            self.assertEqual(clip['frames'][0]['offset'], -4800)
            self.assertEqual(clip['level_name'], '重点提醒')
            self.assertIsNone(clip['ai'])
            self.assertTrue(base64.b64decode(clip['frames'][0]['jpeg']).startswith(b'\xff\xd8'))

            with self.assertRaises(ValueError):
                service.event_clip('../x')
            with self.assertRaises(DeviceError) as ctx:
                service.event_clip('0000000000000000')
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('not_found', 404))

            # second read is served from the session cache
            device.clip = lambda cid: (_ for _ in ()).throw(AssertionError('cached'))
            again = service.event_clip('d0de000000000001')
            self.assertEqual(len(again['frames']), 12)
        finally:
            service.stop()

    def test_demo_review_flow(self):
        device = DemoDevice()
        self.addCleanup(device.close)
        service = Service(device=device, demo=True)
        service.ai_change('settings', {'provider': 'mock'})
        try:
            service.poll_once()
            cid = 'd0de000000000001'
            self.assertEqual(service.clip_review(cid), {'status': 'none'})
            started = service.clip_review(cid, start=True)
            self.assertIn(started['status'], ('pending', 'done'))
            deadline = time.time() + 5
            while True:
                res = service.clip_review(cid)
                if res['status'] == 'done' or time.time() > deadline:
                    break
                time.sleep(0.02)
            self.assertEqual(res['status'], 'done')
            result = res['result']
            self.assertTrue(result['demo'])
            self.assertEqual(len(result['notes']), 6)
            self.assertEqual(len(result['offsets']), 6)
            self.assertEqual(result['face'], {'status': 'candidate', 'states': ['V', 'V', 'B', 'B', 'U', 'V'], 'focus': 2})
            self.assertEqual(result['highlight'], 2)
            self.assertTrue(result['summary'])
            self.assertEqual(service.clip_review(cid, start=True)['status'], 'done')
            self.assertEqual(service.clip_review(cid), dict(status='done', result=result))
            self.assertEqual(service.event_clip(cid)['ai'], 'candidate')
            self.assertEqual(service.event_center()['clips']['items'][0]['ai'], 'candidate')

            # a second clip with a different reason gets its own result
            service.clip_review('d0de000000000002', start=True)
            deadline = time.time() + 5
            while True:
                res2 = service.clip_review('d0de000000000002')
                if res2['status'] == 'done' or time.time() > deadline:
                    break
                time.sleep(0.02)
            self.assertEqual(res2['status'], 'done')
            self.assertEqual(res2['result']['face']['status'], 'visible')
        finally:
            service.stop()

    def test_review_analyst_busy_and_cleaning(self):
        gate = threading.Event()
        entered = threading.Event()

        def analyst(cid, raw):
            self.assertEqual(cid, 'aaaaaaaaaaaaaaaa')
            entered.set()
            gate.wait(3)
            return dict(notes=['a' * 300, 'b'], offsets=[-1000, 0], summary='s' * 900, highlight=9,
                        face=dict(status='weird', states=['X', 'B', 'B'], focus=5), demo=True)

        device = FakeDevice()
        device.clip_data['aaaaaaaaaaaaaaaa'] = make_clip('aaaaaaaaaaaaaaaa', offsets=(-1000, 0))
        device.clip_data['bbbbbbbbbbbbbbbb'] = make_clip('bbbbbbbbbbbbbbbb', offsets=(-1000, 0))
        service = Service(device=device, analyst=analyst)
        try:
            service.poll_once()
            self.assertEqual(service.clip_review('aaaaaaaaaaaaaaaa', start=True)['status'], 'pending')
            self.assertTrue(entered.wait(2))
            busy = service.clip_review('bbbbbbbbbbbbbbbb', start=True)
            self.assertEqual(busy['status'], 'busy')
            self.assertIn('另一段录像', busy['message'])
            self.assertEqual(service.clip_review('aaaaaaaaaaaaaaaa', start=True)['status'], 'pending')
            self.assertEqual(service.clip_review('aaaaaaaaaaaaaaaa')['status'], 'pending')
            gate.set()
            deadline = time.time() + 3
            while service.clip_review('aaaaaaaaaaaaaaaa')['status'] != 'done' and time.time() < deadline:
                time.sleep(0.02)
            res = service.clip_review('aaaaaaaaaaaaaaaa')
            self.assertEqual(res['status'], 'done')
            out = res['result']
            self.assertEqual(len(out['notes'][0]), 240)
            self.assertEqual(len(out['summary']), 800)
            self.assertIsNone(out['highlight'])
            self.assertEqual(out['face'], dict(status='incomplete', states=['E', 'B'], focus=None))
            self.assertTrue(out['demo'])
            self.assertEqual(service.event_clip('aaaaaaaaaaaaaaaa')['ai'], 'incomplete')

            clean = Service._clean_review
            self.assertEqual(clean(None), {'error': '本机模型返回了无法识别的结果，请稍后重试。'})
            self.assertEqual(clean({'error': 'x' * 300}), {'error': 'x' * 200})
            self.assertIn('error', clean({'notes': [], 'offsets': []}))
            self.assertIn('error', clean({'notes': ['a'], 'offsets': ['x']}))
            self.assertIn('error', clean({'notes': ['a'], 'offsets': [1, 2]}))
            ok = clean({'notes': ['a', 'b'], 'offsets': [0, 1000], 'face': {'status': 'candidate', 'states': ['B'], 'focus': 1}})
            self.assertEqual(ok['face'], {'status': 'candidate', 'states': ['B', 'E'], 'focus': 1})
            self.assertIsNone(ok['highlight'])
            self.assertNotIn('demo', ok)
        finally:
            service.stop()

    def test_review_error_and_eviction(self):
        def broken(cid, raw):
            if cid == '0000000000000000':
                raise RuntimeError('boom')
            return dict(notes=['ok'], offsets=[0], face=dict(status='visible', states=['V'], focus=None))

        device = FakeDevice()
        ids = [f'{i:016x}' for i in range(21)]
        for cid in ids:
            device.clip_data[cid] = make_clip(cid, offsets=(0, 1000))
        service = Service(device=device, analyst=broken)
        try:
            service.poll_once()
            first_id = ids[0]
            self.assertEqual(service.clip_review(first_id, start=True)['status'], 'pending')
            deadline = time.time() + 3
            while service.clip_review(first_id)['status'] != 'done' and time.time() < deadline:
                time.sleep(0.02)
            res = service.clip_review(first_id)
            self.assertEqual(res['status'], 'done')
            self.assertIn('error', res['result'])
            self.assertEqual(service.event_clip(first_id)['ai'], 'error')

            for cid in ids[1:]:
                service.clip_review(cid, start=True)
                guard = time.time() + 3
                while service.clip_review(cid)['status'] != 'done' and time.time() < guard:
                    time.sleep(0.01)
                self.assertEqual(service.clip_review(cid)['status'], 'done')
            self.assertEqual(len(service._review_results), 20)
            self.assertNotIn(first_id, service._review_results)
            self.assertEqual(service._review_pending, set())
            self.assertIsNone(service._review_running)
        finally:
            service.stop()

        offline = Service(device=FakeDevice(online=False))
        try:
            offline.poll_once()
            with self.assertRaises(DeviceError) as ctx:
                offline.clip_review('aaaaaaaaaaaaaaaa', start=True)
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('offline', 503))
            with self.assertRaises(DeviceError) as ctx:
                offline.event_center()
            self.assertEqual(ctx.exception.code, 'offline')
        finally:
            offline.stop()


class TestServiceQaDiary(unittest.TestCase):
    def setUp(self):
        self.today = today_str()
        self.t0 = day_bounds(self.today)[0]
        self.fake = FakeDevice()
        self.service = Service(device=self.fake)
        self.service.poll_once()

    def tearDown(self):
        self.service.stop()

    def configure_clips(self, fake=None):
        fake = fake or self.fake
        fake.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
            {'id': 'aaaaaaaaaaaaaaaa', 'ts': self.t0 + 10 * 3600, 'why': ['hidden', 'near'],
             'first': -2000, 'last': 1000, 'count': 4},
            {'id': 'bbbbbbbbbbbbbbbb', 'ts': self.t0 + 11 * 3600, 'why': ['roll'],
             'first': -1000, 'last': 1000, 'count': 2},
            {'id': 'cccccccccccccccc', 'ts': self.t0 - 60, 'why': ['body'],
             'first': -1000, 'last': 0, 'count': 1},
        ]}

    def test_ask_flow(self):
        res = self.service.ask('  今天动了多少次？  ')
        self.assertEqual(res['q'], '今天动了多少次？')
        self.assertEqual(res['answer'], '今日记录到活动段 4 段、扭头 0 次、挥手 0 次、踢腿 0 次。')
        self.assertEqual(res['source'], '今日统计')
        self.assertEqual(res['engine'], '本地规则')
        self.assertIsNone(res['clip'])
        self.assertFalse(res['demo'])
        self.assertIsInstance(res['ts'], int)
        self.assertEqual(self.fake.ask_payloads, [{'q': '今天动了多少次？'}])

        res = self.service.ask('最近为什么提醒？', 'abcdef0123456789')
        self.assertEqual(self.fake.ask_payloads[-1], {'q': '最近为什么提醒？', 'id': 'abcdef0123456789'})
        self.assertIsNone(res['clip'])
        # an empty clip id is ignored rather than sent
        self.service.ask('现在有几段录像？', '')
        self.assertEqual(self.fake.ask_payloads[-1], {'q': '现在有几段录像？'})

        calls = len(self.fake.ask_payloads)
        for bad_id in ('../x', 'ABCDEF0123456789', 'abcdef01234567890', 123):
            with self.subTest(bad_id=bad_id):
                with self.assertRaises(DeviceError) as ctx:
                    self.service.ask('最近为什么提醒？', bad_id)
                self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        self.assertEqual(len(self.fake.ask_payloads), calls)

    def test_ask_validation_errors_and_cleaning(self):
        for bad in (None, 123, '', '   ', '\n\t', '字' * 121):
            with self.subTest(bad=str(bad)[:12]):
                with self.assertRaises(DeviceError) as ctx:
                    self.service.ask(bad)
                self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        self.assertEqual(self.fake.ask_payloads, [])
        # 120 compact characters (whitespace ignored) is accepted
        long_ok = '问' * 120
        self.service.ask('  ' + long_ok + ' ')
        self.assertEqual(self.fake.ask_payloads[-1], {'q': long_ok})

        self.fake.ask_error = DeviceError('invalid', 'bad question', 400)
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('宝宝睡得好吗？')
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        self.assertIn('换一种问法', ctx.exception.message)

        self.fake.ask_error = DeviceError('offline', '相机离线', 503)
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('今天动了多少次？')
        self.assertEqual(ctx.exception.code, 'offline')
        self.fake.ask_error = None

        self.fake.ask_result = {'answer': '   '}
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('今天动了多少次？')
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('device', 502))
        self.assertIn('没有返回可用的回答', ctx.exception.message)

        self.fake.ask_result = 'oops'
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('今天动了多少次？')
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('device', 502))

        self.fake.ask_result = {'answer': '  ' + '答' * 2000, 'source': 's' * 400,
                                'engine': '', 'clip': 'bad-clip'}
        res = self.service.ask('今天动了多少次？')
        self.assertEqual(len(res['answer']), 1200)
        self.assertEqual(len(res['source']), 240)
        self.assertEqual(res['engine'], '本地规则')
        self.assertIsNone(res['clip'])

        self.fake.ask_result = {'answer': '好', 'engine': 'x' * 80, 'clip': 'a' * 16 + 'extra'}
        res = self.service.ask('今天动了多少次？')
        self.assertEqual(len(res['engine']), 40)
        self.assertIsNone(res['clip'])
        self.fake.ask_result = {'answer': '好', 'clip': '0123456789abcdef'}
        self.assertEqual(self.service.ask('最近哪段录像？')['clip'], '0123456789abcdef')

    def test_ask_device_gate_and_offline(self):
        class Bare:
            version = '0.3.2'

        self.service.device = Bare()
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('今天动了多少次？')
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('device', 502))
        self.assertIn('不支持问答', ctx.exception.message)

        old_fake = FakeDevice(version='0.3.1')
        old = Service(device=old_fake)
        try:
            old.poll_once()
            with self.assertRaises(DeviceError) as ctx:
                old.ask('今天动了多少次？')
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('upgrade', 409))
            self.assertIn('0.3.1', ctx.exception.message)
            self.assertIn('0.3.2', ctx.exception.message)
            self.assertEqual(old_fake.ask_payloads, [])
        finally:
            old.stop()

        self.service.device = self.fake
        self.fake.online = False
        self.service.poll_once()
        with self.assertRaises(DeviceError) as ctx:
            self.service.ask('今天动了多少次？')
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('offline', 503))

    def test_diary_day_flow(self):
        self.configure_clips()
        self.fake.care_items = [
            {'id': 8, 'ts': self.t0 + 3600, 'kind': 'pee', 'data': {'amt': 'mid'}, 'note': ''}]
        self.fake.state_data['recent'] = [[self.t0 + 9 * 3600, 'handR'], [self.t0 - 120, 'body']]
        self.service.poll_once()
        day = self.service.diary_day()
        self.assertEqual(day['date'], self.today)
        self.assertEqual(day['today'], self.today)
        self.assertFalse(day['demo'])
        self.assertFalse(day['empty'])
        self.assertTrue(day['care_supported'])
        self.assertEqual(day['baby'], '宝宝')
        self.assertEqual(day['care_hint'], '')
        self.assertIsNone(day['clips_error'])
        self.assertIsInstance(day['generated_at'], int)
        self.assertEqual(len(day['care']['records']), 1)
        self.assertEqual(day['care']['records'][0]['detail'], '小便 · 中量')
        self.assertEqual([c['id'] for c in day['clips']], ['aaaaaaaaaaaaaaaa', 'bbbbbbbbbbbbbbbb'])
        self.assertEqual(day['clips'][0]['labels'], ['鼻眼点位丢失', '持续手近脸'])
        self.assertEqual([r['label'] for r in day['recent_events']], ['右手活动'])
        self.assertEqual(day['activity']['stats'], [{'kind': 'body', 'label': '身体活动', 'count': 4}])
        self.assertEqual(day['excerpts'], [])
        self.assertEqual(len(day['narrative']), 3)
        self.assertEqual(day['disclaimer'], diary.DISCLAIMER)

        day2 = self.service.diary_day(self.today)
        self.assertEqual(day2['date'], self.today)

    def test_diary_day_validation_edges_and_offline(self):
        d = date.fromisoformat(self.today)
        for bad in ('2026-13-40', 'not-a-date', '2026-02-30', (d + timedelta(days=1)).isoformat(),
                    (d - timedelta(days=370)).isoformat(), 123):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.service.diary_day(bad)
        self.fake.care_items = []
        self.configure_clips()
        old_day = self.service.diary_day((d - timedelta(days=20)).isoformat())
        self.assertEqual(old_day['date'], (d - timedelta(days=20)).isoformat())
        self.assertTrue(old_day['empty'])
        self.assertIsNone(old_day['activity'])
        self.assertEqual(old_day['clips'], [])
        self.assertEqual(len(old_day['narrative']), 3)
        edge = self.service.diary_day((d - timedelta(days=369)).isoformat())
        self.assertEqual(edge['date'], (d - timedelta(days=369)).isoformat())

        self.fake.clips_error = DeviceError('device', '相机返回录像列表失败。', 502)
        day = self.service.diary_day()
        self.assertEqual(day['clips_error'], '相机返回录像列表失败。')
        self.assertEqual(day['clips'], [])
        self.assertIn('相机上没有这一天仍保留的录像片段', day['narrative'][2])
        self.fake.clips_error = None

        self.fake.online = False
        self.service.poll_once()
        with self.assertRaises(DeviceError) as ctx:
            self.service.diary_day()
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('offline', 503))

    def test_diary_old_firmware_and_care_failure(self):
        old_fake = FakeDevice(version='0.3.1')
        old = Service(device=old_fake)
        try:
            old.poll_once()
            day = old.diary_day()
            self.assertFalse(day['care_supported'])
            self.assertEqual(day['care']['records'], [])
            self.assertEqual(len(day['narrative']), 2)
            self.assertIn('0.3.1', day['care_hint'])
            self.assertIsNotNone(day['activity'])
            self.assertNotIn('照护', day['narrative'][0])
        finally:
            old.stop()

        self.fake.care_items = []
        self.fake.ensure_care = lambda: (_ for _ in ()).throw(
            DeviceError('device', '照护服务异常。', 502))
        with self.assertRaises(DeviceError) as ctx:
            self.service.diary_day()
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('device', 502))

    def test_session_excerpts_in_diary_and_export(self):
        self.configure_clips()
        self.fake.care_items = []
        self.service.poll_once()
        day = self.service.diary_day()
        self.assertEqual(day['excerpts'], [])

        self.service._store_review('aaaaaaaaaaaaaaaa', {
            'notes': ['要点一', '要点二', '要点三', '要点四'],
            'face': {'status': 'candidate'}, 'demo': True})
        self.service._store_review('bbbbbbbbbbbbbbbb', {'error': '本机模型不可用'})
        day = self.service.diary_day()
        self.assertEqual(len(day['excerpts']), 1)
        ex = day['excerpts'][0]
        self.assertEqual(ex['id'], 'aaaaaaaaaaaaaaaa')
        self.assertEqual(ex['face_status'], 'candidate')
        self.assertTrue(ex['demo'])
        self.assertEqual(ex['notes'], ['要点一', '要点二', '要点三'])
        self.assertIn('本次会话已对其中 1 段做了解读', day['narrative'][2])

        name, mime, data = self.service.export_file('diary', self.today, self.today)
        self.assertEqual(name, f'babymind-diary-{self.today.replace("-", "")}-{self.today.replace("-", "")}.md')
        self.assertEqual(mime, 'text/markdown; charset=utf-8')
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        text = data.decode('utf-8-sig')
        self.assertIn('### 片段解读摘录与来源', text)
        self.assertIn('- 10:00 片段 aaaaaaaaaaaaaaaa（演示模拟）：', text)
        self.assertIn('  - 要点三', text)
        self.assertNotIn('要点四', text)
        self.assertIn('> ' + diary.DISCLAIMER, text)

    def test_diary_export_ranges_and_old_device(self):
        self.configure_clips()
        self.fake.care_items = [
            {'id': 1, 'ts': self.t0 + 2 * 3600, 'kind': 'feed',
             'data': {'mode': 'breast', 'side': 'left', 'minutes': 20}, 'note': '睡前'}]
        self.fake.state_data['recent'] = [[self.t0 + 9 * 3600, 'handR']]
        self.service.poll_once()
        compact = self.today.replace('-', '')
        name, mime, data = self.service.export_file('diary', self.today, self.today)
        self.assertEqual(name, f'babymind-diary-{compact}-{compact}.md')
        self.assertEqual(mime, 'text/markdown; charset=utf-8')
        self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
        text = data.decode('utf-8-sig')
        self.assertTrue(text.startswith(f'# {self.today} '))
        self.assertIn(' · 成长日记\n', text)
        self.assertIn('宝宝：宝宝', text)
        self.assertIn('数据来源：松果 CAM 设备端，由电脑端按需汇总，不在电脑保存', text)
        self.assertIn('- 02:00 亲喂 · 左侧 · 备注：睡前 · 20 分钟', text)
        self.assertEqual(text.count('备注：'), 1)
        self.assertIn('- 事件计数：身体活动 4。', text)
        self.assertNotIn('演示模式', text)

        d = date.fromisoformat(self.today)
        earlier = (d - timedelta(days=1)).isoformat()
        name, _, data = self.service.export_file('diary', earlier, self.today)
        self.assertEqual(name, f'babymind-diary-{earlier.replace("-", "")}-{compact}.md')
        text = data.decode('utf-8-sig')
        self.assertTrue(text.startswith(f'# 成长日记（{earlier} 至 {self.today}）\n'))
        self.assertIn(f'## {earlier} ', text)
        self.assertIn(f'## {self.today} ', text)
        self.assertEqual(text.count('\n## '), 2)
        self.assertIn('- 暂无照护记录。', text)

        over = (d - timedelta(days=31)).isoformat()
        with self.assertRaises(DeviceError) as ctx:
            self.service.export_file('diary', over, self.today)
        self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
        self.assertIn('31 天', ctx.exception.message)
        name, _, data = self.service.export_file('diary', (d - timedelta(days=30)).isoformat(), self.today)
        self.assertEqual(data.decode('utf-8-sig').count('\n## '), 31)

        old_fake = FakeDevice(version='0.3.1')
        old = Service(device=old_fake)
        try:
            old.poll_once()
            name, mime, data = old.export_file('diary', self.today, self.today)
            self.assertEqual(name, f'babymind-diary-{compact}-{compact}.md')
            self.assertEqual(mime, 'text/markdown; charset=utf-8')
            text = data.decode('utf-8-sig')
            self.assertIn('- 相机固件不支持照护记录（需要 0.3.2 及以上），本日未包含照护数据。', text)
            self.assertIn('- 事件计数：身体活动 4。', text)
        finally:
            old.stop()

    def test_demo_diary_and_export(self):
        device = DemoDevice()
        self.addCleanup(device.close)
        service = Service(device=device, demo=True)
        try:
            service.poll_once()
            day = service.diary_day()
            self.assertTrue(day['demo'])
            self.assertFalse(day['empty'])
            self.assertEqual(len(day['care']['records']), 16)
            self.assertGreaterEqual(len(day['clips']), 1)
            self.assertIsNotNone(day['activity'])
            self.assertEqual(day['baby'], '宝宝')
            self.assertIn('这一天共记录 16 条照护记录', day['narrative'][0])

            cid = day['clips'][0]['id']
            service._store_review(cid, {
                'notes': ['本机演示摘录一', '本机演示摘录二'], 'face': {'status': 'visible'}, 'demo': True})
            day = service.diary_day()
            self.assertEqual(len(day['excerpts']), 1)
            self.assertEqual(day['excerpts'][0]['id'], cid)
            self.assertEqual(day['excerpts'][0]['face_status'], 'visible')

            compact = self.today.replace('-', '')
            name, mime, data = service.export_file('diary', self.today, self.today)
            self.assertEqual(name, f'babymind-diary-{compact}-{compact}.md')
            self.assertEqual(mime, 'text/markdown; charset=utf-8')
            self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
            text = data.decode('utf-8-sig')
            self.assertIn('> 演示模式：本文档由合成模拟数据生成，不含真实照护记录或真实画面。', text)
            self.assertIn('> 演示模式：以下内容来自合成模拟数据，不是真实记录。', text)
            self.assertIn('这一天共记录 16 条照护记录', text)
            self.assertIn('### 片段解读摘录与来源', text)
            self.assertIn('本机演示摘录一', text)
            self.assertIn('（演示模拟）', text)
            self.assertIn('## ' + self.today, text)
        finally:
            service.stop()


class TestServiceExports(unittest.TestCase):
    def setUp(self):
        self.today = today_str()
        self.d = date.fromisoformat(self.today)
        self.t0 = day_bounds(self.today)[0]

    def build(self, version='0.3.2'):
        fake = FakeDevice(version=version)
        service = Service(device=fake)
        service.poll_once()
        return fake, service

    def add_care(self, fake):
        t0 = self.t0
        fake.care_items = [
            {'id': 1, 'ts': t0 + 2 * 3600, 'kind': 'feed', 'data': {'mode': 'breast', 'side': 'left', 'minutes': 23}, 'note': '睡前'},
            {'id': 2, 'ts': t0 + 3 * 3600, 'kind': 'feed', 'data': {'mode': 'bottle', 'type': 'formula', 'ml': 120, 'spit': True}, 'note': ''},
            {'id': 3, 'ts': t0 + 4 * 3600, 'kind': 'pee', 'data': {'amt': 'high'}, 'note': ''},
            {'id': 4, 'ts': t0 + 5 * 3600, 'kind': 'poop', 'data': {'amt': 'mid', 'color': 'yellow', 'stool': 'paste'}, 'note': ''},
            {'id': 5, 'ts': t0 + 6 * 3600, 'kind': 'sleep', 'data': {'place': 'crib', 'ongoing': True}, 'note': ''},
            {'id': 6, 'ts': t0 + 7 * 3600, 'kind': 'sleep', 'data': {'place': 'bed', 'minutes': 45}, 'note': ''},
            {'id': 7, 'ts': t0 + 8 * 3600, 'kind': 'temp', 'data': {'celsius': 37.2, 'method': 'ear'}, 'note': '复测'},
            {'id': 8, 'ts': t0 + 9 * 3600, 'kind': 'growth', 'data': {'weight_kg': 6.35, 'height_cm': 62.5}, 'note': ''},
            {'id': 9, 'ts': t0 + 10 * 3600, 'kind': 'med', 'data': {'name': '维生素D', 'dose': '1滴'}, 'note': ''},
        ]

    def test_care_csv_six_columns(self):
        fake, service = self.build()
        try:
            self.add_care(fake)
            compact = self.today.replace('-', '')
            name, mime, data = service.export_file('care', self.today, self.today)
            self.assertEqual(name, f'babymind-care-{compact}-{compact}.csv')
            self.assertEqual(mime, 'text/csv; charset=utf-8')
            self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
            rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
            self.assertEqual(rows[0], ['日期', '时间', '类型', '详情', '时长(分)', '奶量(ml)'])
            self.assertEqual(len(rows), 10)
            self.assertEqual(rows[1], [self.today, '02:00', '喂奶', '亲喂 · 左侧 · 备注：睡前', '23', '0'])
            by_time = {r[1]: r for r in rows[1:]}
            self.assertEqual(by_time['08:00'], [self.today, '08:00', '其他', '体温 37.2℃ · 耳温 · 备注：复测', '0', '0'])
            self.assertEqual(by_time['09:00'], [self.today, '09:00', '其他', '生长 · 体重 6.35 kg · 身长 62.5 cm', '0', '0'])
            self.assertEqual(by_time['06:00'][2:], ['睡眠', '睡眠 · 正在睡 · 婴儿床', '0', '0'])
            self.assertEqual(by_time['07:00'][2:], ['睡眠', '睡眠 · 大床', '45', '0'])
            self.assertEqual(by_time['05:00'][2:], ['大便', '大便 · 黄色 · 糊状 · 中量', '0', '0'])
            self.assertEqual(by_time['04:00'][2:], ['小便', '小便 · 量大', '0', '0'])
            self.assertEqual(by_time['03:00'][2:], ['喂奶', '瓶喂 · 配方奶 · 吐奶', '0', '120'])
            self.assertEqual(by_time['10:00'][2:], ['其他', '用药 · 维生素D · 1滴', '0', '0'])
        finally:
            service.stop()

    def test_events_csv_and_clip_zip(self):
        fake, service = self.build()
        try:
            in_ts, out_ts = self.t0 + 11 * 3600, self.t0 - 60
            fake.state_data['recent'] = [[in_ts, 'handR'], [in_ts + 60, 'roll'], [out_ts, 'body'], ['bad', 'x']]
            fake.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
                {'id': 'aaaaaaaaaaaaaaaa', 'ts': self.t0 + 12 * 3600, 'why': ['hidden', 'near'], 'first': -2000, 'last': 1000, 'count': 4},
                {'id': 'cccccccccccccccc', 'ts': self.t0 + 13 * 3600, 'why': ['roll'], 'first': -1000, 'last': 1000, 'count': 3},
                {'id': 'bbbbbbbbbbbbbbbb', 'ts': out_ts, 'why': ['roll'], 'first': -1000, 'last': 0, 'count': 2},
            ]}
            fake.clip_data['aaaaaaaaaaaaaaaa'] = make_clip('aaaaaaaaaaaaaaaa', ts=self.t0 + 12 * 3600,
                                                           why=('hidden', 'near'), offsets=(-2000, -1000, 0, 1000))
            service.poll_once()

            compact = self.today.replace('-', '')
            name, mime, data = service.export_file('events', self.today, self.today)
            self.assertEqual(name, f'babymind-events-{compact}-{compact}.csv')
            self.assertEqual(mime, 'text/csv; charset=utf-8')
            rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
            self.assertEqual(rows[0], ['日期', '时间', '来源', '级别', '类型', '说明', '录像ID'])
            self.assertEqual(len(rows), 5)
            self.assertEqual({r[2] for r in rows[1:]}, {'设备事件', '录像片段'})
            clip_row = next(r for r in rows[1:] if r[2] == '录像片段' and r[6] == 'aaaaaaaaaaaaaaaa')
            self.assertEqual(clip_row[3], '重点提醒')
            self.assertEqual(clip_row[4], '鼻眼点位丢失、持续手近脸')
            self.assertEqual(clip_row[5], '触发原因：鼻眼点位丢失、持续手近脸；时长 3.0 秒，共 4 帧')
            self.assertEqual(len([r for r in rows[1:] if r[2] == '录像片段']), 2)

            name, mime, data = service.export_file('clips', self.today, self.today)
            self.assertEqual(name, f'babymind-clips-{compact}-{compact}.zip')
            self.assertEqual(mime, 'application/zip')
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                self.assertIn('clips/aaaaaaaaaaaaaaaa/meta.json', names)
                self.assertIn('clips/aaaaaaaaaaaaaaaa/frames/frame-001.jpg', names)
                self.assertIn('clips/aaaaaaaaaaaaaaaa/frames/frame-004.jpg', names)
                self.assertIn('clips/aaaaaaaaaaaaaaaa/frames.csv', names)
                self.assertIn('clips.csv', names)
                self.assertIn('说明.txt', names)
                self.assertNotIn('clips/cccccccccccccccc/meta.json', names)
                self.assertNotIn('clips/bbbbbbbbbbbbbbbb/meta.json', names)
                meta = json.loads(zf.read('clips/aaaaaaaaaaaaaaaa/meta.json').decode('utf-8'))
                self.assertEqual(meta['id'], 'aaaaaaaaaaaaaaaa')
                self.assertEqual(meta['count'], 4)
                self.assertEqual(meta['duration_ms'], 3000)
                self.assertEqual(meta['labels'], ['鼻眼点位丢失', '持续手近脸'])
                self.assertEqual(meta['level_name'], '重点提醒')
                self.assertEqual(zf.read('clips/aaaaaaaaaaaaaaaa/frames/frame-001.jpg'), b'\xff\xd8fake\xff\xd9')
                frames_csv = list(csv.reader(io.StringIO(zf.read('clips/aaaaaaaaaaaaaaaa/frames.csv').decode('utf-8-sig'))))
                self.assertEqual(frames_csv[0], ['帧序号', '偏移毫秒', '相对触发点秒', '文件名'])
                self.assertEqual(frames_csv[1], ['1', '-2000', '-2.00', 'frame-001.jpg'])
                note = zf.read('说明.txt').decode('utf-8')
                self.assertIn('导出片段：1 段', note)
                self.assertIn('以下片段在导出时已不可读取', note)
                self.assertIn('cccccccccccccccc', note)
                self.assertNotIn('bbbbbbbbbbbbbbbb', note)
                listing = list(csv.reader(io.StringIO(zf.read('clips.csv').decode('utf-8-sig'))))
                self.assertEqual(listing[0], ['时间', '片段编号', '提醒级别', '触发原因', '时长(秒)', '帧数'])
                self.assertEqual(len(listing), 2)
        finally:
            service.stop()

    def test_clip_zip_all_missing_and_empty_range(self):
        fake, service = self.build()
        try:
            fake.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
                {'id': 'aaaaaaaaaaaaaaaa', 'ts': self.t0 + 12 * 3600, 'why': ['roll'], 'first': -1000, 'last': 1000, 'count': 2}]}
            with self.assertRaises(DeviceError) as ctx:
                service.export_file('clips', self.today, self.today)
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('export', 500))

            fake.clips_data = {'enabled': False, 'pending': 0, 'error': '', 'items': []}
            with self.assertRaises(DeviceError) as ctx:
                service.export_file('clips', self.today, self.today)
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('empty', 404))
        finally:
            service.stop()

    def test_summary_pdf_context(self):
        fake, service = self.build()
        try:
            fake.summary_days = [dict(date=self.today, feed_cnt=5, breast_min=41, bottle_ml=230, pee=4, poop=2,
                                      sleep_min=120, temp={'celsius': 36.7, 'ts': self.t0 + 8 * 3600},
                                      growth={'weight_kg': 6.35, 'height_cm': 62.5, 'ts': self.t0 + 9 * 3600}, med=2)]
            fake.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
                {'id': 'aaaaaaaaaaaaaaaa', 'ts': self.t0 + 12 * 3600, 'why': ['hidden', 'near'], 'first': -2000, 'last': 1000, 'count': 4}]}
            service.poll_once()
            captured = {}

            def fake_pdf(html_text, timeout=45):
                captured['html'] = html_text
                return b'%PDF-1.4\n' + b'0' * 600

            compact = self.today.replace('-', '')
            with patch('host_app.export.html_to_pdf', side_effect=fake_pdf):
                name, mime, data = service.export_file('summary', self.today, self.today)
            self.assertEqual(name, f'babymind-summary-{compact}-{compact}.pdf')
            self.assertEqual(mime, 'application/pdf')
            self.assertTrue(data.startswith(b'%PDF'))
            html_text = captured['html']
            self.assertIn('宝宝 · 看护摘要', html_text)
            self.assertIn('照护概览', html_text)
            self.assertIn('5 次', html_text)
            self.assertIn('36.7℃', html_text)
            self.assertIn('6.35 kg / 62.5 cm', html_text)
            self.assertIn('鼻眼点位丢失、持续手近脸', html_text)
            self.assertIn('重点提醒', html_text)
            self.assertNotIn('演示模式：本摘要使用合成模拟数据', html_text)
        finally:
            service.stop()

    def test_range_validation_offline_and_old_device(self):
        fake, service = self.build()
        try:
            with self.assertRaises(ValueError):
                service.export_file('zip', self.today, self.today)
            compact = self.today.replace('-', '')
            fake.care_items = []
            name, _, _ = service.export_file('care', '', '')
            self.assertEqual(name, f'babymind-care-{compact}-{compact}.csv')

            yesterday = (self.d - timedelta(days=1)).isoformat()
            tomorrow = (self.d + timedelta(days=1)).isoformat()
            too_old = (self.d - timedelta(days=366)).isoformat()
            edge = (self.d - timedelta(days=365)).isoformat()
            for date_from, date_to in [
                (self.today, yesterday), (self.today, tomorrow), (too_old, self.today),
                ('2026/01/01', self.today), ('2026-02-30', self.today), (123, self.today),
                (self.today, 123),
            ]:
                with self.subTest(date_from=date_from, date_to=date_to):
                    with self.assertRaises(DeviceError) as ctx:
                        service.export_file('care', date_from, date_to)
                    self.assertEqual((ctx.exception.code, ctx.exception.status), ('invalid', 400))
            # 366 days inclusive is accepted
            name, _, _ = service.export_file('care', edge, self.today)
            self.assertEqual(name, f'babymind-care-{edge.replace("-", "")}-{compact}.csv')

            fake.online = False
            service.poll_once()
            with self.assertRaises(DeviceError) as ctx:
                service.export_file('care', self.today, self.today)
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('offline', 503))
        finally:
            service.stop()

        old_fake, old = self.build(version='0.3.1')
        try:
            old_fake.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': []}
            for kind in ('care', 'summary'):
                with self.assertRaises(DeviceError) as ctx:
                    old.export_file(kind, self.today, self.today)
                self.assertEqual((ctx.exception.code, ctx.exception.status), ('upgrade', 409))
                self.assertIn('0.3.2', ctx.exception.message)
            name, mime, data = old.export_file('events', self.today, self.today)
            self.assertTrue(name.startswith('babymind-events-'))
            self.assertTrue(data.startswith(b'\xef\xbb\xbf'))
            with self.assertRaises(DeviceError) as ctx:
                old.export_file('clips', self.today, self.today)
            self.assertEqual(ctx.exception.code, 'empty')
        finally:
            old.stop()

    def test_summary_days_chunks_month_windows(self):
        calls = []

        class Stub:
            def care_summary(self, end, days=1):
                calls.append(days)
                end_day = date.fromisoformat(today_str(end))
                return {'days': [{'date': (end_day - timedelta(days=i)).isoformat()} for i in range(days)]}

        d2 = self.d
        days = Service._summary_days(Stub(), (d2 - timedelta(days=39)).isoformat(), d2.isoformat())
        self.assertEqual(calls, [31, 9])
        self.assertEqual(len(days), 40)
        self.assertEqual(days[0]['date'], (d2 - timedelta(days=39)).isoformat())
        self.assertEqual(days[-1]['date'], d2.isoformat())
        self.assertEqual(days, sorted(days, key=lambda x: x['date']))

    def test_export_helpers_escape_and_edge_cases(self):
        from host_app import export as ex
        html_text = ex.summary_html(dict(date_from='2026-01-01', date_to='2026-01-02', generated_at=self.t0,
                                         baby={'name': '<b>宝</b>', 'sex': 'girl', 'birthday': '<x>'},
                                         days=[], reports=[], clips=[], recent_event_count=0, demo=True))
        self.assertIn('&lt;b&gt;宝&lt;/b&gt;', html_text)
        self.assertNotIn('<b>宝</b>', html_text)
        self.assertIn('演示模式：本摘要使用合成模拟数据', html_text)
        self.assertIn('所选范围内没有照护记录', html_text)
        self.assertIn('所选范围与设备近 7 天看护统计无交集', html_text)
        self.assertEqual(ex.care_detail({'kind': 'weird', 'data': {}}), ('其他', 'weird', 0, 0))
        self.assertEqual(ex.care_detail({'kind': 'sleep', 'data': {'place': 'crib', 'minutes': -5}}),
                         ('睡眠', '睡眠 · 婴儿床', 0, 0))
        with self.assertRaises(ex.ExportError):
            ex.clips_zip([{'id': 'aaaaaaaaaaaaaaaa'}], lambda cid: (_ for _ in ()).throw(ValueError('x')),
                         '2026-01-01', '2026-01-01')
        with patch('host_app.export.browser_candidates', return_value=[]):
            with self.assertRaises(ex.ExportError) as ctx:
                ex.html_to_pdf('<p>x</p>')
            self.assertIn('Chrome 或 Edge', str(ctx.exception))


class FakeMono:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class TestServiceCacheConsistency(unittest.TestCase):
    def setUp(self):
        self.clock = FakeMono()
        self.cid = 'aaaaaaaaaaaaaaaa'
        self.today = today_str()
        self.t0 = day_bounds(self.today)[0]

    def build_device(self):
        device = FakeDevice()
        device.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
            {'id': self.cid, 'ts': self.t0 + 3600, 'why': ['body'], 'first': -1000, 'last': 0, 'count': 1}]}
        device.clip_data[self.cid] = make_clip(self.cid, ts=self.t0 + 3600, offsets=(-1000, 0))
        return device

    def test_inflight_clip_invalid_on_reconnect_or_removal(self):
        for cause in ('reconnect', 'removed', 'missing'):
            with self.subTest(cause=cause):
                device = self.build_device()
                service = Service(device=device)
                service.poll_once()
                original = device.clip

                def stale(cid):
                    data = original(cid)
                    if cause == 'reconnect':
                        service._reset_device_caches()
                    elif cause == 'removed':
                        service._sync_clip_state([])
                    else:
                        device.clip = original
                        device.clip_data.clear()
                        with self.assertRaises(DeviceError):
                            service.event_clip(cid)
                    return data

                device.clip = stale
                with self.assertRaises(DeviceError) as ctx:
                    service.event_clip(self.cid)
                self.assertIn(ctx.exception.code, ('stale', 'not_found'))
                self.assertNotIn(self.cid, service._clip_cache)

    def test_inflight_review_cannot_return_after_deletion_or_reconnect(self):
        for cause in ('removed', 'missing', 'reconnect'):
            with self.subTest(cause=cause):
                device = self.build_device()
                entered, release = threading.Event(), threading.Event()

                def delayed(cid, raw):
                    entered.set()
                    release.wait(3)
                    return {'notes': ['old'], 'offsets': [0]}

                service = Service(device=device, analyst=delayed)
                service.poll_once()
                service.clip_review(self.cid, start=True)
                try:
                    self.assertTrue(entered.wait(3))
                    if cause == 'removed':
                        service._sync_clip_state([])
                    elif cause == 'missing':
                        device.clip_data.clear()
                        with self.assertRaises(DeviceError):
                            service.event_clip(self.cid)
                    else:
                        service._reset_device_caches()
                    self.assertEqual(service.clip_review(self.cid)['status'], 'none')
                finally:
                    release.set()
                    deadline = time.monotonic() + 3
                    while service._review_running is not None and time.monotonic() < deadline:
                        time.sleep(0.01)
                self.assertNotIn(self.cid, service._review_results)
                self.assertIsNone(service._review_running)

    def test_old_listing_cannot_replace_newer_deletion(self):
        device = self.build_device()
        service = Service(device=device)
        service.poll_once()
        original = device.clips

        def stale_listing():
            data = original()
            device.clips = original
            device.clips_data['items'] = []
            service.event_center()
            return data

        device.clips = stale_listing
        self.assertEqual(service.event_center()['clips']['items'], [])
        self.assertEqual(service.overview()['clips']['items'], [])

    def test_failed_review_can_retry_immediately_and_offline_clears_cache(self):
        device = self.build_device()
        service = Service(device=device, analyst=lambda cid, raw: {'notes': ['new'], 'offsets': [0]})
        service.poll_once()
        service.event_clip(self.cid)
        service._store_review(self.cid, {'error': 'retry'})
        self.assertEqual(service.clip_review(self.cid, start=True)['status'], 'pending')
        deadline = time.monotonic() + 2
        while service.clip_review(self.cid)['status'] == 'pending' and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(service.clip_review(self.cid)['result']['notes'], ['new'])
        device.online = False
        service.poll_once()
        self.assertEqual(service.clip_review(self.cid)['status'], 'none')
        self.assertIsNone(service.overview()['clips'])
        self.assertFalse(service._clip_cache)

    def test_care_read_rejects_wait_timeout_and_repeated_conflicts(self):
        device = self.build_device()
        service = Service(device=device)
        service.poll_once()
        service._care_writes = 1
        with patch.object(service._care_cond, 'wait_for', return_value=False), \
                patch.object(device, 'care_records') as read:
            with self.assertRaises(DeviceError) as ctx:
                service.care_day()
            self.assertEqual(ctx.exception.code, 'busy')
            read.assert_not_called()
        service._care_writes = 0

        def conflict(start, end):
            service._care_gen += 1
            return {'items': []}

        device.care_records = conflict
        with self.assertRaises(DeviceError) as ctx:
            service.care_day()
        self.assertEqual(ctx.exception.code, 'busy')
        self.assertFalse(service._care_cache)

    def test_care_actions_bound_to_connected_device(self):
        device = self.build_device()
        service = Service(device=device)
        service.poll_once()
        with patch.object(device, 'ensure_care', side_effect=service._reset_device_caches), \
                patch.object(device, 'care_post') as post:
            with self.assertRaises(DeviceError):
                service.care_action({'op': 'select', 'id': 1})
            post.assert_not_called()

    def test_clip_and_review_access_refresh_recency_but_not_ttl(self):
        device = self.build_device()
        service = Service(device=device, monotonic=self.clock)
        service.poll_once()
        ids = [f'{i:016x}' for i in range(21)]
        for cid in ids[:4]:
            device.clip_data[cid] = make_clip(cid)
            service.event_clip(cid)
        service.event_clip(ids[0])
        service.event_clip(self.cid)
        self.assertIn(ids[0], service._clip_cache)
        self.assertNotIn(ids[1], service._clip_cache)
        for cid in ids[:20]:
            service._store_review(cid, {'notes': ['test']})
        service.clip_review(ids[0])
        service._store_review(ids[-1], {'notes': ['test']})
        self.assertIn(ids[0], service._review_results)
        self.assertNotIn(ids[1], service._review_results)
        self.clock.advance(REVIEW_CACHE_TTL)
        self.assertEqual(service.clip_review(ids[0])['status'], 'none')

    def test_clip_cache_ttl_and_not_found_invalidation(self):
        device = self.build_device()
        calls = []
        original = device.clip

        def tracked(cid):
            calls.append(cid)
            return original(cid)

        device.clip = tracked
        clock = self.clock
        service = Service(device=device, monotonic=clock)
        try:
            service.poll_once()
            first = service.event_clip(self.cid)
            self.assertEqual(len(first['frames']), 2)
            self.assertEqual(len(calls), 1)
            self.assertEqual(service.event_clip(self.cid)['id'], self.cid)
            self.assertEqual(len(calls), 1)
            clock.advance(CLIP_CACHE_TTL - 1)
            service.event_clip(self.cid)
            self.assertEqual(len(calls), 1)
            clock.advance(2)
            service.event_clip(self.cid)
            self.assertEqual(len(calls), 2)

            service._store_review(self.cid, {'notes': ['x'], 'offsets': [0],
                                             'face': {'status': 'visible', 'states': ['V'], 'focus': None}})
            clock.advance(CLIP_CACHE_TTL + 1)
            device.clip_data.pop(self.cid)
            with self.assertRaises(DeviceError) as ctx:
                service.event_clip(self.cid)
            self.assertEqual((ctx.exception.code, ctx.exception.status), ('not_found', 404))
            self.assertNotIn(self.cid, service._clip_cache)
            self.assertNotIn(self.cid, service._review_results)
            self.assertNotIn(self.cid, service._review_expires)
            self.assertEqual(service.clip_review(self.cid), {'status': 'none'})
        finally:
            service.stop()

    def test_review_cache_ttl_and_listing_pruning(self):
        device = self.build_device()
        calls = []

        def analyst(cid, raw):
            calls.append(cid)
            return dict(notes=['要点'], offsets=[-500],
                        face={'status': 'visible', 'states': ['V'], 'focus': 0})

        clock = self.clock
        service = Service(device=device, monotonic=clock, analyst=analyst)
        try:
            service.poll_once()
            self.assertEqual(service.clip_review(self.cid, start=True)['status'], 'pending')
            deadline = time.time() + 3
            while service.clip_review(self.cid)['status'] != 'done' and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(service.clip_review(self.cid)['status'], 'done')
            self.assertEqual(len(calls), 1)
            self.assertEqual(service.event_clip(self.cid)['ai'], 'visible')
            self.assertEqual(service.clip_review(self.cid, start=True)['status'], 'done')
            self.assertEqual(len(calls), 1)

            clock.advance(REVIEW_CACHE_TTL + 1)
            self.assertEqual(service.clip_review(self.cid), {'status': 'none'})
            self.assertNotIn(self.cid, service._review_results)
            self.assertIsNone(service.event_clip(self.cid)['ai'])
            self.assertEqual(service.clip_review(self.cid, start=True)['status'], 'pending')
            deadline = time.time() + 3
            while service.clip_review(self.cid)['status'] != 'done' and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(calls), 2)
            self.assertEqual(service.event_clip(self.cid)['ai'], 'visible')

            device.clips_data['items'] = []
            bundle = service.event_center()
            self.assertEqual(bundle['clips']['items'], [])
            self.assertNotIn(self.cid, service._clip_cache)
            self.assertNotIn(self.cid, service._review_results)
            self.assertNotIn(self.cid, service._review_expires)
            self.assertIsNone(service.event_clip(self.cid)['ai'])
            self.assertEqual(service.clip_review(self.cid), {'status': 'none'})
        finally:
            service.stop()

    def test_device_reset_invalidates_caches(self):
        device = self.build_device()
        service = Service(connector=lambda: device, monotonic=self.clock)
        try:
            service.poll_once()
            service.event_clip(self.cid)
            service._store_review(self.cid, {'notes': ['x'], 'offsets': [0],
                                             'face': {'status': 'visible', 'states': ['V'], 'focus': None}})
            old_epoch = service._device_epoch
            service.device = None
            service._connect_fail_at = -1e9
            service.poll_once()
            self.assertGreater(service._device_epoch, old_epoch)
            self.assertEqual(service._clip_cache, {})
            self.assertEqual(service._review_results, {})
            self.assertEqual(service._review_expires, {})
            self.assertEqual(service._care_cache, {})
            self.assertFalse(service._care_dirty)
        finally:
            service.stop()

    def test_care_read_does_not_cache_stale_result_across_write(self):
        device = FakeDevice()
        device.care_items = [{'id': 1, 'ts': self.t0 + 60, 'kind': 'pee',
                              'data': {'amt': 'mid'}, 'note': ''}]
        service = Service(device=device, monotonic=self.clock)
        entered, release = threading.Event(), threading.Event()
        original = device.care_records
        calls = []

        def slow_records(start, end, baby=None):
            calls.append((start, end))
            if len(calls) == 1:
                snapshot = [dict(r) for r in device.care_items]
                entered.set()
                self.assertTrue(release.wait(3))
                return {'items': snapshot}
            return original(start, end, baby)

        def post(payload):
            device.ensure_care()
            record = dict(payload.get('record') or {}, id=len(device.care_items) + 1)
            device.care_items.append(record)
            return {'item': record}

        device.care_records = slow_records
        device.care_post = post
        try:
            service.poll_once()
            out = {}

            def reader():
                out['bundle'] = service.care_day()

            thread = threading.Thread(target=reader)
            thread.start()
            self.assertTrue(entered.wait(3))
            service.care_action({'op': 'add', 'record': {
                'ts': self.t0 + 120, 'kind': 'pee', 'data': {'amt': 'high'}, 'note': ''}})
            release.set()
            thread.join(4)
            self.assertFalse(thread.is_alive())
            self.assertEqual([r['id'] for r in out['bundle']['records']], [1, 2])
            self.assertEqual(len(calls), 2)
            again = service.care_day()
            self.assertEqual([r['id'] for r in again['records']], [1, 2])
            self.assertEqual(len(calls), 2)
        finally:
            service.stop()

    def test_care_read_waits_for_inflight_write(self):
        device = FakeDevice()
        service = Service(device=device, monotonic=self.clock)
        entered, release = threading.Event(), threading.Event()

        def post(payload):
            device.ensure_care()
            entered.set()
            self.assertTrue(release.wait(3))
            record = dict(payload.get('record') or {}, id=9)
            device.care_items.append(record)
            return {'item': record}

        device.care_post = post
        try:
            service.poll_once()
            writer = threading.Thread(target=service.care_action, args=(
                {'op': 'add', 'record': {'ts': self.t0 + 30, 'kind': 'pee',
                                         'data': {'amt': 'mid'}, 'note': ''}},))
            writer.start()
            self.assertTrue(entered.wait(3))
            out = {}
            done = threading.Event()

            def reader():
                out['bundle'] = service.care_day()
                done.set()

            thread = threading.Thread(target=reader)
            thread.start()
            self.assertFalse(done.wait(0.15))
            release.set()
            writer.join(4)
            thread.join(4)
            self.assertFalse(thread.is_alive())
            self.assertEqual([r['id'] for r in out['bundle']['records']], [9])
        finally:
            service.stop()

    def test_poll_discards_stale_care_snapshot_during_write(self):
        device = FakeDevice()
        service = Service(device=device, monotonic=self.clock)
        entered, release = threading.Event(), threading.Event()
        summary_calls = []

        def summary(end, days=1):
            device.ensure_care()
            summary_calls.append(1)
            if len(summary_calls) == 2:
                entered.set()
                self.assertTrue(release.wait(3))
                return {'days': [{'date': self.today, 'feed_cnt': 99}], 'last_feed': None}
            return {'days': [{'date': self.today, 'feed_cnt': len(device.care_items)}], 'last_feed': None}

        def post(payload):
            device.ensure_care()
            record = dict(payload.get('record') or {}, id=1)
            device.care_items.append(record)
            return {'item': record}

        device.care_summary = summary
        device.care_post = post
        try:
            service.poll_once()
            self.assertEqual(service.overview()['care_today']['summary']['feed_cnt'], 0)
            with service._lock:
                service._care_dirty = True
            poller = threading.Thread(target=service.poll_once)
            poller.start()
            self.assertTrue(entered.wait(3))
            service.care_action({'op': 'add', 'record': {
                'ts': self.t0 + 90, 'kind': 'pee', 'data': {'amt': 'mid'}, 'note': ''}})
            release.set()
            poller.join(4)
            self.assertFalse(poller.is_alive())
            self.assertEqual(service.overview()['care_today']['summary']['feed_cnt'], 0)
            self.assertTrue(service._care_dirty)
            service.poll_once()
            self.assertEqual(service.overview()['care_today']['summary']['feed_cnt'], 1)
            self.assertFalse(service._care_dirty)
        finally:
            service.stop()

    def test_concurrent_care_writes_are_serialized(self):
        device = FakeDevice()
        service = Service(device=device, monotonic=self.clock)
        state = {'active': 0, 'max': 0}
        guard = threading.Lock()

        def post(payload):
            device.ensure_care()
            with guard:
                state['active'] += 1
                state['max'] = max(state['max'], state['active'])
            time.sleep(0.08)
            with guard:
                state['active'] -= 1
            record = dict(payload.get('record') or {}, id=len(device.care_items) + 1)
            device.care_items.append(record)
            return {'item': record}

        device.care_post = post
        try:
            service.poll_once()
            results = []

            def writer(i):
                results.append(service.care_action({'op': 'add', 'record': {
                    'ts': self.t0 + i, 'kind': 'pee', 'data': {'amt': 'mid'}, 'note': ''}}))

            threads = [threading.Thread(target=writer, args=(i,)) for i in (10, 20)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(4)
            for thread in threads:
                self.assertFalse(thread.is_alive())
            self.assertEqual(state['max'], 1)
            self.assertEqual(len(results), 2)
            self.assertTrue(all(r.get('ok') for r in results))
            bundle = service.care_day()
            self.assertEqual(len(bundle['records']), 2)
        finally:
            service.stop()


class TestServer(unittest.TestCase):
    demo = True

    def setUp(self):
        self.device = DemoDevice() if self.demo else FakeDevice(version='0.3.1')
        self.service = Service(device=self.device, demo=self.demo)
        if self.demo:
            self.service.ai_change('settings', {'provider': 'mock'})
        self.service.poll_once()
        self.server = HostServer(self.service, 0)
        self.server.start()

    def tearDown(self):
        self.server.close()

    def test_static_and_auth(self):
        status, headers, body = call(self.server, 'GET', '/')
        self.assertEqual(status, 200)
        self.assertIn("default-src 'none'", headers['content-security-policy'])
        self.assertIn("script-src 'self'", headers['content-security-policy'])
        self.assertNotIn('unsafe-inline', headers['content-security-policy'])
        self.assertEqual(headers['x-frame-options'], 'DENY')
        text = body.decode('utf-8')
        self.assertIn('看护台', text)
        self.assertIn('/app.js', text)
        self.assertIn('/nursery.js', text)
        self.assertIn('/care.js', text)
        self.assertIn('/events.js', text)
        self.assertIn('/ai.js', text)
        self.assertIn('/ai.css', text)
        self.assertIn('/export.js', text)
        self.assertIn('/diary.js', text)
        self.assertIn('/qa.js', text)
        self.assertIn('data-route="/events"', text)
        self.assertIn('data-route="/ai"', text)
        self.assertIn('data-route="/export"', text)
        self.assertIn('data-route="/diary"', text)
        self.assertIn('data-route="/qa"', text)
        self.assertIn('成长日记', text)
        self.assertIn('问答', text)
        self.assertIn('AI 与隐私', text)
        self.assertIn('id="themeSel"', text)
        self.assertIn('value="auto"', text)
        self.assertIn('value="day"', text)
        self.assertIn('value="night"', text)
        self.assertIn('夜览', text)
        self.assertNotIn('后续接入', text)
        self.assertNotIn('（后续）', text)

        for path, mime in (('/style.css', 'text/css'), ('/app.js', 'text/javascript'), ('/nursery.js', 'text/javascript'),
                           ('/care.js', 'text/javascript'), ('/events.js', 'text/javascript'), ('/export.js', 'text/javascript'),
                           ('/ai.js', 'text/javascript'), ('/ai.css', 'text/css'),
                           ('/diary.js', 'text/javascript'), ('/qa.js', 'text/javascript')):
            status, headers, _ = call(self.server, 'GET', path)
            self.assertEqual(status, 200, path)
            self.assertTrue(headers['content-type'].startswith(mime), path)
            self.assertEqual(headers['cache-control'], 'no-store')
        css_text = call(self.server, 'GET', '/style.css')[2].decode('utf-8')
        self.assertIn('html[data-theme="night"]', css_text)
        self.assertIn('prefers-color-scheme', call(self.server, 'GET', '/app.js')[2].decode('utf-8'))
        app_text = call(self.server, 'GET', '/app.js')[2].decode('utf-8')
        self.assertIn('bm_host_theme', app_text)
        self.assertIn('matchMedia', app_text)

        status, _, body = call(self.server, 'GET', '/api/overview')
        self.assertEqual(status, 403)
        self.assertEqual(json_body(body)['error'], 'forbidden')

        status, _, body = call(self.server, 'GET', '/api/overview', token='0' * 48)
        self.assertEqual(status, 403)

        status, _, body = call(self.server, 'GET', '/api/overview', token=self.server.token, host='evil.example')
        self.assertEqual(status, 403)

        status, _, body = call(self.server, 'GET', '/api/nope', token=self.server.token)
        self.assertEqual(status, 404)
        self.assertEqual(json_body(body)['error'], 'not_found')

        status, _, _ = call(self.server, 'GET', '/../host_app/server.py')
        self.assertEqual(status, 404)

    def test_preview_endpoint(self):
        self.assertEqual(call(self.server, 'GET', '/api/pose')[0], 403)
        status, _, body = call(self.server, 'GET', '/api/pose', token=self.server.token)
        self.assertEqual(status, 200)
        self.assertNotIn('image', json_body(body))
        if self.demo:
            self.assertEqual(len(json_body(body)['points']),17)
        self.assertEqual(call(self.server, 'GET', '/api/frame')[0], 403)
        status, headers, body = call(self.server, 'GET', '/api/frame', token=self.server.token)
        self.assertEqual(status, 200)
        frame = json_body(body)
        self.assertTrue(frame['image'].startswith('data:image/jpeg;base64,'))
        self.assertNotIn('recent', frame)
        if self.demo:
            self.assertEqual(len(frame['poses'][0]), 34)
            self.assertEqual(len(self.service.overview()['recent_clips']), 3)

    def test_demo_overview_and_care_flow(self):
        token = self.server.token
        status, _, body = call(self.server, 'GET', '/api/overview?live=1', token=token)
        self.assertEqual(status, 200)
        ov = json_body(body)
        self.assertEqual(ov['mode'], 'demo')
        self.assertTrue(ov['online'])
        self.assertTrue(ov['care_supported'])
        self.assertEqual(ov['care_today']['summary']['feed_cnt'], 5)
        self.assertEqual(len(ov['reports']), 7)
        self.assertTrue(ov['state']['inside'])

        status, _, body = call(self.server, 'GET', '/api/care', token=token)
        self.assertEqual(status, 200)
        care = json_body(body)
        self.assertEqual(care['date'], today_str())
        self.assertEqual(len(care['records']), 16)
        self.assertEqual(care['summary']['feed_cnt'], 5)

        now = int(time.time())
        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={
            'op': 'add', 'record': {'ts': now - 20, 'kind': 'pee', 'data': {'amt': 'high'}, 'note': '换尿布'}})
        self.assertEqual(status, 200)
        added = json_body(body)
        self.assertTrue(added['ok'])
        rid = added['item']['id']
        self.assertEqual(added['item']['kind'], 'pee')
        self.assertEqual(care['profiles']['active'], 1)

        status, _, body = call(self.server, 'GET', '/api/care?date=' + today_str(), token=token)
        care = json_body(body)
        self.assertEqual(len(care['records']), 17)
        self.assertEqual(care['summary']['pee'], 4)

        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={
            'op': 'update', 'id': rid, 'record': {'ts': now - 20, 'kind': 'temp', 'data': {'celsius': 37.1, 'method': 'ear'}, 'note': ''}})
        self.assertEqual(status, 200)
        care = json_body(call(self.server, 'GET', '/api/care', token=token)[2])
        self.assertEqual(care['summary']['pee'], 3)
        self.assertEqual(care['summary']['temp']['celsius'], 37.1)
        self.assertEqual(len([r for r in care['records'] if r['kind'] == 'temp']), 2)

        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={'op': 'delete', 'id': rid})
        self.assertEqual(status, 200)
        self.assertTrue(json_body(body)['ok'])
        care = json_body(call(self.server, 'GET', '/api/care', token=token)[2])
        self.assertEqual(len(care['records']), 16)

        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={
            'op': 'add', 'record': {'ts': now - 20, 'kind': 'nope', 'data': {}}})
        self.assertEqual(status, 400)
        self.assertEqual(json_body(body)['error'], 'invalid')
        self.assertIn('不符合要求', json_body(body)['message'])

        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={'op': 'zap'})
        self.assertEqual(status, 400)
        status, _, body = call(self.server, 'POST', '/api/care', token=token, raw=b'{bad')
        self.assertEqual(status, 400)
        status, _, body = call(self.server, 'POST', '/api/care', token=token, raw=b'')
        self.assertEqual(status, 400)
        status, _, body = call(self.server, 'POST', '/api/care', token=token, raw=b'{"op":"add","note":"' + b'x' * 4200 + b'"}')
        self.assertEqual(status, 400)
        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={'op': 'delete', 'id': 999999})
        self.assertEqual(status, 404)
        self.assertEqual(json_body(body)['error'], 'not_found')
        status, _, body = call(self.server, 'POST', '/api/care', token='0' * 48, data={'op': 'delete', 'id': 1})
        self.assertEqual(status, 403)

        status, _, body = call(self.server, 'GET', '/api/care?date=2026-13-40', token=token)
        self.assertEqual(status, 400)
        future = (date.fromisoformat(today_str()) + timedelta(days=1)).isoformat()
        status, _, body = call(self.server, 'GET', '/api/care?date=' + future, token=token)
        self.assertEqual(status, 400)
        old = (date.fromisoformat(today_str()) - timedelta(days=370)).isoformat()
        status, _, body = call(self.server, 'GET', '/api/care?date=' + old, token=token)
        self.assertEqual(status, 400)

    def test_events_center_api(self):
        token = self.server.token
        status, _, body = call(self.server, 'GET', '/api/events', token=token)
        self.assertEqual(status, 200)
        data = json_body(body)
        self.assertEqual(data['mode'], 'demo')
        self.assertTrue(data['demo'])
        self.assertTrue(data['online'])
        self.assertEqual(len(data['clips']['items']), 10)
        self.assertTrue(data['clips']['enabled'])
        self.assertEqual(len(data['recent']), 48)
        self.assertTrue(data['today_counts'])
        self.assertEqual(len(data['reports']), 7)
        top = data['clips']['items'][0]
        self.assertEqual(top['id'], 'd0de000000000001')
        self.assertEqual(top['level_name'], '重点提醒')
        self.assertIsNone(top['ai'])

        status, _, body = call(self.server, 'GET', '/api/events/clip?id=d0de000000000001', token=token)
        self.assertEqual(status, 200)
        clip = json_body(body)
        self.assertEqual(len(clip['frames']), 12)
        self.assertEqual(clip['duration_ms'], 12650)
        self.assertEqual(clip['frames'][-1]['offset'], 7850)
        self.assertTrue(clip['frames'][0]['jpeg'])

        for bad in ('', 'zzz', '../x', '0' * 16):
            with self.subTest(clip=bad):
                status, _, body = call(self.server, 'GET', '/api/events/clip?id=' + bad, token=token)
                self.assertEqual(status, 400 if len(bad) != 16 else 404)
                self.assertEqual(json_body(body)['error'], 'invalid' if len(bad) != 16 else 'not_found')

        status, _, body = call(self.server, 'GET', '/api/events/review?id=d0de000000000001', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(json_body(body), {'status': 'none'})

        status, _, body = call(self.server, 'POST', '/api/events/review', token=token, data={'id': 'd0de000000000001'})
        self.assertEqual(status, 200)
        self.assertIn(json_body(body)['status'], ('pending', 'done'))
        deadline = time.time() + 5
        while True:
            status, _, body = call(self.server, 'GET', '/api/events/review?id=d0de000000000001', token=token)
            self.assertEqual(status, 200)
            review = json_body(body)
            if review['status'] == 'done' or time.time() > deadline:
                break
            time.sleep(0.05)
        self.assertEqual(review['status'], 'done')
        result = review['result']
        self.assertTrue(result['demo'])
        self.assertEqual(result['face']['status'], 'candidate')
        self.assertEqual(result['face']['states'], ['V', 'V', 'B', 'B', 'U', 'V'])
        self.assertEqual(len(result['notes']), 6)

        data = json_body(call(self.server, 'GET', '/api/events', token=token)[2])
        self.assertEqual(data['clips']['items'][0]['ai'], 'candidate')

        status, _, body = call(self.server, 'POST', '/api/events/review', token=token, data={'id': 'bad'})
        self.assertEqual(status, 400)
        self.assertEqual(json_body(body)['error'], 'invalid')
        for raw in (b'{bad', b'', b'[]', b'{"id":"' + b'x' * 600 + b'"}'):
            status, _, _ = call(self.server, 'POST', '/api/events/review', token=token, raw=raw)
            self.assertEqual(status, 400)
        status, _, _ = call(self.server, 'GET', '/api/events?x=1', token='0' * 48)
        self.assertEqual(status, 403)
        status, _, _ = call(self.server, 'POST', '/api/events/review', token='0' * 48, data={'id': 'd0de000000000001'})
        self.assertEqual(status, 403)

    def test_diary_and_qa_api(self):
        token = self.server.token
        today = today_str()
        status, _, body = call(self.server, 'GET', '/api/diary', token=token)
        self.assertEqual(status, 200)
        day = json_body(body)
        self.assertEqual(day['date'], today)
        self.assertEqual(day['today'], today)
        self.assertTrue(day['demo'])
        self.assertTrue(day['care_supported'])
        self.assertFalse(day['empty'])
        self.assertEqual(len(day['care']['records']), 16)
        self.assertGreaterEqual(len(day['clips']), 1)
        self.assertIsNotNone(day['activity'])
        self.assertEqual(len(day['narrative']), 3)
        self.assertEqual(day['baby'], '宝宝')
        self.assertEqual(day['excerpts'], [])
        self.assertEqual(day['disclaimer'], diary.DISCLAIMER)
        self.assertIsNone(day['clips_error'])

        status, _, body = call(self.server, 'GET', '/api/diary?date=' + today, token=token)
        self.assertEqual(status, 200)
        self.assertEqual(json_body(body)['date'], today)
        earlier = (date.fromisoformat(today) - timedelta(days=20)).isoformat()
        status, _, body = call(self.server, 'GET', '/api/diary?date=' + earlier, token=token)
        self.assertEqual(status, 200)
        self.assertTrue(json_body(body)['empty'])
        for bad in ('2026-13-40', 'x', (date.fromisoformat(today) + timedelta(days=1)).isoformat()):
            with self.subTest(bad=bad):
                status, _, body = call(self.server, 'GET', '/api/diary?date=' + bad, token=token)
                self.assertEqual(status, 400)
                self.assertEqual(json_body(body)['error'], 'invalid')
        status, _, _ = call(self.server, 'GET', '/api/diary')
        self.assertEqual(status, 403)

        status, _, body = call(self.server, 'POST', '/api/ask', token=token, data={'q': '今天动了多少次？'})
        self.assertEqual(status, 200)
        ans = json_body(body)
        self.assertEqual(ans['q'], '今天动了多少次？')
        self.assertIn('活动段', ans['answer'])
        self.assertTrue(ans['engine'])
        self.assertTrue(ans['source'])
        self.assertTrue(ans['demo'])
        self.assertIsInstance(ans['ts'], int)
        self.assertIn('clip', ans)

        status, _, body = call(self.server, 'POST', '/api/ask', token=token, data={'q': '宝宝睡得好吗？'})
        self.assertEqual(status, 200)
        refusal = json_body(body)
        self.assertTrue(refusal['answer'])
        self.assertNotIn('error', refusal)

        for payload in ({'q': ''}, {'q': '   '}, {'q': '问' * 121}, {}, {'q': 123}):
            with self.subTest(payload=payload):
                status, _, body = call(self.server, 'POST', '/api/ask', token=token, data=payload)
                self.assertEqual(status, 400)
                self.assertEqual(json_body(body)['error'], 'invalid')
        for raw in (b'{bad', b'', b'[]', b'{"q":"' + b'x' * 1200 + b'"}'):
            status, _, _ = call(self.server, 'POST', '/api/ask', token=token, raw=raw)
            self.assertEqual(status, 400)
        status, _, _ = call(self.server, 'GET', '/api/ask', token=token)
        self.assertEqual(status, 404)
        status, _, _ = call(self.server, 'POST', '/api/ask', token='0' * 48, data={'q': '今天动了多少次？'})
        self.assertEqual(status, 403)

        compact = today.replace('-', '')
        status, headers, body = call(self.server, 'GET', f'/api/export?kind=diary&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'text/markdown; charset=utf-8')
        self.assertEqual(headers['content-disposition'],
                         f'attachment; filename="babymind-diary-{compact}-{compact}.md"')
        self.assertEqual(headers['cache-control'], 'no-store')
        self.assertTrue(body.startswith(b'\xef\xbb\xbf'))
        text = body.decode('utf-8-sig')
        self.assertIn(f'# {today} ', text)
        self.assertIn('成长日记', text)
        self.assertIn('演示模式：本文档由合成模拟数据生成', text)
        self.assertIn('这一天共记录 16 条照护记录', text)
        over = (date.fromisoformat(today) - timedelta(days=31)).isoformat()
        status, _, body = call(self.server, 'GET', f'/api/export?kind=diary&from={over}&to={today}', token=token)
        self.assertEqual(status, 400)
        self.assertEqual(json_body(body)['error'], 'invalid')
        self.assertIn('31 天', json_body(body)['message'])
        status, _, _ = call(self.server, 'GET', f'/api/export?kind=diary&from={today}&to={today}', token='0' * 48)
        self.assertEqual(status, 403)

    def test_export_api(self):
        token = self.server.token
        today = today_str()
        compact = today.replace('-', '')
        status, headers, body = call(self.server, 'GET', f'/api/export?kind=care&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'text/csv; charset=utf-8')
        self.assertEqual(headers['content-disposition'], f'attachment; filename="babymind-care-{compact}-{compact}.csv"')
        self.assertEqual(headers['cache-control'], 'no-store')
        self.assertTrue(body.startswith(b'\xef\xbb\xbf'))
        rows = list(csv.reader(io.StringIO(body.decode('utf-8-sig'))))
        self.assertEqual(rows[0], ['日期', '时间', '类型', '详情', '时长(分)', '奶量(ml)'])
        self.assertEqual(len(rows), 17)

        status, headers, body = call(self.server, 'GET', f'/api/export?kind=events&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-disposition'], f'attachment; filename="babymind-events-{compact}-{compact}.csv"')
        rows = list(csv.reader(io.StringIO(body.decode('utf-8-sig'))))
        self.assertEqual(rows[0], ['日期', '时间', '来源', '级别', '类型', '说明', '录像ID'])
        self.assertGreater(len(rows), 1)
        self.assertIn('录像片段', {r[2] for r in rows[1:]})

        start = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        status, headers, body = call(self.server, 'GET', f'/api/export?kind=clips&from={start}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'application/zip')
        self.assertEqual(headers['content-disposition'],
                         f'attachment; filename="babymind-clips-{start.replace("-", "")}-{compact}.zip"')
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            names = set(zf.namelist())
            self.assertIn('clips/d0de000000000001/meta.json', names)
            self.assertIn('clips/d0de000000000001/frames/frame-001.jpg', names)
            self.assertIn('clips.csv', names)
            self.assertIn('说明.txt', names)
            self.assertIn('演示模式：本包内为合成模拟画面', zf.read('说明.txt').decode('utf-8'))

        with patch('host_app.export.html_to_pdf', return_value=b'%PDF-1.4\n' + b'0' * 600):
            status, headers, body = call(self.server, 'GET', f'/api/export?kind=summary&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'application/pdf')
        self.assertEqual(headers['content-disposition'],
                         f'attachment; filename="babymind-summary-{compact}-{compact}.pdf"')
        self.assertTrue(body.startswith(b'%PDF'))

        status, _, body = call(self.server, 'GET', '/api/export?kind=zip', token=token)
        self.assertEqual(status, 400)
        self.assertEqual(json_body(body)['error'], 'invalid')
        status, _, body = call(self.server, 'GET', f'/api/export?kind=care&from={today}&to=2026-01-01', token=token)
        self.assertEqual(status, 400)
        status, _, body = call(self.server, 'GET', f'/api/export?kind=care&from={today}&to={today}', token='0' * 48)
        self.assertEqual(status, 403)
        status, _, _ = call(self.server, 'POST', f'/api/export?kind=care&from={today}&to={today}', token=token)
        self.assertEqual(status, 404)

    @unittest.skipUnless(CHROME.exists(), 'Chrome not available for DOM smoke test')
    def test_browser_pages_render_demo(self):
        def dump(url):
            with tempfile.TemporaryDirectory() as profile:
                return subprocess.check_output([
                    str(CHROME), '--headless=new', '--disable-gpu', '--disable-background-networking',
                    '--no-first-run', '--user-data-dir=' + profile, '--virtual-time-budget=4500',
                    '--dump-dom', url], stderr=subprocess.DEVNULL, timeout=45).decode('utf-8', 'replace')

        html = dump(self.server.url + '#/nursery')
        self.assertIn('演示 · 宝宝在画面中', html)
        self.assertIn('今日照护', html)
        self.assertIn('演示模式 · 模拟数据', html)
        self.assertNotIn('连接中…', html.split('id="connPill"')[1][:120])
        self.assertIn('class="tile k-feed"', html)
        self.assertIn('近 7 天看护', html)
        self.assertIn('已记录', html)

        html = dump(self.server.url + '#/care')
        self.assertIn('快速记录', html)
        self.assertIn('这一天的记录', html)
        self.assertIn('class="rec k-feed"', html)
        self.assertIn('演示模式 · 模拟数据', html)
        self.assertIn('最近喂奶', html)
        self.assertNotIn('正在读取记录…', html)
        self.assertIn('class="tile k-sleep"', html)

        html = dump(self.server.url + '#/events?clip=d0de000000000001')
        self.assertIn('事件中心', html)
        self.assertIn('录像片段', html)
        self.assertIn('相机点位提醒', html)
        self.assertIn('片段解读 · AI 复核', html)
        self.assertIn('今日活动记录', html)
        self.assertIn('最近设备事件', html)
        self.assertIn('演示模式 · 模拟数据', html)
        self.assertIn('演示模拟解读（非真实推理）', html)
        self.assertIn('演示模拟只展示预设结果', html)
        self.assertNotIn('口鼻复核：', html)
        self.assertIn('片段编号', html)
        self.assertIn('d0de000000000001', html)
        self.assertIn('frame-thumb trigger', html)
        self.assertIn('第 5/12 帧', html)
        self.assertIn('clip-item level-2', html)

        html = dump(self.server.url + '#/ai')
        self.assertIn('选择解读方式', html)
        self.assertIn('云端已关闭', html)
        self.assertIn('用模拟片段熟悉解读流程', html)
        self.assertIn('非真实推理', html)
        self.assertIn('允许发送哪些内容', html)

        html = dump(self.server.url + '#/export')
        self.assertIn('导出范围', html)
        self.assertIn('照护记录 CSV', html)
        self.assertIn('事件与提醒 CSV', html)
        self.assertIn('录像抽帧 ZIP', html)
        self.assertIn('看护摘要 PDF', html)
        self.assertIn('下载 CSV', html)
        self.assertIn('下载 ZIP', html)
        self.assertIn('下载 PDF', html)
        self.assertIn('演示模式 · 模拟数据', html)
        self.assertIn('近 7 天', html)
        self.assertNotIn('正在读取相机状态', html.split('id="exportNotice"')[1][:160])
        self.assertIn('成长日记 Markdown', html)
        self.assertIn('btn-diary', html)

        html = dump(self.server.url + '#/diary')
        self.assertIn('成长日记', html)
        self.assertIn('diary-grid', html)
        self.assertIn('演示模式 · 合成数据', html)
        self.assertIn('这一天共记录 16 条照护记录', html)
        self.assertIn('看护活动统计', html)
        self.assertIn('照护记录', html)
        self.assertIn('录像片段', html)
        self.assertIn('片段解读摘录', html)
        self.assertIn('diary-clip level-2', html)
        self.assertIn('宝宝：宝宝', html)
        self.assertIn('这一天还没有片段解读摘录。', html)
        self.assertNotIn('正在读取相机端记录…', html)

        earlier = (date.fromisoformat(today_str()) - timedelta(days=20)).isoformat()
        html = dump(self.server.url + '#/diary?date=' + earlier)
        self.assertIn('这一天还没有可汇总的记录', html)
        self.assertIn('去记录页补录', html)
        self.assertNotIn('diary-grid', html)

        html = dump(self.server.url + '#/qa')
        self.assertIn('问问相机记录', html)
        self.assertIn('本次对话', html)
        self.assertIn('还没有提问', html)
        self.assertIn('今天动了多少次？', html)
        self.assertIn('回答依据与边界', html)
        self.assertIn('suggest-chip', html)
        self.assertIn('设备端本地规则', html)
        self.assertIn('qa-thread', html)
        self.assertIn('0 / 120 字', html)


class TestServerOldDevice(TestServer):
    demo = False

    def test_static_and_auth(self):
        pass  # covered by the demo server

    def test_demo_overview_and_care_flow(self):
        token = self.server.token
        status, _, body = call(self.server, 'GET', '/api/overview', token=token)
        self.assertEqual(status, 200)
        ov = json_body(body)
        self.assertEqual(ov['mode'], 'device')
        self.assertTrue(ov['online'])
        self.assertEqual(ov['version'], '0.3.1')
        self.assertFalse(ov['care_supported'])
        self.assertIn('0.3.1', ov['care_hint'])
        self.assertIsNone(ov['care_today'])
        self.assertEqual(ov['state']['people'], 1)
        self.assertIsNone(ov['image'])

        status, _, body = call(self.server, 'GET', '/api/care', token=token)
        self.assertEqual(status, 409)
        err = json_body(body)
        self.assertEqual(err['error'], 'upgrade')
        self.assertIn('0.3.1', err['message'])
        self.assertIn('0.3.2', err['message'])

        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={
            'op': 'add', 'record': {'ts': int(time.time()), 'kind': 'pee', 'data': {'amt': 'mid'}}})
        self.assertEqual(status, 409)
        self.assertEqual(json_body(body)['error'], 'upgrade')

        # bad request is rejected before touching the device
        status, _, body = call(self.server, 'POST', '/api/care', token=token, data={'op': 'zap'})
        self.assertEqual(status, 400)

    def test_events_center_api(self):
        token = self.server.token
        status, _, body = call(self.server, 'GET', '/api/events', token=token)
        self.assertEqual(status, 200)
        data = json_body(body)
        self.assertEqual(data['mode'], 'device')
        self.assertTrue(data['online'])
        self.assertTrue(data['clips']['enabled'])
        self.assertEqual(data['clips']['items'], [])
        self.assertEqual(data['recent'], [])

        status, _, body = call(self.server, 'GET', '/api/events/clip?id=aaaaaaaaaaaaaaaa', token=token)
        self.assertEqual(status, 404)
        self.assertEqual(json_body(body)['error'], 'not_found')
        # starting a review on an old-device clip fails into an error result, not a crash
        status, _, body = call(self.server, 'POST', '/api/events/review', token=token, data={'id': 'aaaaaaaaaaaaaaaa'})
        self.assertEqual(status, 200)
        deadline = time.time() + 3
        while True:
            review = json_body(call(self.server, 'GET', '/api/events/review?id=aaaaaaaaaaaaaaaa', token=token)[2])
            if review['status'] == 'done' or time.time() > deadline:
                break
            time.sleep(0.02)
        self.assertEqual(review['status'], 'done')
        self.assertIn('error', review['result'])

    def test_diary_and_qa_api(self):
        token = self.server.token
        today = today_str()
        compact = today.replace('-', '')
        status, _, body = call(self.server, 'POST', '/api/ask', token=token, data={'q': '今天动了多少次？'})
        self.assertEqual(status, 409)
        err = json_body(body)
        self.assertEqual(err['error'], 'upgrade')
        self.assertIn('0.3.2', err['message'])

        status, _, body = call(self.server, 'GET', '/api/diary', token=token)
        self.assertEqual(status, 200)
        day = json_body(body)
        self.assertEqual(day['date'], today)
        self.assertFalse(day['demo'])
        self.assertFalse(day['care_supported'])
        self.assertEqual(day['care']['records'], [])
        self.assertIn('0.3.1', day['care_hint'])
        self.assertIsNotNone(day['activity'])
        self.assertEqual(day['clips'], [])
        self.assertIsNone(day['clips_error'])

        status, headers, body = call(self.server, 'GET', f'/api/export?kind=diary&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'text/markdown; charset=utf-8')
        self.assertIn(f'babymind-diary-{compact}-{compact}.md', headers['content-disposition'])
        text = body.decode('utf-8-sig')
        self.assertIn('相机固件不支持照护记录', text)
        self.assertNotIn('演示模式', text)

    def test_export_api(self):
        token = self.server.token
        today = today_str()
        status, _, body = call(self.server, 'GET', f'/api/export?kind=care&from={today}&to={today}', token=token)
        self.assertEqual(status, 409)
        self.assertEqual(json_body(body)['error'], 'upgrade')
        self.assertIn('0.3.2', json_body(body)['message'])
        status, _, body = call(self.server, 'GET', f'/api/export?kind=summary&from={today}&to={today}', token=token)
        self.assertEqual(status, 409)
        self.assertEqual(json_body(body)['error'], 'upgrade')

        status, headers, body = call(self.server, 'GET', f'/api/export?kind=events&from={today}&to={today}', token=token)
        self.assertEqual(status, 200)
        self.assertEqual(headers['content-type'], 'text/csv; charset=utf-8')
        self.assertIn(f'babymind-events-{today.replace("-", "")}-{today.replace("-", "")}.csv',
                      headers['content-disposition'])
        rows = list(csv.reader(io.StringIO(body.decode('utf-8-sig'))))
        self.assertEqual(rows[0], ['日期', '时间', '来源', '级别', '类型', '说明', '录像ID'])
        self.assertEqual(len(rows), 1)

        status, _, body = call(self.server, 'GET', f'/api/export?kind=clips&from={today}&to={today}', token=token)
        self.assertEqual(status, 404)
        self.assertEqual(json_body(body)['error'], 'empty')

    def test_browser_pages_render_demo(self):
        pass


class TestClipSearch(unittest.TestCase):
    def setUp(self):
        self.cid = '1122334455667788'
        self.today = today_str()
        self.t0 = day_bounds(self.today)[0]

    def _device(self, why=('roll',)):
        device = FakeDevice()
        device.clips_data = {'enabled': True, 'pending': 0, 'error': '', 'items': [
            {'id': self.cid, 'ts': self.t0 + 3600, 'why': list(why), 'first': -2000, 'last': 2000, 'count': 6}]}
        device.clip_data[self.cid] = make_clip(self.cid, ts=self.t0 + 3600, offsets=(-2000, -1000, 0, 1000, 1500, 2000))
        return device

    @staticmethod
    def _wait_done(service, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            st = service.search_status()
            if st.get('status') != 'pending':
                return st
            time.sleep(0.01)
        return service.search_status()

    def test_demo_search_hit_miss_and_block(self):
        device = self._device(why=('roll',))
        device.demo = True
        service = Service(device=device, demo=True)
        service.poll_once()
        st = service.search_clips('翻身')
        self.assertIn(st['status'], ('pending', 'done'))
        done = self._wait_done(service)
        self.assertEqual(done['status'], 'done')
        self.assertTrue(done['simulated'])
        self.assertEqual(done['id'], self.cid)

        service.search_clips('火星飞船')
        miss = self._wait_done(service)
        self.assertEqual(miss['status'], 'error')

        service.search_clips('宝宝健康吗')
        blocked = self._wait_done(service)
        self.assertEqual(blocked['status'], 'error')
        self.assertIn('不能判断健康', blocked['error'])

    def test_custom_searcher_hit_and_cancel(self):
        device = self._device()

        def fake_search(query, items, get, progress, stopped):
            progress(1)
            raw = get('clip/' + items[0]['id'])
            self.assertTrue(raw)
            return dict(id=items[0]['id'], frame=4, offset=1000, evidence='红色苹果玩具位于画面右侧',
                        checked=1, skipped=0, seconds=0.4)

        service = Service(device=device, searcher=fake_search)
        service.poll_once()
        service.search_clips('红色苹果')
        done = self._wait_done(service)
        self.assertEqual(done['status'], 'done')
        self.assertFalse(done['simulated'])
        self.assertEqual(done['frame'], 4)
        self.assertEqual(done['offset'], 1000)
        self.assertIn('苹果', done['evidence'])

        entered, release = threading.Event(), threading.Event()

        def slow_search(query, items, get, progress, stopped):
            entered.set()
            release.wait(3)
            return dict(id=items[0]['id'], frame=2, offset=-1000, evidence='晚到结果',
                        checked=1, skipped=0, seconds=1.0)

        service._searcher = slow_search
        service.search_clips('红色苹果')
        self.assertTrue(entered.wait(2))
        cancelled = service.cancel_search()
        self.assertEqual(cancelled['status'], 'cancelled')
        release.set()
        time.sleep(0.05)
        self.assertEqual(service.search_status()['status'], 'cancelled')

    def test_search_routes_and_auth(self):
        device = self._device(why=('near',))
        device.demo = True
        service = Service(device=device, demo=True)
        service.poll_once()
        server = HostServer(service)
        server.start()
        try:
            token = server.token
            status, _, _ = call(server, 'GET', '/api/events/search')
            self.assertEqual(status, 403)
            status, _, body = call(server, 'POST', '/api/events/search',
                                   data={'query': '   '}, token=token)
            self.assertEqual(status, 400)
            status, _, body = call(server, 'POST', '/api/events/search',
                                   data={'query': 'x', 'extra': 1}, token=token)
            self.assertEqual(status, 400)
            status, _, body = call(server, 'POST', '/api/events/search',
                                   data={'query': '手近脸'}, token=token)
            self.assertEqual(status, 200)
            done = self._wait_done(service)
            self.assertEqual(done['status'], 'done')
            status, _, body = call(server, 'POST', '/api/events/search/cancel',
                                   data={}, token=token)
            self.assertEqual(status, 200)
        finally:
            server.close()

    def test_search_and_review_mutually_exclusive(self):
        device = self._device()
        entered, release = threading.Event(), threading.Event()

        def slow_search(query, items, get, progress, stopped):
            entered.set()
            release.wait(3)
            return dict(checked=1, skipped=0, seconds=0.5, error='未找到')

        service = Service(device=device, searcher=slow_search)
        service.poll_once()
        service.search_clips('红色苹果')
        self.assertTrue(entered.wait(2))
        try:
            res = service.clip_review(self.cid, start=True)
            self.assertEqual(res['status'], 'busy')
        finally:
            service.cancel_search()
            release.set()


if __name__ == '__main__':
    unittest.main()
