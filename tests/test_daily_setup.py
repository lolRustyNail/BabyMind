"""Offline coverage of setup and handover boundaries. Never contact a camera."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from host_app.device import DeviceError, verify_camera
from host_app.demo import DemoDevice
from host_app.service import Service, day_bounds, today_str
from host_app.server import HostServer
from test_host_app import call


class TestSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, BABYMIND_CONFIG_DIR=tmp.name, BABYMIND_CAM_IP='',
                         BABYMIND_CAM_IDENTITY='', BABYMIND_CAM_MDNS='')
        env.start()
        self.addCleanup(env.stop)
        self.path = Path(tmp.name) / 'camera.json'
        self.service = Service()
        self.addCleanup(self.service.stop)
        self.data = dict(confirm=True, epoch=0, ip='10.0.0.2', expected='')

    def test_verifies_before_saving_and_retains_identity(self):
        self.assertTrue(self.service.system_status()['address']['first'])
        with patch('host_app.service.verify_camera', side_effect=DeviceError('offline', 'offline')):
            with self.assertRaises(DeviceError):
                self.service.setup_camera(self.data)
        self.assertFalse(self.path.exists())
        cam = Mock(host='10.0.0.2', version='0.3.10')
        with patch('host_app.service.verify_camera', return_value=cam) as verify:
            result = self.service.setup_camera(self.data)
            self.assertFalse(result['address']['first'])
            self.assertEqual(result['camera'], cam.version)
            self.assertEqual(json.loads(self.path.read_text()), dict(ip=cam.host, identity=cam.host))
            self.assertIs(cam, self.service.device)
            with self.assertRaises(DeviceError):
                self.service.setup_camera(self.data)
            verify.assert_called_once()
        self.service.connection.save('10.0.0.3',cam.host)
        self.assertEqual(json.loads(self.path.read_text())['identity'],cam.host)

    def test_strict_pair_and_read_only_probe(self):
        from pineacam_app.monitor import board_link
        request=Mock(side_effect=[b'{"version":"0.3.10"}', b'{}'])
        with patch.object(board_link, 'discover', return_value='10.0.0.2') as find, \
             patch.object(board_link, 'paired', return_value=(object(), 'fake')) as paired, \
             patch.object(board_link, 'client', return_value=request):
            self.assertEqual(verify_camera('').version, '0.3.10')
            find.assert_called_once_with(automatic=True)
            paired.assert_called_once_with('10.0.0.2',attempts=1)
            self.assertEqual([c.args for c in request.call_args_list],[('health',None),('state',None)])

    def test_stale_connection_never_replaces_newer_choice(self):
        candidate = Mock(host=self.data['ip'], version='0.3.10')
        def concurrent(ip):
            self.service.system_action(dict(self.data, op='address', ip='10.0.0.5'))
            return candidate
        with patch('host_app.service.verify_camera', side_effect=concurrent):
            with self.assertRaises(DeviceError):
                self.service.setup_camera(self.data)
        self.assertEqual(json.loads(self.path.read_text()),{'ip':'10.0.0.5'})
        candidate.close_watch.assert_called_once_with()

    def test_accepted_setup_and_manual_reconnect_release_old_watch_transport(self):
        old, candidate = Mock(), Mock(host=self.data['ip'], version='0.3.11')
        self.service.device = old
        with patch('host_app.service.verify_camera', return_value=candidate):
            result=self.service.setup_camera(self.data)
        old.close_watch.assert_called_once_with()
        candidate.close_watch.assert_not_called()
        self.assertIs(self.service.device, candidate)
        self.service.system_action(dict(op='reconnect', confirm=True, epoch=result['epoch']))
        candidate.close_watch.assert_called_once_with()
        self.assertIsNone(self.service.device)

    def test_preflight_rejects_invalid_requests(self):
        with patch('host_app.service.verify_camera', side_effect=AssertionError):
            for extra in [dict(ip='8.8.8.8'),dict(confirm=False),dict(epoch=False),dict(hidden=True)]:
                with self.assertRaises(ValueError):
                    self.service.setup_camera(dict(self.data,**extra))
            with patch.dict(os.environ,BABYMIND_CAM_IP='10.0.0.11'), self.assertRaises(DeviceError):
                self.service.setup_camera(self.data)


class TestDaily(unittest.TestCase):
    def setUp(self):
        self.cam=DemoDevice()
        self.addCleanup(self.cam.close)
        self.service=Service(device=self.cam)
        self.addCleanup(self.service.stop)
        self.service.poll_once()

    def test_only_daily_reminders_and_no_raw_material(self):
        start,end=day_bounds(today_str())
        center=self.service._alerts
        center.rows.clear()
        center.last.clear()
        for i,(stamp,kind) in enumerate([(start-1,'link'),(start,'shift'),(end-1,'shift'),
                                         (end,'link'),(start+1,'test')]):
            center._push(kind,stamp,i*100)
        with patch.object(self.cam,'clip',side_effect=AssertionError), \
             patch.object(self.service,'_session_excerpts',side_effect=AssertionError):
            report=self.service.daily_report()
        self.assertEqual(report['alert_count'],2)
        self.assertEqual(report['alerts'][0]['time'],'23:59')
        self.assertEqual(report['unread'],2)
        self.assertEqual(len(center.rows),5)
        self.assertTrue(report['demo'])
        for word in ['note','excerpts','刚换过尿布','token','records','ai_result']:
            self.assertNotIn(word,json.dumps(report,ensure_ascii=False))

    def test_missing_sources_and_invalid_dates(self):
        with patch.object(self.service,'care_day',side_effect=DeviceError('busy','照护不可用')), \
             patch.object(self.service,'_read_listing',side_effect=DeviceError('offline','录像不可用')):
            report=self.service.daily_report()
            self.assertIsNone(report['care_count'])
            self.assertEqual(report['care_hint'],'照护不可用')
            self.assertEqual(report['clips_error'],'录像不可用')
            with self.assertRaises(DeviceError):
                self.service.diary_day()
        for date in ['no','2100-01-01','1999-12-31']:
            with self.assertRaises(ValueError):
                self.service.daily_report(date)

    def test_daily_rejects_active_profile_or_record_change_mid_assembly(self):
        service=self.service
        original=service._read_listing
        def changed(*args, **kwargs):
            result=original(*args, **kwargs)
            with service._lock:
                service._care_gen += 1
            return result
        with patch.object(service,'_read_listing',side_effect=changed):
            with self.assertRaises(DeviceError) as caught:
                service.daily_report()
        self.assertEqual(caught.exception.code,'busy')
        def in_progress(*args, **kwargs):
            result=original(*args, **kwargs)
            with service._lock:
                service._care_writes += 1
            return result
        try:
            with patch.object(service,'_read_listing',side_effect=in_progress):
                with self.assertRaises(DeviceError) as caught:
                    service.daily_report()
            self.assertEqual(caught.exception.code,'busy')
        finally:
            service._care_writes=0
        self.assertTrue(service.daily_report()['demo'])

    def test_api_guards_and_isolation(self):
        server=HostServer(self.service).start()
        self.addCleanup(server.close)
        args=dict(confirm=True,epoch=0,ip='10.0.0.8',expected='')
        self.assertEqual(call(server,'GET','/api/report')[0],403)
        self.assertEqual(call(server,'POST','/api/setup',data=args)[0],403)
        with patch('host_app.service.verify_camera',side_effect=AssertionError), \
             patch('pineacam_app.monitor.board_link.config_path',side_effect=AssertionError):
            self.assertEqual(call(server,'POST','/api/setup',server.token,args)[0],200)
            self.assertEqual(call(server,'GET','/api/report',server.token)[0],200)
            self.assertEqual(call(server,'GET','/api/report?date=bad',server.token)[0],400)
        self.assertTrue(self.service.system_status()['demo'])
