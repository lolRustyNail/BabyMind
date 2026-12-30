import json, time, ssl, secrets, sqlite3, threading, os, fcntl
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from watch import Watch, light_grid
from sound import Audio
import feed
from pairing import Pairing

panel=globals().get('device_panel')
os.chdir(panel.data if panel else Path(__file__).resolve().parent)
lock=open('running','w')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
Path('pid').write_text(str(os.getpid()))
stop=Path('stop')
stop.unlink(missing_ok=True)
token=Path('token').read_text().strip()
assert len(token)>=32
db=sqlite3.connect('events.db')
db.executescript('CREATE TABLE IF NOT EXISTS events(ts INTEGER,kind TEXT); CREATE INDEX IF NOT EXISTS bytime ON events(ts);')
page=(Path(__file__).resolve().parent/'index.html').read_bytes()
import base64,daily,shutil
from clips import Recorder,clip_path
from speaker import Speaker,MAX_BYTES as AUDIO_MAX_BYTES,DEFAULT_VOLUME as AUDIO_DEFAULT_VOL
import carelog
recorder=Recorder()
audio_cue=Audio()
speaker=Speaker()
pairing=Pairing()
if panel:
    panel.pairing=pairing
    panel.rec=recorder
    panel.audio=audio_cue
daily.init(db)
carelog.init('care.db')
state={}
video_until=0
preview=None
roi_path=Path('roi.json')
def valid_box(data):
    return (isinstance(data,list) and len(data)==4 and all(type(v)==int and 0<=v<=640 for v in data)
            and min(data[2]-data[0],data[3]-data[1])>=80)
try:region=json.loads(roi_path.read_text())
except (OSError,ValueError):region=None
if not valid_box(region):region=[0,0,640,640]
roi_lock=threading.Lock()
revision=0

def save_region(data,expected=None):
    """The touchscreen and web viewer commit through the same atomic update."""
    global region,revision
    if not valid_box(data):raise ValueError
    with roi_lock:
        if expected is not None and tuple(region)!=expected:
            return False
        tmp=roi_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data))
        tmp.replace(roi_path)
        region=list(data)
        revision+=1
        return True

if panel:panel.save_region=save_region

def authorized(h):
    header=h.headers.get('Authorization','')
    return secrets.compare_digest(header.encode(),('Bearer '+token).encode()) or bool(
        globals().get('pairing') and pairing.matches(header))

def tab5_preview(t):
    global video_until
    video_until=t+.7
    return preview

closing=threading.Event()

def history():
    now=int(time.time())
    day=now-(now+28800)%86400
    db.execute('DELETE FROM events WHERE ts<?',(now-7*86400,))
    db.commit()
    return dict(today=dict(db.execute('SELECT kind,count(*) FROM events WHERE ts>=? GROUP BY kind',(day,))),
        recent=db.execute('SELECT ts,kind FROM events ORDER BY ts DESC,rowid DESC LIMIT 80').fetchall(),
        trend=list(reversed(db.execute('SELECT ts/60,count(*) FROM events WHERE kind="body" AND ts>=? GROUP BY ts/60 ORDER BY ts DESC',(now-now%60-59*60,)).fetchall())))
