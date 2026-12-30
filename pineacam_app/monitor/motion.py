import math
from collections import deque

class Motion:
    def __init__(self):
        self.old = [None]*17
        self.time = None
        self.buf = deque()
        self.runs = [None]*5
        self.last = [-100]*5

    def update(self, t, xy):
        dt = t-self.time if self.time is not None else 1
        if dt > .18 or dt <= 0:
            self.old = [None]*17
            self.buf.clear()
            self.runs = [None]*5
        self.time = t
        alpha = 1-math.exp(-max(.001,dt)/.085)
        p = []
        for j,prev in enumerate(self.old):
            v = xy[2*j:2*j+2]
            if len(v)!=2 or min(v)<0 or max(v)>=640:
                p.append(None)
            else:
                p.append([a+(b-a)*alpha for a,b in zip(prev,v)] if prev else list(v))
        self.old = p
        z = [None]*5
        if p[5] and p[6] and (w:=math.dist(p[5],p[6]))>35:
            def rel(a,b):
                return [(x-y)/w for x,y in zip(p[a],p[b])]
            if all(p[:3]) and (e:=math.dist(p[1],p[2]))>14:
                dx,dy=[(x-y)/e for x,y in zip(p[1],p[2])]
                yaw=sum((p[0][j]-(p[1][j]+p[2][j])/2)*d/e for j,d in enumerate((dx,dy)))
                sx,sy=rel(5,6)
                z[0]=[yaw,dy*sx-dx*sy]
            z[4]=rel(5,6)
            for k in range(2):
                if p[9+k]: z[1+k]=rel(9+k,5+k)
                if all(p[j+k] for j in (11,13,15)) and all(.12*w < math.dist(p[j+k],p[j+2+k]) < 1.8*w for j in (11,13)):
                    if z[3] is None:z[3]=[None,None]
                    z[3][k]=rel(15+k,11+k)
        self.buf.append((t,z))
        while self.buf and t-self.buf[0][0]>.65:self.buf.popleft()
        self.metrics={}
        hits=[]
        for i,limit in enumerate((.24,.25,.25,.31,.23)):
            lag=.5 if i==0 else .23
            active=False
            for u,b in reversed(self.buf):
                if z[i] is None or b[i] is None:break
                if t-u>=lag:
                    if i==3:
                        for k in range(2):
                            if all(r[i] and r[i][k] for s,r in self.buf if s>=u):
                                value=math.dist(z[i][k],b[i][k])
                                self.metrics['leg'+'LR'[k]]=value
                                active |= value>limit
                    else:
                        value=math.dist(z[i],b[i])
                        self.metrics[('head','handL','handR',None,'body')[i]]=value
                        if i==0:self.metrics['yaw']=z[i][0]-b[i][0]
                        active=value>limit
                    break
            if not active:
                self.runs[i]=None
                continue
            if self.runs[i] is None:self.runs[i]=t
            if t-self.runs[i]>=.08:
                hits.append(('head','hand','hand','leg','body')[i])
        events=[]
        for k,name in enumerate(('head','hand','leg','body')):
            if (hits if name=='body' else name in hits):
                if t-self.last[k]>.45:events.append(name)
                self.last[k]=t
        return p,events

