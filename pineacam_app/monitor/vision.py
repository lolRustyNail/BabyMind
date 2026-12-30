"""On-demand MiniCPM-V inference. Only the desktop relay imports this module."""
import base64, io, json, os, re, secrets, socket, subprocess, threading, time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[2]/'models'/'vision'
BUSY=threading.Lock()
PROMPT="""用一句短中文描述这张图中可见的主体。若有人，优先描述人物姿态和手、头或腿的位置，被遮挡看不清的部位不要猜。没有人物就说物体在画面中的位置。不要猜测正在发生的动作、身份、情绪、呼吸、健康或安全，不给建议。限40个字。"""

def sheet(clip):
    lines=clip.splitlines()
    meta=json.loads(lines[0])
    if len(lines)-1!=meta['count'] or not 6<=meta['count']<=100:raise ValueError('frames')
    frames=[row.split(b' ',1) for row in lines[1:]]
    times=[int(row[0]) for row in frames]
    if any(b<=a for a,b in zip(times,times[1:])):raise ValueError('timestamps')
    chosen=[]
    for j,target in enumerate((-4000,-1300,0,1200,4000,8500)):
        low=chosen[-1]+1 if chosen else 0
        chosen.append(min(range(low,len(times)-5+j),key=lambda i:abs(times[i]-target)))
    images=[]
    for i,index in enumerate(chosen):
        raw=base64.b64decode(frames[index][1],validate=True)
        with Image.open(io.BytesIO(raw)) as im:
            if im.size!=(640,640) or im.format!='JPEG':raise ValueError('image')
            buf=io.BytesIO()
            im.convert('RGB').resize((320,320)).save(buf,'JPEG',quality=90)
            images.append(base64.b64encode(buf.getvalue()).decode())
    return images,[times[i] for i in chosen]