class Handler(BaseHTTPRequestHandler):
    disable_nagle_algorithm=True
    def handle_one_request(self):
        # Only opt into a persistent response after authenticating each request.
        self.protocol_version='HTTP/1.0'
        return super().handle_one_request()
    def log_message(self,*args):pass
    def send_json(self,payload,code=200):
        out=json.dumps(payload).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(out)))
        self.end_headers()
        self.wfile.write(out)
    def do_POST(self):
        if self.path=='/pair':
            if self.headers.get('Content-Length')!='32' or self.headers.get('Transfer-Encoding'):
                return self.send_error(400)
            key=pairing.redeem(self.rfile.read(32))
            if not key:return self.send_error(403)
            return self.send_json(dict(key=key))
        if not authorized(self):
            self.send_error(403)
            return
        if self.path=='/audio/listen':
            # The grant can only originate on the touchscreen. No history or pre-roll.
            if self.headers.get('Content-Length')!='0':
                self.send_error(400)
                return
            try:receiver=audio_cue.subscribe()
            except PermissionError:
                self.send_error(409)
                return
            except BlockingIOError:
                self.send_error(423)
                return
            try:
                self.send_response(200)
                self.send_header('Content-Type','application/octet-stream')
                self.send_header('Cache-Control','no-store')
                self.send_header('Connection','close')
                self.end_headers()
                self.close_connection=True
                for pcm in audio_cue.frames(receiver):
                    if not authorized(self):break
                    if closing.is_set():break
                    self.wfile.write(pcm)
            finally:audio_cue.unsubscribe(receiver)
            return
        if self.path=='/audio/intercom':
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=12000:raise ValueError
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):raise ValueError
                result=speaker.intercom(data)
            except (ValueError,TypeError):
                self.send_error(400)
                return
            except (BlockingIOError,LookupError):
                self.send_error(409)
                return
            if self.request_version=='HTTP/1.1' and self.headers.get('Connection','').lower()=='keep-alive':
                self.close_connection=False
                self.protocol_version='HTTP/1.1'
            self.send_json(result)
            return
        if self.path=='/care':
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=4096:raise ValueError
                payload=carelog.call('POST','/care',None,json.loads(self.rfile.read(n)))
            except ValueError:
                self.send_error(400)
                return
            except LookupError:
                self.send_error(404)
                return
            self.send_json(payload)
            return
        if self.path=='/audio/play':
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 44<=n<=AUDIO_MAX_BYTES:raise ValueError('音频文件大小超出限制。')
                vol_raw=self.headers.get('X-Volume',str(AUDIO_DEFAULT_VOL))
                vol=max(0,min(100,int(vol_raw)))
                payload=speaker.play(self.rfile.read(n),volume=vol)
            except (ValueError,TypeError) as exc:
                self.send_json({'error':str(exc)[:120] or '无效音频'},400)
                return
            self.send_json(payload)
            return
        if self.path=='/audio/stop':
            self.send_json(speaker.stop())
            return
        if self.path not in ('/roi','/reports','/record','/ask'):
            self.send_error(403)
            return
        try:
            n=int(self.headers.get('Content-Length','0'))
            if self.path=='/ask':
                from questions import answer
                if not 0<n<=1024:raise ValueError
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):raise ValueError
                out=json.dumps(answer(data,recorder.listing()['items'])).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(out)))
                self.send_header('Cache-Control','no-store')
                self.end_headers()
                self.wfile.write(out)
                return
            if not 0<n<=256:raise ValueError
            data=json.loads(self.rfile.read(n))
            if self.path=='/roi':
                save_region(data)
            elif self.path=='/record':
                if not isinstance(data,dict):raise ValueError
                recorder.control(data)
            else:daily.publish(data)
        except (ValueError,KeyError,TypeError):
            self.send_error(400)
            return
        self.send_response(204)
        self.end_headers()
    def do_GET(self):
        if self.path=='/stream' and authorized(self):
            return feed.desktop(self,tab5_preview,closing.is_set,authorized)
        global video_until
        if self.path=='/tab5':
            feed.stream(self,tab5_preview,closing.is_set)
            return
        if self.path=='/':
            body=page
            mime='text/html; charset=utf-8'
        elif clip_path(self.path) and authorized(self):
            try:f=recorder.open(self.path)
            except FileNotFoundError:
                self.send_error(404)
                return
            with f:
                self.send_response(200)
                self.send_header('Content-Type','application/octet-stream')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(os.fstat(f.fileno()).st_size))
                self.end_headers()
                shutil.copyfileobj(f,self.wfile,65536)
            return
        elif self.path=='/clips' and authorized(self):
            body=json.dumps(recorder.listing()).encode()
            mime='application/json'
        elif self.path.startswith('/care') and authorized(self):
            parts=urlsplit(self.path)
            try:
                body=json.dumps(carelog.call('GET',parts.path,parse_qs(parts.query),None)).encode()
            except ValueError:
                self.send_error(400)
                return
            mime='application/json'
        elif self.path=='/audio/status' and authorized(self):
            body=json.dumps(dict(speaker.status(),listen=audio_cue.access())).encode()
            mime='application/json'
        elif self.path in ('/state','/live','/reports','/health','/pose','/preview') and authorized(self):
            if self.path=='/reports':
                payload=daily.summaries()
            else:
                snap=state
                if self.path=='/health':
                    snap={k:snap[k] for k in ('tick','fps','version','thumbnail_ok') if k in snap}
                elif self.path in ('/live','/preview'):
                    video_until=time.monotonic()+.7
                    cached=preview
                    if cached and time.monotonic()-cached['tick']<.4:snap=cached
                if self.path in ('/pose','/preview'):
                    snap=feed.watch_sample(snap,self.path=='/preview')
                    if (self.request_version=='HTTP/1.1' and self.headers.get('Connection','').lower()=='keep-alive'
                            and self.headers.get('Content-Length','0')=='0' and not self.headers.get('Transfer-Encoding')):
                        self.protocol_version='HTTP/1.1'
                        self.close_connection=False
                payload=dict(snap,age=time.monotonic()-snap.get('tick',0))
            body=json.dumps(payload).encode()
            mime='application/json'
        else:
            self.send_error(403)
            return
        self.send_response(200)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
