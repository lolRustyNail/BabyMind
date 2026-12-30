"""Local vocalisation cue and a separate, temporary opt-in for paired listening.

The classifier runs inside the capture process. It cannot identify a speaker.
"""
from array import array
from collections import deque
import json
import select
import socket
import queue
import struct
import subprocess
import sys
import threading
import time


def pitch(pcm):
    # One 40 ms 16 kHz mono chunk, downsampled after a moving average.
    values=array('h',pcm)
    if len(values)!=640:
        raise ValueError('Expected 640 mono samples')
    mean=sum(values)/640
    wave=[(values[i]+values[i+1]+values[i+2]+values[i+3])*.25-mean for i in range(0,640,4)]
    power=sum(v*v for v in wave)
    if power < 160*390**2:
        return None
    scores={}
    for lag in range(4,26):
        a,b=wave[:-lag],wave[lag:]
        denom=power-.5*(sum(v*v for v in wave[:lag])+sum(v*v for v in wave[-lag:]))
        scores[lag]=sum(x*y for x,y in zip(a,b))/max(denom,1)
    for i in range(5,15):
        s=scores[i]
        if s>.68 and s>=scores[i-1] and s>scores[i+1] and s>=max(scores.values())-.14:
            frac=.5*(scores[i-1]-scores[i+1])/(scores[i-1]-2*s+scores[i+1])
            return round(4000/(i+frac))
    return None