class _LoopbackOnly(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

@contextmanager
def model_session(debug=False,cancel=None):
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        port=s.getsockname()[1]
    secret=secrets.token_hex(24)
    opener=build_opener(ProxyHandler({}),_LoopbackOnly())
    def call(path,body=None,timeout=1):
        req=Request('http://127.0.0.1:'+str(port)+path,
          data=json.dumps(body).encode() if body else None,
          headers={'Authorization':'Bearer '+secret,'Content-Type':'application/json'})
        with opener.open(req,timeout=timeout) as r:return json.load(r)
    cmd=[str(ROOT/'runtime/llama-server.exe'),'-m','MiniCPM-V-4_7-1B-Q8_0.gguf',
         '--mmproj','mmproj-model-f16.gguf','--host','127.0.0.1','--port',str(port),
         '--api-key',secret,'--offline','--no-ui','--no-warmup','-np','1','-c','4096',
         '--reasoning','off','-ngl','99']
    if not debug:cmd.append('--log-disable')
    if cancel is not None and cancel.is_set():raise InterruptedError()
    env={k:v for k,v in os.environ.items() if k.upper()!='BABYMIND_MAP_KEY'}
    proc=subprocess.Popen(cmd,cwd=ROOT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,env=env,
        stderr=None if debug else subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    done=threading.Event()
    def stop_cancelled():
        while not done.wait(.15):
            if cancel.is_set():
                if proc.poll() is None:
                    try:proc.terminate()
                    except OSError:pass
                return
    try:
        if cancel is not None:
            threading.Thread(target=stop_cancelled,name='vision-cancel',daemon=True).start()
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            if proc.poll() is not None:raise RuntimeError('startup')
            try:
                if call('/health')['status']=='ok':break
            except (OSError,KeyError):pass
            time.sleep(.2)
        else:raise TimeoutError()
        def ask(pic,prompt, *, max_tokens=96, timeout=25):
            content=[dict(type='text',text=prompt)]
            if pic is not None:
                content.insert(0,dict(type='image_url',image_url=dict(url='data:image/jpeg;base64,'+pic)))
            if proc.poll() is not None:raise RuntimeError('stopped')
            out=call('/v1/chat/completions',dict(messages=[dict(role='user',content=content)],
                 max_tokens=max_tokens,temperature=0,stream=False),timeout)
            return out['choices'][0]['message']['content'].strip()
        yield ask
    finally:
        done.set()
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=10)

def mosaic(pictures):
    canvas=Image.new('RGB',(768,560),'#102131')
    draw=ImageDraw.Draw(canvas)
    font=ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',20)
    for i,pic in enumerate(pictures):
        x,y=i%3*256,i//3*280
        with Image.open(io.BytesIO(base64.b64decode(pic))) as im:
            canvas.paste(im.resize((256,256)),(x,y+24))
        draw.text((x+128,y+12),str(i+1),font=font,anchor='mm',fill='white')
    buf=io.BytesIO()
    canvas.save(buf,'JPEG',quality=90)
    return base64.b64encode(buf.getvalue()).decode()

# Camera line of sight only. Never infer physical contact. Use two separate
# questions to avoid treating a one-letter preference as a classification.
FACE_PROMPT='In the photo, can you actually see the baby or doll’s face? Answer with one word: front if both eyes, nose and mouth are visible, blocked if an object is hiding the center of the face, unknown otherwise.'
COVER_PROMPT='Look at the face of the child or doll. Is the face visible or is it obstructed by a nearby object? Answer only visible, obstructed, or uncertain. An object beside the face is not covering it.'
CLEAR_PROMPT='Is there an object in front of the baby’s face blocking the view of the nose or mouth? If so, name the object. If the entire face is clearly visible, say clear. If there is no face, the head is turned, or unsure, say unknown. Answer in one word.'


def classify_view(ask,picture,prompt=FACE_PROMPT):
    with Image.open(io.BytesIO(base64.b64decode(picture,validate=True))) as img:
        lo,hi=img.convert('L').getextrema()
        if hi-lo<24 or hi<36:return 'U'
    def word(question):
        return ask(picture,question).lower().removesuffix('.').strip()
    first=word(prompt)
    if first=='unknown':return 'U'
    if first=='front':
        return 'V' if word(CLEAR_PROMPT)=='clear' else 'U'
    if first=='blocked':
        return 'B' if word(COVER_PROMPT)=='obstructed' else 'U'
    return 'E'


def face_review(classifier,pictures,offsets):
    # Require adjacent observations around or after the trigger. Never infer
    # continuous coverage between frames, or interpret missing points as cover.
    states=[]
    for pic in pictures:
        try:
            answer=classifier(pic,FACE_PROMPT)
        except (OSError,ValueError,RuntimeError,KeyError,IndexError,TypeError,AttributeError):
            states.extend(['E']*(len(pictures)-len(states)))
            break
        states.append(answer if answer in ('B','V','U') else 'E')
    pairs=[i for i in range(1,len(states)) if states[i-1:i+1]==['B','B']
           and offsets[i]>=0 and 500<=offsets[i]-offsets[i-1]<=3000]
    if pairs:
        status='candidate'
        focus=pairs[0]-1
    else:
        status=('isolated' if 'B' in states else 'incomplete' if 'E' in states
                else 'uncertain' if 'U' in states else 'visible')
        focus=states.index('B') if 'B' in states else None
    return dict(status=status,states=states,focus=focus)

def infer(image,debug=False,highlight=False,review=None,cancel=None):
    with model_session(debug,cancel=cancel) as ask:
        notes=[]
        for pic in image:
            text=ask(pic,PROMPT)
            if not text or re.search('呼吸|窒息|危险|安全|健康|病症|缺氧|诊断|发育|看护|建议|异常|正常|睡眠|睡着|<think>|触碰|轻抚|按压|抚摸|碰触|正在|头戴',text):
                text='这帧无法可靠描述，请核对原片。'
            notes.append(re.sub(r' *\bcrib\b *','婴儿床',text[:150],flags=re.I))
        if not highlight:return notes
        try:
            choice=ask(mosaic(image),'六张图片按时间排列，上排1、2、3，下排4、5、6。选出最能体现可见变化、且画面清晰的一帧。只输出编号1到6，看不清输出0。')
        except (OSError,ValueError,KeyError,IndexError):
            choice='0'
        best=int(choice)-1 if re.fullmatch('[1-6]',choice) else None
        if best is not None and notes[best].startswith('这帧无法'):best=None
        if review is not None:
            return notes,best,face_review(lambda pic,prompt:classify_view(ask,pic,prompt),*review)
        return notes,best

def analyze(data,get,cover=False,cancel=None):
    if not isinstance(data,dict) or not re.fullmatch('[0-9a-f]{16}',str(data.get('id',''))):raise ValueError()
    if not BUSY.acquire(blocking=False):return dict(error='另一个片段正在解读，请稍后再试。')
    try:
        raw=get('clip/'+data['id'])
        image,offsets=sheet(raw)
        lines=raw.splitlines()
        if json.loads(lines[0]).get('id')!=data['id']:raise ValueError()
        originals={int(row.split(b' ',1)[0]):row.split(b' ',1)[1] for row in lines[1:]}
        pictures=[originals[t].decode('ascii') for t in offsets]
        notes,best,face=infer(image,highlight=True,review=(pictures,offsets),cancel=cancel)
        if 'B' in face['states']:
            best=None
            for j,code in enumerate(face['states']):
                if code=='B':
                    notes[j]='镜头前可能有物体挡住口鼻区域，请核对原片。'
        # Extractive timeline: no invented motion between observations.
        middle=min(range(len(offsets)),key=lambda i:abs(offsets[i]))
        summary='  '.join(f'{offsets[i]/1000:+.1f} 秒 · {notes[i]}' for i in sorted({0,middle,len(offsets)-1}))
        result=dict(notes=notes,offsets=offsets,summary=summary,highlight=best,face=face)
        if cover and best is not None:
            jpg=originals[offsets[best]]
            result['_photo']=base64.b64decode(jpg,validate=True)
        return result
    except ValueError:return dict(error='片段太短或帧数据不完整，请换一段。')
    except Exception:return dict(error='无法读取片段或启动本地模型，请检查设备连接与电脑资源后重试。')
    finally:BUSY.release()


