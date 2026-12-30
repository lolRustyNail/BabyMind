"""Native BabyMind front panel and bounded worker recovery."""
from pathlib import Path
import os, sys, time, runpy, traceback, socket, json, subprocess, signal
HERE=Path(__file__).resolve().parent
DATA=Path('/root/babymind-b-1218/monitor')
AUTO=Path('/maixapp/auto_start.txt')
sys.path.insert(0,str(HERE))
from appearance import (render, mark, finder, hit, light_at, Screen, RockingBear, POSES, Viewfinder, LIVE,
                        PAGES, MIN_LIGHT, MAX_LIGHT, DELAYS, roi_pixels, handles)

CONFIRM_SECONDS = 6
CUES = {'view':'请检查镜头和光线', 'shift':'取景可能有变化', 'away':'目标持续不可见',
        'nose':'鼻部点位不清', 'hidden':'鼻眼点位不清', 'edge':'靠近区域边缘',
        'near':'手持续靠近脸', 'back':'疑似背对镜头', 'sound':'疑似哭声 · 请核对',
        'lift':'疑似抱起', 'still':'活动较少 · 请核对'}
EVENT_NAMES = {
    **CUES, 'body':'活动段', 'head':'扭头', 'hand':'挥手', 'leg':'踢腿',
    'turnL':'向左转', 'turnR':'向右转', 'handL':'左手活动', 'handR':'右手活动',
    'legL':'左腿活动', 'legR':'右腿活动', 'nearL':'左手近脸', 'nearR':'右手近脸',
    'multi':'多人入镜', 'roll':'疑似翻身', 'quiet':'进入低活动时段',
    'resume':'恢复活动', 'gap':'观察中断', 'view':'画面不清', 'shift':'取景变化',
    'sound':'声音提示', 'still':'长时间低活动',
}


def activity_rows(state):
    counts = state.get('today')
    today = tuple(str(counts.get(k, 0)) if counts is not None else '—'
                  for k in ('body', 'head', 'hand', 'leg'))
    recent = tuple((time.strftime('%m-%d %H:%M:%S', time.gmtime(ts+28800)),
                    EVENT_NAMES.get(kind, '其他动作'), kind in CUES)
                   for ts, kind in state.get('recent', ())[:4])
    return today, recent


def connected():
    if os.name=='nt':return ''
    import fcntl,struct
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
            raw=fcntl.ioctl(s.fileno(),0x8915,struct.pack('256s',b'wlan0'))
            return socket.inet_ntoa(raw[20:24])
    except OSError:return ''

def write(path,text):
    tmp=path.with_suffix('.new')
    tmp.write_text(text)
    tmp.replace(path)

def autostart():
    return AUTO.read_text().strip() if AUTO.is_file() else ''

def temperature():
    try:return '%.1f °C'%(int(Path('/sys/class/thermal/thermal_zone0/temp').read_text())/1000)
    except (OSError,ValueError):return '—'

class RegionEdit:
    """Keep the draft in model pixels. Scale only input deltas and drawing."""
    def __init__(self,box,side):
        self.original=self.box=tuple(box)
        self.side=side
        self.drag=None

    def center(self):
        x,y,r,b=self.box
        w,h=r-x,b-y
        a,z=(640-w)//2,(640-h)//2
        self.box=(a,z,a+w,z+h)

    def begin(self,x,y):
        rect=roi_pixels(self.box,self.side)
        distance,corner=min(((a-x)**2+(z-y)**2,i) for i,(a,z) in enumerate(handles(rect)))
        if distance>23**2:
            if not (rect[0]<=x<=rect[2] and rect[1]<=y<=rect[3]):
                return
            corner=None
        self.drag=(x,y,self.box,corner)

    def move(self,x,y):
        start_x,start_y,(l,t,r,b),corner=self.drag
        dx=round((x-start_x)*640/self.side)
        dy=round((y-start_y)*640/self.side)
        if corner is None:
            dx=max(-l,min(640-r,dx))
            dy=max(-t,min(640-b,dy))
            self.box=(l+dx,t+dy,r+dx,b+dy)
        else:
            if corner%2:r=max(l+80,min(640,r+dx))
            else:l=max(0,min(r-80,l+dx))
            if corner>=2:b=max(t+80,min(640,b+dy))
            else:t=max(0,min(b-80,t+dy))
            self.box=(l,t,r,b)


