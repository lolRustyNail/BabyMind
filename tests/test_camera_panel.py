import unittest
from unittest.mock import Mock, patch
from pineacam_app.babymind import main as ui
from pathlib import Path
from tempfile import TemporaryDirectory

class PanelTest(unittest.TestCase):
    def setUp(self):
        d=Mock()
        d.width.return_value=640
        d.height.return_value=480
        self.p=ui.Panel(d,Mock(),Mock(),Mock())
        self.p.app.need_exit.return_value=False
        self.p.touch.read.return_value=(0,0,False)
        self.p.started=0

    def test_states(self):
        p=self.p
        p.update(1,{},False)
        self.assertIsNone(p.last)
        p.update(7,{},False)
        self.assertEqual(p.last[0],'lost')
        p.update(8,dict(tick=8),False)
        self.assertEqual(p.last[0],'wait')
        for n,v in enumerate([None,0,15,40]):
            t=12+5*n
            with patch.object(ui,'connected',return_value=n>0):
                p.update(t,dict(tick=t,inside=True,obs=dict(score=v)),True)
            self.assertEqual(p.last[0],'live')
            self.assertTrue(p.last[1].startswith(['正在观察','安静','轻微活动','活跃'][n]))
            self.assertEqual(p.last[2],'局域网可用' if n else '离线模式')
        p.update(32,dict(tick=27,inside=True),False)
        self.assertEqual(p.last[0],'lost')

    def tap(self, x, y, t):
        self.p.touch.read.return_value = (x, y, True)
        self.assertFalse(self.p.update(t, dict(tick=t, inside=True), False))
        self.p.touch.read.return_value = (x, y, False)
        self.assertFalse(self.p.update(t+.01, dict(tick=t, inside=True), False))

    def test_hold(self):
        p = self.p
        # The old home-page stop area and a drag into the stop button cannot exit.
        p.touch.read.return_value = (320, 420, True)
        for t in (7, 9):
            self.assertFalse(p.update(t, {}, False))
        p.touch.read.return_value = (320, 420, False)
        p.update(9.1, {}, False)
        self.tap(40, 330, 10)
        self.assertEqual(p.page, 'settings')
        for t, x, press in [(11,320,True), (11.8,320,False), (12,320,True),
                            (13,5,True), (14,320,True), (16,320,True), (17,320,False),
                            (18,320,True), (19,320,True)]:
            p.touch.read.return_value = (x, 420, press)
            self.assertFalse(p.update(t, {}, False))
        self.assertTrue(p.update(19.3, {}, False))
        self.assertEqual(p.last[0], 'closing')

    def test_error_hold(self):
        p = self.p
        p.touch.read.return_value = (320, 420, True)
        self.assertFalse(p.exit_requested(1))
        self.assertTrue(p.exit_requested(2.3))

    def test_finder(self):
        import io
        from PIL import Image
        p = self.p
        p.idle = 0
        p.probe = 999
        raw = io.BytesIO()
        Image.new('RGB', (640,640), 'white').save(raw, 'JPEG')
        frame = Mock()
        frame.to_jpeg.return_value.to_bytes.return_value = raw.getvalue()
        p.draw_frame(1, frame, [0,0,640,640], 0, False)
        frame.to_jpeg.assert_not_called()
        self.tap(180, 380, 10)
        self.assertTrue(p.preview)
        p.viewer = False  # Exercise the JPEG compatibility path.
        p.draw_frame(11, frame, [80,80,560,560], 1, True)
        frame.to_jpeg.assert_called_once()
        self.tap(555, 400, 12)
        self.assertFalse(p.grid)
        self.tap(555, 80, 13)
        self.assertFalse(p.preview)
        self.tap(180, 380, 14)
        p.update(50, {}, False)
        self.assertTrue(p.preview and not p.sleeping)
        p.update(135, {}, False)
        self.assertTrue(p.sleeping and not p.preview)
        for size in [(640,480), (480,640)]:
            args = (*size, raw.getvalue(), [80,80,560,560], '已入镜', True)
            im = ui.finder(*args)
            self.assertEqual(im.size, size)
            self.assertLess(im.getpixel((15,15))[0], im.getpixel((100,100))[0])
            self.assertEqual(im.getpixel((60,60)), (147,235,206))
            night = ui.finder(*args, night=True)
            self.assertLess(night.getpixel((100,100))[0], im.getpixel((100,100))[0]//2)

    def test_region_drag_and_commit(self):
        from pineacam_app.babymind.appearance import controls
        p=self.p
        p.probe=999
        original=(180,209,383,579)
        def press(key,t):
            page='region' if p.editor else 'finder'
            l,y,r,b=controls(p.w,p.h,page)[key]
            self.tap((l+r)//2,(y+b)//2,t)
        for p.w,p.h in [(640,480),(480,640)]:
            p.save_region=Mock(return_value=True)
            p.change('preview',1)
            p.preview_box=original
            press('edit',2)
            press('center',3)
            self.assertEqual(p.editor.box,(218,135,421,505))
            for t,x,y,down in [(4,240,240,True),(4.1,270,225,True),(4.2,0,0,False)]:
                p.touch.read.return_value=(x,y,down)
                p.update(t,{},False)
            self.assertEqual(p.editor.box,(258,115,461,485))
            press('full',5)
            self.assertEqual(p.editor.box,(0,0,640,640))
            press('discard',6)
            self.assertIsNone(p.editor)
            p.save_region.assert_not_called()
            press('edit',7)
            self.assertEqual(p.editor.box,original)
            press('center',8)
            press('save',9)
            p.save_region.assert_called_once_with([218,135,421,505],original)
            self.assertEqual(p.message,'区域已保存')
            self.assertIsNone(p.editor)
            press('back',10)
            self.assertFalse(p.preview)

    def test_region_grips_and_limits(self):
        for i,point in enumerate(ui.handles((0,0,479,479))):
            edit=ui.RegionEdit([0,0,640,640],480)
            edit.begin(*point)
            edit.move(-5 if i%2 else 490,-5 if i>=2 else 490)
            l,t,r,b=edit.box
            self.assertEqual((r-l,b-t),(80,80))
            self.assertEqual((l,t),(0 if i%2 else 560,0 if i>=2 else 560))
            edit.begin((l+r)*3//8,(t+b)*3//8)
            edit.move(650,650)
            self.assertEqual(edit.box,(560,560,640,640))
            edit.move(-10,-10)
            self.assertEqual(edit.box,(0,0,80,80))

    def test_region_save_failure_conflict_timeout(self):
        p=self.p
        p.probe=999
        p.change('preview',1)
        p.preview_box=(80,80,320,320)
        p.save_region=Mock(side_effect=[OSError(),False])
        self.tap(550,300,2)
        self.tap(550,310,3)
        self.tap(550,430,4)
        self.assertEqual(p.editor.box,(0,0,640,640))
        self.assertIn('失败',p.message)
        self.tap(550,430,5)
        self.assertIsNone(p.editor)
        self.assertIn('重试',p.message)
        self.tap(550,300,6)
        self.assertIsNotNone(p.editor)
        p.update(130,{},False)
        self.assertFalse(p.preview)
        self.assertIsNone(p.editor)
        self.assertEqual(p.save_region.call_count,2)

    def test_sleep(self):
        p = self.p
        p.idle = 0
        p.probe = 999
        p.update(31, {}, False)
        p.disp.set_backlight_off.assert_called_once()
        p.touch.read.return_value = (40, 330, True)
        p.update(32, {}, False)
        p.update(33, {}, False)
        self.assertFalse(p.sleeping)
        self.assertEqual(p.page, 'home')
        p.touch.read.return_value = (40, 330, False)
        p.update(34, {}, False)
        self.tap(40, 330, 35)
        self.assertEqual(p.page, 'settings')
        p.update(66, {}, False)
        self.assertTrue(p.sleeping)
        self.assertEqual(p.page, 'home')

    def test_preferences(self):
        p = self.p
        with TemporaryDirectory() as folder, patch.object(ui, 'AUTO', Path(folder)/'auto_start.txt'):
            p.file = Path(folder)/'panel.json'
            self.tap(40, 330, 7)
            self.tap(499, 95, 8)
            self.tap(420, 160, 9)
            self.assertEqual(ui.json.loads(p.file.read_text()),
                             dict(light=85, delay=60, night=False, day_light=85, night_light=15))
            self.tap(550, 230, 10)
            self.assertEqual(ui.autostart(), 'babymind')
            self.tap(550, 230, 11)
            self.assertFalse(ui.AUTO.exists())
            ui.AUTO.write_text('other')
            self.tap(550, 230, 12)
            self.assertEqual(ui.autostart(), 'other')
            self.tap(40, 435, 13)
            p.disp.set_backlight.assert_called_with(15)
            with patch.object(ui.Panel, 'data', Path(folder)):
                restart = ui.Panel(p.disp, p.touch, p.app, p.image)
                self.assertEqual((restart.light, restart.day_light, restart.delay), (15, 85, 60))
            self.tap(40, 435, 14)
            p.disp.set_backlight.assert_called_with(85)
            self.assertEqual(p.light, 85)

    def test_slider_captures_finger_and_writes_once(self):
        p = self.p
        self.tap(40, 330, 7)
        with patch.object(ui, 'write') as save, patch.object(ui, 'render', wraps=ui.render) as render:
            for i, (x, y, expected) in enumerate(((240, 90, 1), (400, 160, 51), (630, 220, 100),
                                                  (499, 420, 85))):
                p.touch.read.return_value = (x, y, True)
                self.assertFalse(p.update(8+i*.1, {}, False))
                p.disp.set_backlight.assert_called_with(expected)
                self.assertEqual(p.drag_light, expected)
                self.assertEqual((p.light, p.delay, p.held), (60, 30, None))
                save.assert_not_called()
            self.assertEqual(render.call_count, 1)
            p.touch.read.return_value = (0, 0, False)
            p.update(8.4, {}, False)
            save.assert_called_once()
            self.assertEqual(ui.json.loads(save.call_args.args[1])['light'], 85)
            self.assertEqual(p.light, 85)
            self.assertIsNone(p.drag_screen)
            self.tap(499, 92, 9)
            save.assert_called_once()

    def test_slider_save_error_restores_backlight(self):
        self.tap(40, 330, 7)
        with patch.object(ui, 'write', side_effect=OSError):
            self.tap(400, 95, 8)
        self.p.disp.set_backlight.assert_called_with(60)
        self.assertEqual(self.p.light, 60)
        self.assertIsNone(self.p.drag_light)
        self.assertTrue(self.p.message)

    def test_legacy_prefs_and_independent_night_brightness(self):
        p = self.p
        with TemporaryDirectory() as folder, patch.object(ui.Panel, 'data', Path(folder)):
            path = Path(folder)/'panel.json'
            path.write_text('{"light":15,"day_light":85,"delay":120}')
            p = self.p = ui.Panel(p.disp, p.touch, p.app, p.image)
            p.w, p.h = 480, 640
            self.assertTrue(p.night)
            self.tap(300, 595, 7)
            self.tap(186, 100, 8)
            self.assertEqual(p.night_light, 8)
            self.tap(420, 595, 9)
            self.assertEqual(p.light, 85)
            self.tap(201, 100, 10)
            self.assertEqual(p.light, 15)
            self.assertFalse(p.night)
            restart = ui.Panel(p.disp, p.touch, p.app, p.image)
            self.assertFalse(restart.night)
            restart.change('theme', 11)
            self.assertEqual((restart.light, restart.delay), (8, 120))

    def test_delay_segments(self):
        p = self.p
        with patch.object(ui, 'write'):
            for w, h, start, y, width in ((640,480,240,160,374), (480,640,156,180,298)):
                p.w, p.h, p.page = w, h, 'settings'
                for i, delay in enumerate((15,30,60,120,0)):
                    self.tap(start+int(width*(i+.5)/5), y, 7+i)
                    self.assertEqual(p.delay, delay)

    def test_animation_is_local_and_sleeps(self):
        from PIL import ImageChops
        from pineacam_app.babymind.appearance import scene_box
        p = self.p
        p.probe = 999
        p.idle = 0
        with patch.object(ui.time, 'monotonic', return_value=0), patch.object(ui, 'render', wraps=ui.render) as draw:
            p.update(7, dict(tick=7, inside=True), False)
            first = p.scene.canvas.copy()
            p.update(7.03, {}, False)
            p.disp.show.assert_called_once()
            p.update(7.13, {}, False)
            self.assertEqual(p.disp.show.call_count, 2)
            draw.assert_called_once()
            diff = ImageChops.difference(first, p.scene.canvas).getbbox()
            self.assertIsNotNone(diff)
            x, y, r, b = scene_box(640, 480)
            self.assertTrue(x <= diff[0] < diff[2] <= r and y <= diff[1] < diff[3] <= b)
            p.update(31, {}, False)
            self.assertTrue(p.sleeping)
            self.assertIsNone(p.scene)
            for t in (31.2, 32, 60):
                p.update(t, dict(tick=t, inside=True), False)
            self.assertEqual(p.disp.show.call_count, 2)
            self.tap(40, 330, 61)
            self.assertIsNotNone(p.scene)
            self.assertEqual(p.page, 'home')
            self.tap(40, 330, 62)
            self.assertIsNone(p.scene)

    def test_animation_pauses_for_consent_and_finder(self):
        p = self.p
        p.rec = Mock(enabled=False, error='')
        p.update(7, dict(tick=7), False)
        self.assertIsNotNone(p.scene)
        self.tap(350, 375, 8)
        self.assertIsNone(p.scene)
        self.tap(170, 245, 9)
        self.assertIsNotNone(p.scene)
        self.tap(180, 380, 10)
        self.assertIsNone(p.scene)

    def test_privacy(self):
        p = self.p
        p.rec = Mock(enabled=False, error='')
        p.audio = Mock(status='off')
        p.rec.panel_status.return_value = '等待触发'
        self.tap(350, 375, 7)
        self.assertEqual(p.pending, ('record', False))
        self.tap(350, 375, 7.1)  # Repeated tap on shortcut is outside the dialog.
        self.assertIsNone(p.pending)
        self.tap(350, 375, 8)
        self.tap(420, 245, 8.1)  # Too early to confirm.
        p.rec.control.assert_not_called()
        self.tap(420, 245, 9)
        p.rec.control.assert_called_once_with(dict(op='on', consent=True))
        p.rec.enabled = True
        self.tap(350, 375, 10)
        self.assertEqual(p.pending, ('record', True))
        p.rec.enabled = False  # A paired viewer changed the recording state.
        self.tap(420, 245, 11)
        self.assertEqual(p.rec.control.call_count, 1)
        p.rec.enabled = True
        self.tap(350, 375, 12)
        self.tap(420, 245, 13)
        p.rec.control.assert_called_with(dict(op='off', consent=True))
        self.tap(550, 375, 14)
        self.tap(170, 245, 15)
        self.assertIsNone(p.pending)
        self.tap(550, 375, 16)
        self.tap(420, 245, 22.1)
        p.audio.enable.assert_not_called()
        self.tap(550, 375, 23)
        self.tap(420, 245, 24)
        p.audio.enable.assert_called_once()
        p.audio.status = 'on'
        self.tap(550, 375, 25)
        p.audio.disable.assert_called_once()

    def test_portrait_navigation(self):
        p = self.p
        p.w, p.h = 480, 640
        p.audio = Mock(status='off')
        self.tap(180, 595, 7)
        self.assertEqual(p.last[0], 'activity')
        self.tap(300, 595, 8)
        self.assertEqual(p.last[0], 'settings')
        self.tap(60, 595, 9)
        self.assertEqual(p.last[0], 'live')
        self.tap(84, 440, 10)
        self.assertTrue(p.preview)
        self.tap(400, 560, 11)
        self.assertFalse(p.grid)
        self.tap(80, 560, 12)
        self.assertFalse(p.preview)
        self.tap(390, 440, 13)
        self.assertEqual(p.pending, ('mic', False))
        p.update(20, {}, False)
        self.assertIsNone(p.pending)
        p.audio.enable.assert_not_called()

    def test_activity(self):
        self.assertEqual(ui.activity_rows({}), (('—',)*4, ()))
        counts, recent = ui.activity_rows(dict(today=dict(head=8, leg=5, body=9),
                    recent=[(0,'edge'), (0,'turnL'), (0,'other'), (0,'hand'), (0,'leg')]))
        self.assertEqual(counts, ('9','8','0','5'))
        self.assertEqual(len(recent), 4)
        self.assertEqual(recent[0], ('01-01 08:00:00', '靠近区域边缘', True))
        self.assertEqual(recent[1][1:], ('向左转', False))

    def test_alert_and_cache(self):
        p = self.p
        with patch.object(ui.time, 'time', return_value=0):
            state = dict(tick=7, inside=True, obs=dict(score=45, flags=['hidden']))
            p.update(7, state, False)
            self.assertEqual(p.last[:2], ('check', '鼻眼点位不清'))
            state['fps'] = 22
            p.update(8, state, False)
            self.assertEqual(p.disp.show.call_count, 2)
            with patch.object(ui, 'write'):
                for t in (8.1,8.5):
                    self.tap(40,435,t)
                    p.update(t+.3, state, False)
                    self.assertIsNotNone(p.scene)
                    self.assertEqual(p.scene.night, p.night)
            p.update(10, state, False)
            self.assertEqual(p.last[0], 'lost')

    def test_native_preview(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest('Install requirements-test.txt for camera array tests')
        p = self.p
        for w,h in [(640,480),(480,640)]:
            p.w,p.h = w,h
            p.change('preview',0)
            p.image.from_bytes.return_value = np.zeros((h,w,3),np.uint8)
            p.image.image2cv.side_effect = lambda frame,*args: frame
            frame = np.full((640,640,3),(100,110,120),np.uint8)
            p.disp.reset_mock()
            for i in range(40):
                p.draw_frame(1+i/40,frame,[80,80,560,560],1,True)
            self.assertTrue(18 <= p.disp.show.call_count <= 21)
            self.assertTrue((p.viewer.view[100,100]==[100,110,120]).all())
            self.assertTrue((p.viewer.view[60,60]==[147,235,206]).all())
            p.change('edit',2)
            p.change('full',2.1)
            p.draw_frame(2.2,frame,[80,80,560,560],1,True)
            self.assertTrue((p.viewer.view[10,10]==[147,235,206]).all())
            self.assertTrue((p.viewer.view[60,60]==[100,110,120]).all())
            self.assertTrue((frame==[100,110,120]).all())

    def test_loading_does_not_accept_hidden_shortcuts(self):
        p = self.p
        p.rec = Mock(enabled=False, error='')
        p.show('camera')
        p.touch.read.return_value = (350, 375, True)
        p.update(2, {}, False)
        p.update(3, dict(tick=3, inside=True), False)
        self.assertEqual(p.last[0], 'live')
        self.assertIsNone(p.pending)
        p.rec.control.assert_not_called()

    def test_failed_preference_keeps_previous_light(self):
        p = self.p
        with patch.object(ui, 'write', side_effect=OSError):
            self.tap(40, 435, 10)
        self.assertEqual(p.light, 60)
        p.disp.set_backlight.assert_not_called()
        self.assertEqual(p.message, '设置保存失败')
        p.update(14, dict(tick=14), False)
        self.assertFalse(p.message)

if __name__=='__main__':unittest.main()
