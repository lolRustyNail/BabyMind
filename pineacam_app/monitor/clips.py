"""Session-only opt-in recorder. Disk writes use a bounded background queue."""
import base64,json,os,queue,re,secrets,shutil,threading,time
from collections import deque
from pathlib import Path
if __package__:
    from .watch import RECORD
else:
    from watch import RECORD

def clip_path(path):
    return bool(re.fullmatch(r'/clip/[0-9a-f]{16}',path))

class Recorder:
    def __init__(self,folder='clips'):
        self.root=Path(folder)
        self.root.mkdir(mode=0o700,exist_ok=True)
        self.lock=threading.RLock()
        self.jobs=queue.Queue(2)
        self.items={}
        self.error=''
        self.enabled=False
        self.generation=0
        self.reset()
        for f in self.root.glob('*.clip'):
            try:
                with f.open('rb') as r:meta=json.loads(r.readline(4096))
                if f.stem==meta['id']:self.items[f.stem]=meta
            except (OSError,ValueError,KeyError):continue
        for f in self.root.glob('*.part'):f.unlink(missing_ok=True)
        self.trim()
        threading.Thread(target=self.worker,daemon=True).start()

    def reset(self):
        self.first_sample=True
        self.saved=0
        self.frames=deque(maxlen=82)
        self.pending=[]
        self.heads=deque()
        self.since={}
        self.last={}
        self.manual=False
        self.next=0

    def trim(self):
        self.clean=time.monotonic()+60
        total=0
        for i,m in enumerate(sorted(self.items.values(),key=lambda x:-x['ts'])):
            path=self.root/(m['id']+'.clip')
            total+=path.stat().st_size
            if i>=80 or total>512*1024**2 or m['ts']<time.time()-604800:
                path.unlink(missing_ok=True)
                del self.items[m['id']]

    def control(self,data):
        with self.lock:
            op=data.get('op')
            if op in ('on','off'):
                if op=='on' and data.get('consent') is not True:raise ValueError()
                if self.enabled!=(op=='on'):
                    self.enabled=op=='on'
                    self.generation+=1
                    self.reset()
                    self.error=''
            elif op=='mark' and self.enabled:self.manual=True
            elif op=='delete' and data.get('id') in self.items:
                key=data['id']
                (self.root/(key+'.clip')).unlink(missing_ok=True)
                del self.items[key]
            else:raise ValueError()

    def listing(self):
        with self.lock:
            return dict(enabled=self.enabled,pending=len(self.pending)+self.jobs.unfinished_tasks,
                        error=self.error,items=sorted(self.items.values(),key=lambda x:-x['ts']))

    def panel_status(self):
        with self.lock:
            if not self.enabled:return '已关闭'
            if self.error:
                return {'disk':'存储异常','jpeg':'编码异常','busy':'队列已满'}.get(self.error,'保存异常')
            if self.pending:return '正在录制'
            if self.jobs.unfinished_tasks:return '保存中'
            return f'本次已存 {self.saved} 段' if self.saved else '等待触发'

    def open(self,path):
        with self.lock:
            if not clip_path(path) or path[6:] not in self.items:raise FileNotFoundError()
            return (self.root/(path[6:]+'.clip')).open('rb')

    def worker(self):
        while True:
            generation,meta,frames=self.jobs.get()
            f=self.root/(meta['id']+'.part')
            try:
                if shutil.disk_usage(self.root).free<128*1024**2:raise OSError()
                with f.open('wb') as w:
                    w.write(json.dumps(meta).encode()+b'\n')
                    for offset,jpg in frames:
                        if generation!=self.generation:break
                        w.write(str(offset).encode()+b' '+base64.b64encode(jpg)+b'\n')
                with self.lock:
                    if generation==self.generation:
                        f.replace(f.with_suffix('.clip'))
                        self.items[meta['id']]=meta
                        self.saved+=1
                        self.trim()
            except OSError:self.error='disk'
            finally:
                try:f.unlink(missing_ok=True)
                except OSError:self.error='disk'
                self.jobs.task_done()

    def update(self,t,stamp,events,obs,capture):
        with self.lock:
            if time.monotonic()>=self.clean:
                try:self.trim()
                except OSError:self.error='disk'
            if not self.enabled:return
            if t>=self.next:
                self.next=t+.20
                try:
                    jpg=capture()
                    if not jpg or len(jpg)>180000:raise ValueError()
                    self.frames.append((t,jpg))
                except Exception:self.error='jpeg'
            if 'head' in events:self.heads.append(t)
            while self.heads and t-self.heads[0]>8:self.heads.popleft()
            # Watch emits an edge once. A warning can predate local consent.
            active_flags = obs.get('flags', ()) if self.first_sample else ()
            triggers=[k for k in RECORD if k in events or k in active_flags]
            self.first_sample=False
            if len(self.heads)>=3:
                triggers.append('turns')
                self.heads.clear()
            for k,active,delay in [('burst',(obs['score'] or 0)>=55,.6),
                                   ('hidden','flags' not in obs and obs['face']=='lost',3)]:
                if not active:self.since.pop(k,None)
                elif t-self.since.setdefault(k,t)>=delay:
                    triggers.append(k)
                    self.since[k]=float('inf')
            triggers=[k for k in triggers if t-self.last.get(k,-100)>15]
            if self.manual:
                self.manual=False
                if t-self.last.get('manual',-100)>=2:triggers.append('manual')
            if triggers:
                self.last.update(dict.fromkeys(triggers,t))
                self.pending.append((t,stamp,triggers))
            while self.pending and t>=self.pending[0][0]+10:
                at,ts,why=self.pending.pop(0)
                frames=[(round((u-at)*1000),jpg) for u,jpg in self.frames if at-5<=u<=at+10]
                if not frames:
                    self.error='jpeg'
                    continue
                meta=dict(id=secrets.token_hex(8),ts=ts,why=why,first=frames[0][0],last=frames[-1][0],count=len(frames))
                try:self.jobs.put_nowait((self.generation,meta,frames))
                except queue.Full:self.error='busy'
            keep=self.pending[0][0] if self.pending else t
            while self.frames and self.frames[0][0]<keep-5:self.frames.popleft()

