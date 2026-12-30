import json
import unittest
from unittest.mock import Mock, patch

from host_app.alerts import AlertCenter
from host_app.demo import DemoDevice
from host_app.device import Device, DeviceError
from host_app.server import HostServer
from host_app.service import Service
from test_host_app import call


class TestReminders(unittest.TestCase):
    def setUp(self):
        self.center = AlertCenter()
        self.snap = dict(online=True, state=dict(now=100, obs=dict(flags=[])), health=dict(fps=35))

    def observe(self, t):
        return self.center.observe(self.snap, 1000+t, t)

    def kinds(self):
        return [row['kind'] for row in self.center.rows]

    def test_deduplication_and_cooldown(self):
        self.snap['state']['obs']['flags'] = ['sound', 'sound', 'unknown']
        self.observe(1)
        self.observe(90)
        self.assertEqual(self.kinds(), ['sound'])
        self.snap['state']['obs']['flags'] = []
        self.observe(91)
        self.snap['state']['obs']['flags'] = ['sound']
        self.observe(92)
        self.snap['state']['obs']['flags'] = []
        self.observe(93)
        self.snap['state']['obs']['flags'] = ['sound']
        self.observe(94)
        self.assertEqual(self.kinds(), ['sound', 'sound'])

    def test_history_new_short_events_and_resume(self):
        state = self.snap['state']
        state.update(recent=[[100,'roll'], [98,'lift']])
        self.observe(0)
        state.update(now=102, recent=[[101,'sound'], [100,'near'], [100,'roll']])
        self.observe(2)
        self.assertCountEqual(self.kinds(), ['sound', 'near'])
        self.snap['online'] = False
        self.observe(4)
        self.snap['online'] = True
        state.update(now=106, recent=[[105,'roll']])
        self.observe(6)
        self.assertCountEqual(self.kinds(), ['sound', 'near'])

    def test_link_debounce_and_recovery(self):
        self.snap['online'] = False
        for i in range(3):
            self.observe(i)
        self.assertEqual(self.kinds(), [])
        self.snap['online'] = True
        self.observe(4)
        self.snap['online'] = False
        self.observe(5)
        self.assertEqual(self.kinds(), [])
        self.observe(6)
        self.observe(7)
        self.assertEqual(self.kinds(), ['link'])
        self.snap['online'] = True
        self.observe(8)
        self.observe(9)
        self.assertEqual(self.kinds(), ['restored', 'link'])
        self.assertTrue(self.center.rows[-1]['resolved'])

    def test_stale_device_and_low_fps(self):
        self.snap['health']['fps'] = 0.3
        self.observe(0)
        self.observe(2)
        self.assertFalse(self.kinds())
        self.observe(4)
        self.observe(6)
        self.assertEqual(self.kinds(), ['slow'])
        self.snap['state'].update(age=4, obs=dict(flags=['sound']))
        self.observe(8)
        self.assertEqual(self.kinds(), ['stale','slow'])
        self.snap.update(clips=dict(error='disk'))
        self.snap['state'].update(age=0, obs=dict(audio='unavailable'))
        self.snap['health']['fps'] = 20
        self.observe(10)
        self.assertCountEqual(self.kinds(), ['record_error','audio_error','stale','slow'])

    def observed(self, tick, flags=(), *, view='ok', fps=30, audio='off', age=0.1,
                 health_age=0.1, health_tick=None):
        self.snap['state'] = dict(now=100+int(tick), tick=tick, age=age,
                                  obs=dict(flags=list(flags), view=view, audio=audio))
        self.snap['health'] = dict(tick=tick if health_tick is None else health_tick,
                                   age=health_age, fps=fps)
        self.observe(tick)

    def test_recovery_uses_consecutive_independent_fresh_observations(self):
        self.observed(1, ['view'], view='poor')
        self.observed(2)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.observed(2)  # duplicate must break the run, not prove recovery
        self.observed(3)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.observed(4, health_age=None)
        self.observed(5)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.observed(6, age=4)
        self.observed(7)
        self.assertFalse(next(r for r in self.center.rows if r['kind']=='view').get('resolved'))
        self.observed(8)
        self.assertTrue(next(r for r in self.center.rows if r['kind']=='view')['resolved'])
        self.assertTrue(next(r for r in self.center.rows if r['kind']=='stale')['resolved'])
        self.observed(9, ['view'], view='poor')
        self.assertEqual(self.kinds()[0], 'view')
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.assertEqual(self.kinds().count('view'),2)  # new recurrence despite cooldown

    def test_low_fps_cannot_be_confirmed_by_one_packet_or_stale_data(self):
        for tick in (1, 2, 3):
            self.observed(tick, fps=.3, health_tick=1)
        self.assertEqual(self.kinds(), [])
        self.observed(4, fps=.3, age=6)
        self.observed(5, fps=.3)
        self.observed(6, fps=.3)
        self.assertEqual(self.kinds(), ['stale'])
        self.observed(7, fps=.3)
        self.observed(8, fps=.3)
        self.assertEqual(self.kinds(), ['slow', 'stale'])
        self.observed(9)
        self.observed(10)
        self.assertTrue(self.center.rows[0]['resolved'])

    def test_missing_condition_evidence_or_reset_tick_cannot_resolve(self):
        self.observed(10, ['shift'], view='shift')
        self.observed(11)
        self.observed(12, view=None)
        self.observed(13)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.observed(1)  # clock reset, cannot certify a healthy frame
        self.observed(2)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.observed(3)
        self.assertTrue(self.center.rows[0]['resolved'])

    def test_record_recovery_requires_two_new_listings(self):
        self.snap['clips_error'] = dict(code='offline')
        self.observed(1)
        self.snap['clips_error'] = None
        listing=dict(enabled=True, pending=0, error='', items=[])
        self.snap['clips'] = listing
        self.observed(2)
        self.observed(3)
        self.observed(4)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.snap['clips'] = dict(listing)
        self.observed(5)
        self.assertTrue(self.center.rows[0]['resolved'])
        self.snap['clips_error'] = dict(code='offline')
        self.observed(6)
        self.assertFalse(self.center.rows[0].get('resolved'))
        self.assertEqual(self.kinds().count('record_error'), 2)

    def test_old_source_history_never_active_or_newly_resolved(self):
        from host_app.companion import new_notification, summary
        self.observed(1, ['view'], view='poor')
        self.center.reset_source()
        status=dict(alerts=self.center.status(2), mode='device', online=True, updated=100,
                    fps=30, age=.1)
        self.assertIsNone(new_notification(status,0))
        self.assertFalse(summary(status, now=100)[-1])
        self.observed(2, ['view'], view='poor')
        self.observed(3)
        self.observed(4)
        old,new=self.center.rows[-1], self.center.rows[0]
        self.assertTrue(old['previous_source'])
        self.assertFalse(old.get('resolved'))
        self.assertTrue(new['resolved'])
        self.assertFalse(new.get('previous_source'))
        status['alerts']=self.center.status(4)
        self.assertIsNone(new_notification(status,0))
        self.assertFalse(summary(status, now=100)[-1])

    def test_quiet_and_settings(self):
        c = self.center
        c.change(dict(op='set', key='movement', value=False), 1, 1)
        c.change(dict(op='set', key='chime', value=True), 1, 1)
        c.change(dict(op='quiet'), 1, 1)
        self.snap['state']['obs']['flags'] = ['sound','roll']
        self.assertFalse(self.observe(2))
        self.assertEqual(self.kinds(), ['sound'])
        self.assertTrue(c.rows[0]['silent'])
        self.assertEqual(c.status(900)['quiet'], 1)
        self.assertTrue(c.change(dict(op='test'), 901, 901))
        c.change(dict(op='ack', id=2), 902, 902)
        self.assertEqual([r['read'] for r in c.rows], [True,False])
        c.change(dict(op='ack', id=0), 903, 903)
        self.assertTrue(all(r['read'] for r in c.rows))
        for i in range(55):
            c.change(dict(op='test'), 904+i, 904+i)
        self.assertEqual(len(c.rows), 50)
        self.assertEqual(AlertCenter().status(1)['items'], [])


