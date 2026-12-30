"""Frame selection for the paired PC and the separately authorized Tab5 channel."""
from pathlib import Path
from threading import BoundedSemaphore
import base64
import json
import re
import secrets
import time

KEYFILE=Path('tab5.key')
SLOTS=BoundedSemaphore(2)
DESKTOP=BoundedSemaphore(2)
CODES=('view','shift','hidden','nose','back','away','edge','lift','near','sound','still')
TRACK=('empty','single','retained','ambiguous','changed','acquiring','outside','unclear','blocked')


def watch_sample(snap, preview):
    """Copy only the selected frame. A point request never includes an image."""
    if preview:
        return {k:snap[k] for k in ('tick','now','jpg','poses','roi') if k in snap}
    obs=snap.get('obs') or {}
    return dict(tick=snap.get('tick',0),inside=snap.get('inside',False),points=snap.get('points'),
                obs={k:obs[k] for k in ('track','view','posture') if k in obs})


def authorized(header):
    try:
        key=KEYFILE.read_text(encoding='ascii').strip()
    except (OSError,UnicodeError):
        return False
    if not re.fullmatch('[a-f0-9]{64}',key):
        return False
    return secrets.compare_digest(header.encode(),('Bearer '+key).encode())


def part(snap):
    """ASCII metadata travels with the exact frame it describes."""
    obs=snap['obs']
    mode=obs.get('track','unclear')
    state=TRACK.index(mode) if mode in TRACK else TRACK.index('unclear')
    score=obs.get('score')
    if type(score) is not int or not 0<=score<=100:score=255
    mask=sum(1<<i for i,key in enumerate(CODES) if key in obs.get('flags',()))
    jpg=base64.b64decode(snap['jpg'],validate=True)
    if not 4<=len(jpg)<=180000 or not jpg.startswith(b'\xff\xd8') or not jpg.endswith(b'\xff\xd9'):
        raise ValueError('Invalid JPEG')
    head=('--bmcam\r\nContent-Type: image/jpeg\r\n'
          f'X-BabyMind: 1,{state},{score},{mask}\r\n'
          f'Content-Length: {len(jpg)}\r\n\r\n')
    return head.encode('ascii')+jpg+b'\r\n'


def desktop(handler,request_preview,stopped,authorized):
    """A single TLS response carries each JPEG with its corresponding pose."""
    if not DESKTOP.acquire(blocking=False):
        handler.send_error(503)
        return
    try:
        handler.close_connection=True
        handler.send_response(200)
        handler.send_header('Content-Type','application/x-ndjson')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('Connection','close')
        handler.end_headers()
        seen=None
        sent=time.monotonic()
        while not stopped() and authorized(handler):
            t=time.monotonic()
            if t-sent>2.5:break
            snap=request_preview(t)
            if snap and snap['tick']!=seen and 0<=t-snap['tick']<.45:
                seen=snap['tick']
                data=dict(watch_sample(snap,True),age=t-seen)
                handler.wfile.write(json.dumps(data,separators=(',',':')).encode()+b'\n')
                sent=t
            time.sleep(.024)
    except OSError:
        pass
    finally:
        DESKTOP.release()


def stream(handler,request_preview,stopped):
    auth=handler.headers.get('Authorization','')
    if not authorized(auth):
        handler.send_error(403)
        return
    if not SLOTS.acquire(blocking=False):
        handler.send_error(503)
        return
    try:
        handler.protocol_version='HTTP/1.1'
        handler.close_connection=True
        handler.send_response(200)
        handler.send_header('Content-Type','multipart/x-mixed-replace; boundary=bmcam')
        handler.send_header('Transfer-Encoding','chunked')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('Connection','close')
        handler.end_headers()
        seen=None
        sent=check=time.monotonic()
        while not stopped():
            t=time.monotonic()
            if t-sent>2.5:break
            if t-check>=3:
                if not authorized(auth):break
                check=t
            snap=request_preview(t)
            if snap and snap['tick']!=seen and 0<=t-snap['tick']<.45:
                seen=snap['tick']
                data=part(snap)
                handler.wfile.write(('%x\r\n'%len(data)).encode('ascii')+data+b'\r\n')
                sent=t
            time.sleep(.045)
        handler.wfile.write(b'0\r\n\r\n')
    except (OSError,ValueError):
        pass
    finally:
        SLOTS.release()