class Panel:
    address=staticmethod(connected)
    data=DATA
    def __init__(self,disp,touch,app,image):
        self.disp,self.touch,self.app,self.image=disp,touch,app,image
        self.w,self.h=disp.width(),disp.height()
        self.held=self.last=None
        self.next=self.probe=self.confirm=self.beat=self.wifi_retry=0
        self.started=self.idle=time.monotonic()
        self.page = 'home'
        self.down = self.sleeping = False
        self.pending = None
        self.scene = None
        self.motion_at = 0
        self.preview=False
        self.viewer = None
        self.preview_box=self.editor=self.save_region=None
        self.grid=True
        self.draw_at=0
        self.last_pic=0
        self.network=False
        self.ip=''
        self.pairing=self.pair_pic=None
        self.unpair_until=0
        self.temp='—'
        self.rec=None
        self.audio=None
        self.fd=None
        self.file=self.data/'panel.json'
        try:prefs=json.loads(self.file.read_text())
        except (OSError,ValueError):prefs={}
        if not isinstance(prefs,dict):prefs={}
        def level(key, fallback):
            value = prefs.get(key)
            return value if type(value) is int and MIN_LIGHT <= value <= MAX_LIGHT else fallback
        # Legacy panels used the 15% preset as their night-mode flag.
        self.light = level('light', 60)
        self.night = prefs.get('night', self.light == 15) is True
        self.day_light = level('day_light', 60) if self.night else self.light
        self.night_light = self.light if self.night else level('night_light', 15)
        self.drag_light = None
        self.drag_screen = None
        self.delay=prefs.get('delay',30)
        if self.delay not in DELAYS:self.delay=30
        self.message=''
        self.message_until = 0

    def present(self, pic):
        self.disp.show(self.image.from_bytes(self.w,self.h,self.image.Format.FMT_RGB888,pic.tobytes()))

    def animate(self, t, force=False):
        if self.scene is None or self.sleeping or (not force and t < self.motion_at):
            return
        interval = .18 if self.night else .125
        elapsed = max(0, t-self.started)
        step = int(elapsed/interval)
        start = time.monotonic()
        self.present(self.scene.draw(step % POSES))
        # Drop late poses. Leave headroom for camera inference if display I/O is slow.
        cost = time.monotonic()-start
        self.motion_at = max(self.started+(step+1)*interval, t+cost*8)

    def show(self, *args, motion_time=None, **kw):
        if self.sleeping:
            return
        kw['night'] = self.night
        moving = motion_time is not None and args[0] in LIVE and not self.pending
        kw['animate'] = moving
        if (args,kw)==getattr(self,"cached",None):
            if moving:
                self.animate(motion_time)
            return
        pic=render(self.w,self.h,*args,**kw)
        if self.drag_light is not None and args[0] == 'settings':
            self.drag_screen = Screen(self.w, self.h, self.night, pic)
        self.scene = RockingBear(pic, self.night) if moving else None
        if moving:
            self.animate(motion_time, force=True)
        else:
            self.present(pic)
        self.cached=(args,kw)
        self.last=args

    def boot(self):
        self.disp.set_backlight(self.light)
        begin=time.monotonic()
        for i in range(24):
            if self.app.need_exit():return
            self.show('boot',phase=i/23)
            time.sleep(max(0,begin+(i+1)*.055-time.monotonic()))
        self.idle=time.monotonic()

    def draw_frame(self,t,frame,box,people,inside):
        if not self.preview or t<self.draw_at:return
        self.draw_at=max(self.draw_at+.05,t+.025) if self.draw_at else t+.05
        status='多人入镜' if people>1 else '已入镜' if inside else '检查区域' if people else '等待入镜'
        self.preview_box=tuple(box)
        editing=self.editor is not None
        if editing:
            box=self.editor.box
            status=''
        if self.message:status=self.message
        if self.viewer is not False:
            try:
                if self.viewer is None:
                    self.viewer = Viewfinder(self.image,self.w,self.h,self.night)
                self.disp.show(self.viewer.draw(frame,box,status,self.grid,editing))
                self.last_pic=t
                return
            except Exception:
                self.viewer=False
                traceback.print_exc()
        self.draw_at=t+.18
        try:
            jpg=frame.to_jpeg(75).to_bytes()
            pic=finder(self.w,self.h,jpg,box,status,self.grid,night=self.night,editing=editing)
            self.present(pic)
            self.last_pic=t
        except Exception:
            self.close_preview()
            self.next=0
            traceback.print_exc()

    def close_preview(self):
        self.preview=False
        self.viewer=self.editor=self.preview_box=None
        self.message=''

    def edit_region(self,action):
        edit=self.editor
        if action=='center':
            edit.center()
        elif action=='full':
            edit.box=(0,0,640,640)
        elif action=='discard':
            self.editor=None
        elif action=='save':
            if self.save_region is None:
                self.message='区域保存不可用'
                return
            if self.save_region(list(edit.box),edit.original):
                self.message='区域已保存'
            else:
                self.message='区域已变，请重试'
            self.editor=None
        self.draw_at=0

    def options(self, t):
        auto = autostart()
        access = self.listen_state()
        listen = ('停止听音' if access.get('active') else '撤销听音') + ' · %d 分' % (
            (access['seconds']+59)//60) if access.get('allowed') else ''
        return dict(light=self.drag_light if self.drag_light is not None else self.light,
                    delay=self.delay, ip=self.ip, listen=listen,
                    auto='已开启' if auto == 'babymind' else '其他应用' if auto else '已关闭')

    def listen_state(self):
        if self.audio is None or not isinstance(getattr(self.audio,'listen_until',None),(int,float)):
            return {}
        return self.audio.access()

    def privacy(self):
        recording = '已关闭'
        if self.rec is None:
            recording = '不可用'
        elif self.rec.enabled:
            recording = self.rec.panel_status()
        mic = self.audio.status if self.audio else 'unavailable'
        sound = {'starting':'准备中', 'on':'AI 分析中', 'stopping':'关闭中',
                 'unavailable':'不可用 · 重试'}.get(mic, '已关闭')
        if mic=='unavailable' and self.audio:
            sound = self.audio.stage+' · 重试'
        if self.audio and self.audio.cue_enabled is False and mic != 'unavailable':
            sound = '已关闭'
        return recording, sound

    def preference(self, field, value):
        night = value if field == 'night' else self.night
        light = self.night_light if night else self.day_light
        if field == 'light':
            light = value
        delay = value if field == 'delay' else self.delay
        day = self.day_light if night else light
        dim = light if night else self.night_light
        prefs = dict(light=light, delay=delay, night=night, day_light=day, night_light=dim)
        write(self.file, json.dumps(prefs))
        if light != self.light and self.drag_light is None:
            self.disp.set_backlight(light)
        self.light, self.delay = light, delay
        self.night, self.day_light, self.night_light = night, day, dim

    def slide(self, x, pressed, t):
        """Preview against hardware on contact. Commit just once on release."""
        try:
            if pressed:
                value = light_at(self.w, self.h, x)
                if value != self.drag_light:
                    self.disp.set_backlight(value)
                    self.drag_light = value
                    if self.drag_screen is not None and t < self.next:
                        self.drag_screen.brightness(value)
                        self.present(self.drag_screen.im)
                        self.cached = None
                    else:
                        self.next = 0
            else:
                if self.drag_light != self.light:
                    self.preference('light', self.drag_light)
                self.drag_screen = self.drag_light = None
        except OSError:
            self.drag_screen = self.drag_light = None
            try:
                self.disp.set_backlight(self.light)
            except OSError:
                pass
            self.message, self.message_until = '亮度设置失败', t+3
            self.next = 0

    def change(self, action, t):
        self.message = ''
        if action=='pair' and self.pairing:
            if not self.ip or not self.network:
                self.message='请先连接无线网络'
                return
            try:
                from PIL import Image
                from qrcodegen import QrCode
                code=QrCode.encode_text(self.pairing.start(self.ip),QrCode.Ecc.MEDIUM)
                size=code.get_size()+8
                scale=min(self.w-40,self.h-180)//size
                img=Image.new('L',(size,size),255)
                for y in range(size-8):
                    for x in range(size-8):
                        if code.get_module(x,y):img.putpixel((x+4,y+4),0)
                self.pair_pic=img.resize((size*scale,size*scale),Image.NEAREST).convert('RGB')
                self.unpair_until=0
                self.page='pairing'
            except Exception:
                self.pairing.close()
                self.message='无法生成配对码，请检查网络和证书'
        elif action=='unpair' and self.page=='pairing':
            if self.unpair_until-4.5<t<self.unpair_until:
                self.pairing.revoke()
                self.message='已解除扫码配对'
            else:self.unpair_until=t+5
        elif action=='pair_back' and self.pairing:
            self.pairing.close()
            self.pair_pic=None
            self.page='settings'
        elif action in PAGES:
            self.page = action
        elif action == 'theme':
            self.preference('night', not self.night)
        elif isinstance(action, tuple):
            self.preference(*action)
        elif action == 'auto':
            old = autostart()
            if old == 'babymind':
                AUTO.unlink()
            elif not old:
                write(AUTO, 'babymind')
            else:
                self.message = '请到系统设置切换'
        elif action == 'preview':
            self.viewer=self.editor=self.preview_box=None
            self.preview = self.grid = True
            self.scene = None
            self.draw_at = self.last_pic = 0
            self.cached = None
        elif action == 'back':
            self.close_preview()
        elif action == 'edit' and self.preview_box is not None:
            self.editor=RegionEdit(self.preview_box,min(self.w,self.h))
            self.draw_at=0
        elif self.editor is not None:
            self.edit_region(action)
        elif action == 'grid':
            self.grid = not self.grid
            self.draw_at = 0
        elif action == 'record' and self.rec is not None:
            self.pending = ('record', self.rec.enabled)
            self.confirm = t+CONFIRM_SECONDS
        elif action == 'listen' and self.audio is not None:
            if self.listen_state().get('allowed'):
                self.audio.permit(False)
            elif self.audio.status!='stopping':
                self.pending = ('listen', False)
                self.confirm = t+CONFIRM_SECONDS
        elif action == 'mic' and self.audio is not None:
            if self.audio.status in ('on', 'starting', 'stopping') and self.audio.cue_enabled is not False:
                self.audio.disable(wait=False)
            else:
                self.pending = ('mic', False)
                self.confirm = t+CONFIRM_SECONDS
        elif action == 'confirm' and self.pending:
            kind, prior = self.pending
            self.pending = None
            if t >= self.confirm:
                return
            if kind == 'record':
                # A paired viewer may have changed the recorder during the prompt.
                if self.rec.enabled == prior:
                    self.rec.control(dict(op='off' if prior else 'on', consent=True))
            elif kind=='listen':
                self.audio.permit(True)
            elif self.audio.status in ('off', 'unavailable') or self.audio.cue_enabled is False:
                self.audio.enable()
        elif action == 'cancel':
            self.pending = None

    def wake(self):
        if self.sleeping:
            self.disp.set_backlight_on(0,True)
            self.disp.set_backlight(self.light)
            self.sleeping = False
            self.cached = None
            self.next = 0

    def exit_requested(self, t, controls=False):
        if self.app.need_exit():
            return True
        x, y, pressed = self.touch.read()
        first = pressed and not self.down
        self.down = pressed
        if controls and self.drag_light is not None:
            self.idle = t
            self.slide(x, pressed, t)
            return False
        if controls and self.editor is not None and self.editor.drag is not None:
            if pressed:
                self.idle=t
                self.editor.move(x,y)
            else:
                self.editor.drag=None
            return False
        if not pressed:
            if self.held is not None:
                self.next = 0
            self.held = None
            return False
        self.idle = t
        if self.sleeping:
            self.wake()
            return False  # Further samples are ignored until a new press.
        if controls and self.last and self.last[0] in ('boot', 'retry', 'loading', 'camera'):
            return False
        page = ('error' if not controls else 'region' if self.editor else 'finder' if self.preview else
                'confirm' if self.pending else self.page)
        if page=='region' and first and 0<=x<self.editor.side and 0<=y<self.editor.side:
            self.editor.begin(x,y)
            self.message=''
            return False
        action = hit(self.w, self.h, page, x, y)
        if action == 'exit' and (first or self.held is not None):
            if first:
                self.held = t
                self.next = 0
            return t-self.held >= 1.2
        if self.held is not None:
            self.held = None
            self.next = 0
        if not first:
            return False
        self.next = 0
        if action == 'brightness':
            self.message = ''
            self.slide(x, True, t)
            return False
        if self.pending:
            # Do not pass a timed-out confirmation tap through to the home keys.
            if t >= self.confirm or action != 'confirm':
                self.pending = None
                return False
            if t < self.confirm-CONFIRM_SECONDS+.35:
                return False  # Ignore a bounce on the opening tap.
        try:
            self.change(action, t)
        except OSError:
            self.message = '设置保存失败'
        if self.message:
            self.message_until = t+3
        return False

    def update(self,t,state,server):
        if self.fd is not None and t>=self.beat:
            os.write(self.fd,b'.');self.beat=t+2
        if self.exit_requested(t,True):
            self.wake();self.show('closing')
            return True
        if t<self.next:
            if not self.delay or t-self.idle < self.delay:
                self.animate(t)
            return False
        self.next = t + (.12 if self.held is not None else .5)
        if t >= self.confirm:
            self.pending = None
        if self.message and t >= self.message_until:
            self.message = ''
        if t>=self.probe:
            self.ip=connected()
            self.network=bool(server and self.ip)
            self.temp=temperature()
            self.probe=t+4
            if not self.ip and t>self.started+25 and t>=self.wifi_retry:
                self.wifi_retry=t+45
                try:
                    cmd=['wpa_cli','-i','wlan0']
                    if b'wpa_state=DISCONNECTED' in subprocess.check_output(cmd+['status'],timeout=1):
                        subprocess.run(cmd+['reconnect'],timeout=1,stdout=subprocess.DEVNULL)
                except (OSError,subprocess.SubprocessError):pass
        if self.preview:
            if t-self.idle<120:
                if t-self.last_pic>1:
                    pic=finder(self.w,self.h,None,None,'连接中',self.grid,night=self.night,editing=bool(self.editor))
                    self.present(pic)
                return False
            self.close_preview()
        if self.delay and t-self.idle>=self.delay:
            if not self.sleeping:
                self.disp.set_backlight_off(0,True)
                self.sleeping=True
                if self.pairing:self.pairing.close()
                self.pair_pic=None
                self.scene = None
                self.page = 'home'
                self.message = ''
                self.pending = None
            return False
        # Match the camera's local day boundary used in daily.py and history().
        clock = time.strftime('%H:%M', time.gmtime(time.time()+28800))
        network = '局域网可用' if self.network else '离线模式'
        access = self.listen_state()
        if access.get('allowed'):
            network = '电脑听音中' if access['active'] else '已允许听音'
        seconds = max(0, int(t-self.started))
        elapsed = '%02d:%02d' % (seconds//3600, seconds//60%60)
        if self.page=='pairing':
            left=self.pairing.until-t
            if left>0 and self.network:
                self.show('pairing',options=(self.pair_pic,int(left+.99),self.unpair_until>t,len(self.pairing.keys)))
                return False
            if not self.message:
                self.message='配对码已过期' if self.pairing.until else '配对完成'
                self.message_until=t+3
            self.pairing.close()
            self.pair_pic=None
            self.page='settings'
        if self.page == 'settings':
            metrics = (elapsed, self.temp, '%.1f FPS' % state.get('fps', 0))
            progress = min(1, (t-self.held)/1.2) if self.held is not None else 0
            self.show('settings', '', network, clock=clock, options=self.options(t), metrics=metrics,
                      message=self.message, hold=progress, pending=self.pending)
            return False
        if self.page == 'activity':
            today, recent = activity_rows(state)
            self.show('activity', '', network, clock=clock, today=today, recent=recent,
                      message=self.message)
            return False
        if not state and t-self.started<6:return False
        key='lost' if t-state.get('tick',-100)>2 else 'live' if state.get('inside') else 'wait'
        score=state.get('obs',{}).get('score')
        activity='正在观察' if score is None else '安静' if score<13 else '轻微活动' if score<36 else '活跃'
        detail=activity+'   ·   本机分析' if key=='live' else ''
        obs=state.get('obs',{})
        if key=='live' and obs.get('track')=='retained':
            detail=activity+'   ·   多人跟踪中'
        if key=='wait' and obs.get('track') in ('ambiguous','changed','acquiring'):
            detail='目标待确认 · 暂停计数'
        if key!='lost':
            flags = obs.get('flags',())
            for flag in (('sound',) if 'sound' in flags else flags):
                if flag in CUES:
                    key,detail='check',CUES[flag]
                    break
        self.show(key, detail, network, clock=clock, metrics=(elapsed,), motion_time=t,
                  privacy=self.privacy(), pending=self.pending, message=self.message)
        return False

def worker(fd,attempt):
    from maix import display,touchscreen,app,image
    panel=Panel(display.Display(),touchscreen.TouchScreen(),app,image)
    panel.fd=fd
    original=panel.disp.get_backlight()
    # Load this release's matching services first. DATA holds only runtime state.
    sys.path.insert(0,str(HERE))
    try:
        if not attempt:panel.boot()
        else:panel.show('retry')
        if app.need_exit():return 0
        try:
            import cv2  # Load before capture, not on the first preview tap.
        except ImportError:
            pass
        runpy.run_path(str(HERE/'service.py'),init_globals={'device_panel':panel})
        return 0
    except Exception as exc:
        traceback.print_exc()
        if not isinstance(exc,BlockingIOError) and attempt<3:return 1
        panel.wake()
        panel.close_preview()
        panel.pending = panel.held = None
        panel.show('busy' if isinstance(exc,BlockingIOError) else 'error','','','长按返回桌面')
        while not panel.exit_requested(time.monotonic()):
            os.write(fd,b'.');time.sleep(.25)
        return 0
    finally:
        panel.wake()
        panel.disp.set_backlight(original)

def supervise():
    import select
    attempt=0
    while attempt<=3:
        r,w=os.pipe()
        start=time.monotonic()
        proc=subprocess.Popen([sys.executable,str(HERE/'main.py'),'--worker',str(w),str(attempt)],pass_fds=(w,))
        os.close(w)
        def finish(signum,frame):
            if proc.poll() is None:proc.terminate()
            raise SystemExit(0)
        signal.signal(signal.SIGTERM,finish)
        try:
            while proc.poll() is None:
                if not select.select([r],[],[],40)[0]:
                    proc.terminate()
                    try:proc.wait(5)
                    except subprocess.TimeoutExpired:proc.kill()
                    break
                if not os.read(r,256):break
            if proc.wait()==0:return
        finally:os.close(r)
        attempt=1 if time.monotonic()-start>180 else attempt+1
        if attempt<=3:time.sleep(2**attempt)

if __name__=='__main__':
    if len(sys.argv)==4 and sys.argv[1]=='--worker':
        sys.exit(worker(int(sys.argv[2]),int(sys.argv[3])))
    supervise()


