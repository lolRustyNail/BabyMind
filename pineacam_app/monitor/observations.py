"""Geometry-based candidate events. Coordinates use the model's anatomical side."""
import math
from collections import deque

def center(a,b):
    return [(x+y)*.5 for x,y in zip(a,b)]

class Observations:
    def __init__(self):
        self.run={}
        self.last={}
        self.last_valid=-100
        self.multi_until=-100
        self.was_front=-100
        self.front_size=None

        self.tick=-100
        self.energy=deque()
        self.chart=deque(maxlen=120)

    def update(self,t,p,people,metrics,events,*,selected=None):
        if t-self.tick>.35 or t<=self.tick:
            self.run.clear()
            self.energy.clear()
            self.was_front=self.multi_until=self.last_valid=-100
            self.front_size=None
        self.tick=t
        def held(k,ok,seconds):
            if not ok:
                self.run.pop(k,None)
                return False
            return t-self.run.setdefault(k,t)>=seconds

        def pulse(k,ok,seconds,merge=.45):
            if held(k,ok,seconds):
                if t-self.last.get(k,-100)>merge:events.append(k)
                self.last[k]=t
                return True
            return False

        good=(people==1 if selected is None else selected) and bool(p[5] and p[6])
        w=math.dist(p[5],p[6]) if good else 0
        good=w>35
        if good:self.last_valid=t
        if pulse('multi',people>1,.45,2) and t-self.last_valid<8:
            self.multi_until=t+3
        if held('solo',good and people==1,.7):self.multi_until=-100
        pulse('lift',people==0 and t<self.multi_until,1,6)

        face=sum(bool(v) for v in p[:3])
        quality=('clear' if face==3 else 'partial' if face else 'lost') if good else 'unknown'
        near=[]
        limbs=[]
        for k,side in enumerate(('L','R')):
            hand=good and bool(p[9+k])
            leg=good and all(p[j+k] for j in (11,13,15))
            close=hand and p[0] and math.dist(p[9+k],p[0])<.42*w
            if pulse('near'+side,close,.3,.8):near.append(side)
            a=metrics.get('hand'+side) if hand else None
            b=metrics.get('leg'+side) if leg else None
            pulse('hand'+side,a is not None and a>.25,.08)
            pulse('leg'+side,b is not None and b>.31,.08)
            limbs.append(dict(hand=round(a,2) if a is not None else None,
                              leg=round(b,2) if b is not None else None))
        yaw=metrics.get('yaw',0)
        turn=None
        for side,sign in [('L',1),('R',-1)]:
            if pulse('turn'+side,good and sign*yaw>.24,.08):turn=side

        # Foreshortening is meaningful only for a fixed, nearly overhead camera.
        pose='unknown'
        if good and p[11] and p[12]:
            length=math.dist(center(p[5],p[6]),center(p[11],p[12]))
            hips=math.dist(p[11],p[12])
            if length>60 and hips>12:
                # A consistent reversal of both left/right axes relative to
                # the spine can suggest a back view. Missing nose alone cannot.
                sx,sy=center(p[5],p[6])
                hx,hy=center(p[11],p[12])
                def orientation(i,span):
                    x,y=p[i]
                    u,v=p[i+1]
                    return ((x-u)*(hy-sy)-(y-v)*(hx-sx))/(length*span)
                if (.56<w/length<1.45 and .34<hips/length<1.2 and face==0
                        and orientation(5,w)<-.65 and orientation(11,hips)<-.65):
                    pose='back'
                elif .56<w/length<1.45 and .34<hips/length<1.2 and face==3:
                    pose='front'
                elif w/length<.42 and hips/length<.34:
                    pose='side'
                elif (self.front_size and (t-self.was_front<4 or 'side' in self.run)
                      and people==1 and face in (1,2)
                      and orientation(5,w)>.5 and orientation(11,hips)>.5):
                    # Oblique mounts can keep both shoulders far apart even on
                    # the side. Require BOTH widths to shrink versus this subject.
                    a,b,spine=self.front_size
                    # A narrow entry gate and a wider holding band avoid
                    # resetting the timer when one span jitters near the gate.
                    sw,hw=(.61,.38) if 'side' in self.run else (.52,.32)
                    if (.75<length/spine<1.4 and w/length<min(sw,.70*a)
                            and hips/length<min(hw,.65*b)):
                        pose='side'
        front=held('front',pose=='front',.8)
        side=held('side',pose=='side',.8)
        if front:
            if not self.front_size or t-self.was_front>4:
                self.front_size=(w/length,hips/length,length)
            self.was_front=t
        back=pulse('back',pose=='back',1.5,8)
        if (side or back) and t-self.was_front<4:
            events.append('roll')
            self.was_front=-100
        # The smoothed shoulder lines can cross for a frame during a turn.
        if not good and (not selected or t-self.last_valid>.3):
            self.was_front=-100
            self.front_size=None
        posture='front' if front else 'side' if side else 'back' if back else 'unknown'

        amp=[v for k,v in metrics.items() if k!='yaw']
        if good and len(amp)>=2:
            self.energy.append((t,min(100,round(155*max(amp)))))
        else:self.energy.clear()
        while self.energy and t-self.energy[0][0]>1.2:self.energy.popleft()
        score=round(sum(n for _,n in self.energy)/len(self.energy)) if self.energy and t-self.energy[0][0]>.35 else None
        bucket=int(t*2)
        if not self.chart or self.chart[-1][0]!=bucket:self.chart.append((bucket,score))
        return dict(face=quality,posture=posture,near=near,turn=turn,limbs=limbs,
                    score=score,curve=[s for _,s in self.chart],
                    active=[k for k,u in self.last.items() if t-u<.55 and (good or k in ('multi','lift'))])


