from clips import Recorder,clip_path
from pathlib import Path
import json,tempfile,time

def exercise(r,jpg):
    def push(i,events=(),face='clear',score=5):
        r.update(i/20,int(time.time()),events,dict(face=face,score=score),jpg)
    for i in range(20):push(i,['multi'])
    assert not r.frames and not r.enabled
    try:r.control({'op':'on'})
    except ValueError:pass
    else:raise AssertionError
    r.control({'op':'on','consent':True})
    for i in range(340):
        if i==120:r.control({'op':'mark'})
        push(i,['head'] if i in (45,85,125) else ['multi','roll','lift'] if i==130 else [],
             'lost' if i>=60 else 'clear',75 if i>=100 else 0)
        r.jobs.join()
    rows=r.listing()['items']
    labels={k for m in rows for k in m['why']}
    assert labels=={'turns','manual','hidden','burst','multi','lift','roll'},labels
    m=next(m for m in rows if 'manual' in m['why'])
    assert -5000<=m['first']<-4650 and 9650<m['last']<=10000,m
    with r.open('/clip/'+m['id']) as f:assert len(f.readlines())==1+m['count']
    assert not clip_path('/clip/../../token')
    push(341,['roll'])
    r.control({'op':'mark'})
    push(342)
    r.control({'op':'off'})
    assert not r.frames and not r.pending and not r.enabled
    return m

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as d:
        r=Recorder(d)
        m=exercise(r,lambda:b'mock')
        r=Recorder(d)
        assert not r.enabled and m in r.listing()['items']
        r.control(dict(op='delete',id=m['id']))
        assert not (Path(d)/(m['id']+'.clip')).exists()
        print('clips OK',m)