class Voice:
    def __init__(self):
        self.window=deque(maxlen=70)
        self.last=12
        self.since=None
        self.duration=0

    def feed(self,pcm):
        f=pitch(pcm)
        self.window.append(f)
        values=sorted(v for v in self.window if v is not None)
        self.last=0 if f else self.last+1
        if self.last>=12:
            self.window.clear()
            self.since=None
        if f and self.since is None:
            self.since=0
        if self.since is not None:self.since+=1
        voiced=(len(values)>=46 and self.last<12 and
                values[-6]-values[5] >= .08*values[len(values)//2])
        self.duration=round((self.since or 0)*.04,1) if voiced else 0
        return self.duration


def _capture(channel, with_pcm=False, analyse=True):
    """Only the child opens Maix audio. The peer closes its socket to stop."""
    source=None
    stage='启动失败'
    try:
        from maix import audio
        if select.select([channel],[],[],0)[0]:
            if analyse or channel.recv(1)!=b'A':return
            analyse=True
        source=audio.Recorder('',16000,audio.Format.FMT_S16_LE,1,True)
        stage='格式异常'
        if source.sample_rate()!=16000 or source.channel()!=1:
            raise ValueError('Unexpected audio format')
        if __package__:
            from .cry import Cry
        else:
            from cry import Cry
        voice=Cry() if analyse else None
        buf=bytearray()
        last_data=time.monotonic()
        while True:
            if select.select([channel],[],[],0)[0]:
                if channel.recv(1)!=b'A':return
                voice=Cry()
            stage='采样中断'
            data=source.record(80)
            if not data:
                if time.monotonic()-last_data>=2:
                    raise TimeoutError('No samples')
                time.sleep(.02)
                continue
            last_data=time.monotonic()
            stage='分析异常'
            buf.extend(data)
            if len(buf)<1280:
                continue
            samples=bytes(buf[:min(5120,len(buf)//1280*1280)]) if with_pcm else None
            while len(buf)>=1280:
                seconds=voice.feed(buf[:1280]) if voice else 0
                del buf[:1280]
            if samples:
                channel.send(b'P'+struct.pack('<dd',last_data,seconds)+samples)
            else:
                channel.send(json.dumps([last_data,seconds]).encode())
    except (BrokenPipeError, ConnectionResetError):
        pass
    except Exception as exc:
        try:channel.send(json.dumps([stage,type(exc).__name__]).encode())
        except OSError:pass
    finally:
        if source is not None:
            try:source.finish()
            except Exception:pass


class Audio:
    """Start only after an explicit, local, session-only confirmation."""
    def __init__(self):
        self.stop=threading.Event()
        self.thread=None
        self.status='off'
        self.seconds=0
        self.updated=0
        self.failure=''
        self.stage=''
        self.cue_enabled=False
        self.listen_until=0
        self._receiver=None
        self._guard=threading.Lock()

    def enable(self,listen_only=False):
        if not listen_only:self.cue_enabled=True
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.failure=''
        self.stage='启动失败'
        self.seconds=self.updated=0
        self.status='starting'
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def disable(self,wait=True):
        self.cue_enabled=False
        self._disconnect()
        self.status='stopping'
        self.stop.set()
        self.seconds=0
        if wait and self.thread:self.thread.join(1.5)
        if not self.thread or not self.thread.is_alive():self.status='off'

    def _disconnect(self):
        with self._guard:
            self.listen_until=0
            self._receiver=None

    def permit(self,enabled):
        """Touchscreen only. A paired client cannot extend this grant."""
        if not enabled:
            self._disconnect()
            if not self.cue_enabled:self.disable(wait=False)
        elif self.status!='stopping':
            self.listen_until=time.monotonic()+900
            self.enable(listen_only=True)

    def access(self):
        with self._guard:
            left=max(0,self.listen_until-time.monotonic())
            return dict(allowed=left>0, active=left>0 and self._receiver is not None,
                        seconds=int(left+.99), mic=self.status)

    def subscribe(self):
        with self._guard:
            if self.status!='on' or time.monotonic()>=self.listen_until:
                raise PermissionError()
            if self._receiver is not None:raise BlockingIOError()
            self._receiver=queue.Queue(maxsize=4)
            return self._receiver

    def unsubscribe(self,receiver):
        with self._guard:
            if self._receiver is receiver:self._receiver=None

    def frames(self,receiver):
        while receiver is self._receiver and time.monotonic()<self.listen_until:
            try:data=receiver.get(timeout=.2)
            except queue.Empty:continue
            if receiver is not self._receiver or time.monotonic()>=self.listen_until:return
            yield data

    def _publish(self,pcm):
        receiver=self._receiver
        if receiver is None or time.monotonic()>=self.listen_until:return
        if receiver.full():
            try:receiver.get_nowait()
            except queue.Empty:pass
        receiver.put_nowait(pcm)

    def _listen(self,channel,analyse=True):
        channel.settimeout(.1)
        deadline=time.monotonic()+8
        while not self.stop.is_set():
            if self.cue_enabled and not analyse:
                channel.send(b'A')
                analyse=True
            # Expire even if the camera frame loop is stalled.
            if self.listen_until and time.monotonic()>=self.listen_until:
                self.permit(False)
                if self.stop.is_set():return
            try:
                packet=channel.recv(8192)
            except socket.timeout:
                if time.monotonic()>=deadline:
                    raise TimeoutError('Audio worker stalled')
                continue
            if self.stop.is_set():return
            if not packet:
                raise EOFError('Audio worker exited')
            if packet.startswith(b'P') and len(packet)>17 and (len(packet)-17)%1280==0:
                stamp,value=struct.unpack('<dd',packet[1:17])
                self._publish(packet[17:])
            else:
                stamp,value=json.loads(packet)
            if isinstance(stamp,str):
                self.stage,self.failure=stamp,value
                return
            self.stage='采样中断'
            self.seconds,self.updated=value,stamp
            self.status='on'
            deadline=time.monotonic()+3

    def run(self):
        # Maix Recorder.record can hold the interpreter lock during a blocking
        # read. Give it a fresh interpreter, without inheriting camera handles.
        proc=None
        try:
            parent,child=socket.socketpair(type=socket.SOCK_SEQPACKET)
            with parent:
                with child:
                    fd=child.fileno()
                    analyse=self.cue_enabled
                    proc=subprocess.Popen([sys.executable,'-B',__file__,'--capture' if analyse else '--listen',str(fd)],
                                          pass_fds=(fd,),stdin=subprocess.DEVNULL)
                self._listen(parent,analyse)
        except Exception as exc:
            self.failure=type(exc).__name__
        finally:
            self.seconds=0
            self._disconnect()
            if proc is not None:
                try:proc.wait(timeout=.8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if self.stop.is_set():self.status='off'
            else:
                print('Microphone:',self.stage,self.failure,flush=True)
                self.status='unavailable'

    def sample(self,t):
        if self.listen_until and t>=self.listen_until:self.permit(False)
        if self.cue_enabled and self.status=='on' and not self.stop.is_set() and 0<=t-self.updated<1:
            return self.seconds
        return 0


if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1] in ('--capture','--listen'):
    with socket.socket(fileno=int(sys.argv[2])) as channel:
        _capture(channel,with_pcm=True,analyse=sys.argv[1]=='--capture')