class Server(ThreadingHTTPServer):
    def handle_error(self,request,client_address):
        import sys
        if not isinstance(sys.exc_info()[1],(ConnectionError,ssl.SSLError,TimeoutError)):
            super().handle_error(request,client_address)
    def get_request(self):
        sock,addr=super().get_request()
        sock.settimeout(3)
        return ctx.wrap_socket(sock,server_side=True,do_handshake_on_connect=False),addr
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
ctx.load_cert_chain('cert.pem','key.pem')
def start_server(address):
    if not address:return None
    try:
        srv=Server((address,8843),Handler)
    except OSError as exc:
        import errno
        if panel and exc.errno==errno.EADDRNOTAVAIL:
            return None
        raise
    threading.Thread(target=srv.serve_forever,daemon=True).start()
    return srv
from maix import nn,camera,image
from tracking import pose_640
if panel:panel.show('loading')
pose_path = '/root/models/yolo11n_pose.mud' if Path('use-stock').is_file() else '/root/babymind-b-1218/640/b.mud'
model=nn.YOLO11(model=pose_path,dual_buff=False)
mw, mh = model.input_width(), model.input_height()
if panel:panel.show('camera')
cam=camera.Camera(640,640,model.input_format())

def standalone_address():
    # Bind only to this board's WLAN address when running without the front panel.
    import socket, struct
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            raw=fcntl.ioctl(sock.fileno(),0x8915,struct.pack('256s',b'wlan0'))
            return socket.inet_ntoa(raw[20:24])
    except OSError:
        return ''

server=start_server(panel.address() if panel else standalone_address())
retry_at=time.monotonic()+5
watch=Watch(region)
hist=history()
last=minute=0
start=time.monotonic()
fps=frames=0
print('ready',flush=True)
last_wall=int(time.time())
prev=start
tracked=0
last_save=last_jpg=0
box,seen_revision=region,revision
grid_at=0
thumbnail_ok=False
frame=None
last_frame=time.monotonic()
while not stop.exists():
    if panel:
        tick=time.monotonic()
        if tick>=retry_at:
            retry_at=tick+5
            address=panel.address()
            if server and address!=server.server_address[0]:
                server.shutdown()
                server.server_close()
                server=None
            if server is None:server=start_server(address)
        if panel.update(tick,state,server is not None):break
    frame=cam.read()
    if frame is None:
        if panel and time.monotonic()-last_frame>10:raise RuntimeError('camera stalled')
        time.sleep(.01)
        continue
    last_frame=time.monotonic()
    inference = frame if (mw,mh)==(640,640) else frame.resize(mw,mh,image.Fit.FIT_FILL)
    objs=model.detect(inference,conf_th=.35,iou_th=.45,keypoint_th=.5)
    poses=[pose_640(list(o.points),mw,mh) for o in objs]
    t=time.monotonic()
    now=int(time.time())
    if seen_revision!=revision:
        with roi_lock:
            box,seen_revision=region,revision
        watch=Watch(box)
        preview=None
    grid=None
    if t>=grid_at:
        try:
            grid=light_grid(frame.resize(16,16).to_bytes())
            thumbnail_ok=True
            grid_at=t+.45
        except Exception:
            thumbnail_ok=False
            grid_at=t+10
    seconds=audio_cue.sample(time.monotonic())
    sample,events=watch.update(t,poses,grid,seconds>0)
    cue_status=audio_cue.status if audio_cue.cue_enabled else 'off'
    sample['obs'].update(audio=cue_status,sound_seconds=seconds,audio_model='cry-esc10-v1')
    if audio_cue.status=='unavailable':
        sample['obs']['audio_error']=audio_cue.stage+' '+audio_cue.failure
    if panel and panel.preview:panel.draw_frame(t,frame,box,len(objs),sample['inside'])
    recorder.update(t,now,events,sample['obs'],lambda:frame.to_jpeg(70).to_bytes())
    if sample['inside']:tracked+=min(.15,t-prev)
    prev=t
    if t-last_save>=15 or daily.day(now)!=daily.day(last_wall):
        daily.save(db,last_wall,tracked)
        tracked=0
        last_save=t
    last_wall=now
    if events:
        db.executemany('INSERT INTO events VALUES(?,?)',[(now,k) for k in events])
    if events or now//60!=minute:
        hist=history()
        minute=now//60
    frames+=1
    if t-start>=1:
        fps=round(frames/(t-start),1)
        start=t
        frames=0
    if t-last>=.075:
        state=dict(hist,tick=t,now=now,fps=fps,version='0.3.12',thumbnail_ok=thumbnail_ok,**sample)
        last=t
        if t<video_until and t-last_jpg>=.075:
            pts_out=poses[:3]
            preview=dict(state,jpg=base64.b64encode(frame.to_jpeg(75).to_bytes()).decode(),poses=pts_out)
            last_jpg=t
        elif t>=video_until:preview=None

daily.save(db,last_wall,tracked)
closing.set()
audio_cue.disable()
speaker.stop()
recorder.control({'op':'off'})
recorder.jobs.join()
if server:
    server.shutdown()
    server.server_close()
db.close()
del frame,cam,model
print('stopped',flush=True)