class TestControls(unittest.TestCase):
    def setUp(self):
        self.device = DemoDevice()
        self.addCleanup(self.device.close)
        self.service = Service(device=self.device)
        self.addCleanup(self.service.stop)
        self.service.poll_once()
        self.epoch = self.service.device_status()['epoch']

    def change(self, op, expected, **other):
        body = dict(op=op, expected=expected, epoch=self.epoch, confirm=True)
        return self.service.device_action({**body, **other})

    def test_metadata_only_and_explicit_confirmation(self):
        with patch.object(self.device, 'live', side_effect=AssertionError):
            self.service.poll_once()
            status = self.service.device_status()
            self.assertFalse(set(status) & {'state','image','points','reports','clips','care_today'})
            self.assertNotIn('items', status['recording'])
            for extra in (dict(confirm=1), dict(confirm=False), dict(force=True), dict(epoch=True)):
                with self.assertRaises(ValueError):
                    self.change('off', True, **extra)
            for op in ('delete','audio','reboot'):
                with self.assertRaises(ValueError):
                    self.change(op, True)
            self.assertTrue(self.device.clips()['enabled'])

    def test_recalibrate_only_current_shift_and_wait_for_reset(self):
        old=self.device.state()
        box=old['roi']
        moved=dict(old,obs=dict(old['obs'],view='shift'))
        reset=dict(old,obs=dict(old['obs'],view='unknown'))
        with patch.object(self.device,'state',side_effect=[reset,moved,moved,reset]), \
             patch.object(self.device,'save_region') as save:
            with self.assertRaises(DeviceError):
                self.change('roi',box,box=box)
            save.assert_not_called()
            status=self.change('roi',box,box=box)
            self.assertEqual(status['view'],'unknown')
            save.assert_called_once_with(box)

    def test_busy_changed_and_disconnected(self):
        with patch.object(self.device, 'clips', return_value=dict(enabled=True, items=[])):
            with self.assertRaisesRegex(DeviceError, '无法确认'):
                self.change('off', True)
        with patch.object(self.device, 'clips', return_value=dict(self.device.clips(), pending=1)):
            with self.assertRaisesRegex(DeviceError, '保存'):
                self.change('off', True)
        with self.assertRaises(DeviceError):
            self.change('on', False)
        self.assertTrue(self.device.clips()['enabled'])
        offline = DeviceError('offline', '暂时离线', 503)
        with patch.object(self.device,'health',side_effect=offline):
            self.service.poll_once()
            self.service.poll_once()
            with self.assertRaises(DeviceError):
                self.change('off', True)
        self.service.poll_once()
        with self.assertRaises(DeviceError):
            self.change('off', True)
        rows = self.service.device_status()['alerts']['items']
        self.assertEqual([r['kind'] for r in rows], ['restored','link'])

    def test_region_validation_and_external_changes(self):
        initial = self.device.state()['roi']
        whole = [0,0,640,640]
        for invalid in ([False,0,640,640], [0,1,641,640], [100,100,179,300], [], None):
            with self.assertRaises(ValueError):
                self.change('roi', initial, box=invalid)
        self.device.save_region(whole)
        with self.assertRaises(DeviceError):
            self.change('roi', initial, box=[10,10,500,500])
        self.assertEqual(self.device.state()['roi'], whole)
        self.assertEqual(self.change('roi', whole, box=initial)['roi'], initial)

    def test_record_and_mark(self):
        self.assertFalse(self.change('off', True)['recording']['enabled'])
        with self.assertRaises(DeviceError):
            self.change('mark', False)
        count = self.change('on', False)['recording']['count']
        self.assertEqual(self.change('mark', True)['recording']['count'], count+1)
        self.assertEqual(self.device.clips()['items'][0]['why'], ['manual'])

    def test_204_camera_protocol(self):
        req = Mock(return_value=b'')
        camera = Device(req)
        camera.record_control('on')
        self.assertEqual(req.call_args.args[0], 'record')
        self.assertEqual(json.loads(req.call_args.args[1]), dict(op='on', consent=True))
        camera.save_region([20,20,400,400])
        self.assertEqual(req.call_args.args[0], 'roi')
        self.assertEqual(json.loads(req.call_args.args[1]), [20,20,400,400])
        req.return_value = b'{}'
        with self.assertRaises(DeviceError):
            camera.record_control('off')

    @patch('host_app.alerts.chime')
    def test_alert_api(self, sound):
        server = HostServer(self.service).start()
        self.addCleanup(server.close)
        for method,path in [('GET','/api/device'), ('POST','/api/device'), ('POST','/api/alerts')]:
            self.assertEqual(call(server, method, path)[0], 403)
        def post(body):
            return call(server,'POST','/api/alerts',server.token,body)
        self.assertEqual(post(dict(op='set',key='movement',value=1))[0],400)
        self.assertEqual(post(dict(op='set',key='chime',value=True))[0],200)
        self.assertEqual(post(dict(op='test'))[0],200)
        sound.assert_called_once()
        self.assertEqual(post(dict(op='quiet'))[0],200)
        self.assertTrue(json.loads(post(dict(op='test'))[2])['alerts']['items'][0]['silent'])
        sound.assert_called_once()
        self.assertEqual(call(server,'POST','/api/device',server.token,{'op':'delete'})[0],400)
