"""Shared camera and replay rules. All timing uses monotonic seconds."""
import math
from collections import deque
from statistics import median

if __package__:
    from .motion import Motion
    from .observations import Observations
    from .tracking import Subject
else:
    from motion import Motion
    from observations import Observations
    from tracking import Subject

FRAME = (0, 0, 640, 640)
# Candidate events have deliberately descriptive names. The pose model has
# eyes and nose but no mouth landmark. Pixel review is a separate opt-in step.
WARNINGS = ('view', 'shift', 'hidden', 'nose', 'back', 'away', 'edge', 'lift', 'near', 'sound', 'still')
RECORD = ('view', 'shift', 'hidden', 'nose', 'back', 'away', 'edge', 'lift', 'near', 'sound', 'roll', 'multi')


def light_grid(raw):
    """16x16 RGB/BGR or grey. Channel order is immaterial to the mean."""
    if len(raw)==256:
        return tuple(raw)
    if len(raw)!=768:
        raise ValueError('Expected square RGB thumbnail')
    return tuple((r+g+b)//3 for r,g,b in zip(raw[0::3],raw[1::3],raw[2::3]))


def normalize(values):
    mean=sum(values)/len(values)
    delta=[v-mean for v in values]
    sd=math.sqrt(sum(v*v for v in delta)/len(values))
    return mean,sd,[v/max(1.,sd) for v in delta]


class View:
    """Look for broad degradation or a changed border. No frames saved."""
    def __init__(self):
        self.border=None
        self.previous_border=None
        self.last=None
        self.same=None
        self.tick=-math.inf
        self.reason='unknown'
        self.pending=None
        self.since=None

    def _unchanged_sides(self, current):
        # The outer two rows above/below and the two remaining side strips.
        # A person near one edge can dominate contrast across the entire rim.
        stable=0
        for section in (slice(0,32),slice(-32,None),slice(32,80,4),slice(35,80,4)):
            _,a,x=normalize(self.border[section])
            _,b,y=normalize(current[section])
            if min(a,b)>=.25 and sum(u*v for u,v in zip(x,y))/len(x)>=.82:
                stable+=1
        return stable

    def sample(self,t,grid,people):
        if grid is None:
            if t-self.tick>2.5:
                self.reason='unknown'
            return self.reason
        if t-self.tick>2.5 or t<=self.tick:
            self.pending=self.same=self.last=None
            self.previous_border=None
        self.tick=t
        if grid!=self.last:
            self.same=t
        self.last=grid
        avg,sd,_=normalize(grid)
        status='ok'
        if avg<15:
            status='dark'
        elif sd<5:
            status='flat'
        elif t-self.same>=10:
            status='frozen'
        elif people<2:
            edge=[v for i,v in enumerate(grid) if i%16 in (0,1,14,15) or i//16 in (0,1,14,15)]
            _,texture,current=normalize(edge)
            if texture>=8:
                def correlation(ref):
                    return sum(a*b for a,b in zip(current,ref))/len(current)
                # Learn the first stable pair, even on pale, low-contrast bedding.
                if self.border is None:
                    if self.previous_border is not None and correlation(self.previous_border)>=.80:
                        self.border=self.previous_border
                    self.previous_border=current
                elif correlation(self.border)<.36 and self._unchanged_sides(current)<2:
                    status='shift'
            elif self.border is None:self.previous_border=None
        if self.border is None and (status!='ok' or people>=2):
            self.previous_border=None
        if self.pending!=status:
            self.pending=status
            self.since=t
        delay=4 if status=='shift' else .5 if status=='ok' else 1.5
        if t-self.since>=delay:
            self.reason=status
        return self.reason


class Evidence:
    """Bounded observed intervals. Gaps never contribute evidence."""
    def __init__(self):
        self.tick=-math.inf
        self.previous_lost=False
        self.previous_multi=False
        self.last_lost=-math.inf
        self.loss_start=None
        self.tail=None
        self.missing=deque()
        self.crowd=deque()
        self.history=deque()
        self.baseline=None
        self.due=-math.inf

    def update(self,t,lost,unknown,multi,torso):
        dt=t-self.tick
        self.tick=t
        if 0<dt<=.25:
            if lost and self.previous_lost:self.missing.append((t,dt))
            if multi and self.previous_multi:self.crowd.append((t,dt))
        # A missing detection is not a missing face. Keep a short history
        # across brief untracked intervals but count only adjacent observations
        # with a selected torso AND no eye/nose points. A single visible point,
        # a long acquisition gap or a change of subject clears the history.
        if not 0<dt<=.25 or (not lost and not unknown) or t-self.last_lost>1.1:
            self.missing.clear()
            self.loss_start=self.tail=None
        if lost:
            if self.loss_start is None:self.loss_start=t
            if self.tail is None:self.tail=t
            self.last_lost=t
        else:self.tail=None
        self.previous_lost=lost
        self.previous_multi=multi
        for samples,window in ((self.missing,4),(self.crowd,3),(self.history,3)):
            while samples and t-samples[0][0]>=window:samples.popleft()
        hidden=False
        if lost:
            recent=sum(d for end,d in self.missing if t-end<3)
            observed=sum(d for _,d in self.missing)
            duration=min(4,t-self.loss_start)
            # Require a stable re-acquisition for the fragmented case.
            hidden=recent>=2 or (duration>=3 and observed>=max(1.75,.55*duration)
                                and t-self.tail>=.20)
        if not torso or not torso.length or torso.length<60:
            return hidden,False
        x,y=torso.center
        self.history.append((t,x,y,torso.width,torso.length))
        if not self.crowd or sum(d for _,d in self.crowd)<.32:return hidden,False
        if t>=self.due:
            self.due=t+.2
            older=[row for row in self.history if t-row[0]>=1]
            self.baseline=None
            if len(older)>=4 and older[-1][0]-older[0][0]>=.4:
                self.baseline=tuple(median(col) for col in list(zip(*older))[1:])
        if not self.baseline:return hidden,False
        ax,ay,w,h=self.baseline
        # Relative scale plus displacement after multiple detections. A hand
        # entering alone, foreshortened shoulders, or moving the camera is insufficient.
        rising=(torso.length>1.22*h and torso.width>w*1.04 and
                math.hypot(x-ax,y-ay)>.55*h)
        return hidden,rising


class Watch:
    """One instance per camera/ROI. No inferred coordinates during dropouts."""
    def __init__(self, box=FRAME):
        self.box=tuple(box)
        self.subject=Subject()
        self.evidence=Evidence()
        self.motion=Motion()
        self.observer=Observations()
        self.view=View()
        self.tick=-math.inf
        self.started={}
        self.held=set()
        self.last_event={}
        self.last_subject=None
        self.generation=0
        self.quiet=False
        self.quiet_start=None
        self.sound=False

    def update(self,t,detections,grid=None,sound=False):
        if t<=self.tick:
            self.__init__(self.box)
        if t-self.tick>.45:
            self.evidence=Evidence()
            self.started.clear()
            self.held.clear()
            self.quiet=False
            self.quiet_start=None
            self.last_subject=None
        self.tick=t
        count=len(detections)
        quality=self.view.sample(t,grid,count)
        poor=quality in ('dark','flat','frozen','shift')
        xy=self.subject.update(t,detections if not poor else [],self.box)
        if self.subject.generation!=self.generation:
            self.evidence=Evidence()
            self.started.clear()
            self.held.clear()
            self.motion=Motion()
            self.observer=Observations()
            self.generation=self.subject.generation
        inside=bool(xy)
        p,events=self.motion.update(t,xy)
        obs=self.observer.update(t,p,0 if poor else count,self.motion.metrics,events,selected=inside)
        if poor:
            events.clear()
            self.observer.multi_until=-math.inf
            self.last_subject=None
            self.evidence=Evidence()
        if inside:
            self.last_subject=t
        # Hysteresis: emit once per sustained episode and merge nearby repeats.
        flags=[]
        def check(key,condition,delay,merge=15):
            if not condition:
                self.started.pop(key,None)
                self.held.discard(key)
                return False
            if t-self.started.setdefault(key,t)<delay:
                return False
            if key not in self.held:
                if t-self.last_event.get(key,-math.inf)>=merge:
                    events.append(key)
                    self.last_event[key]=t
                self.held.add(key)
            flags.append(key)
            return True

        check('view',quality in ('dark','flat','frozen'),0)
        check('shift',quality=='shift',0)
        hidden,rising=self.evidence.update(t,inside and obs['face']=='lost',
                          not inside or obs['face']=='unknown',
                          not poor and inside and count>1,self.subject.ref if inside else None)
        check('hidden',hidden,0)
        if 'lift' in events:self.last_event['lift']=t
        if check('lift',rising and self.view.pending=='ok',.15,6):
            if 'lift' not in obs['active']:obs['active'].append('lift')
        check('nose',inside and not p[0] and obs['face']=='partial',2.5)
        check('near',inside and bool(obs['near']),1.5)
        check('away',not poor and self.view.pending!='shift' and self.last_subject is not None and
              self.subject.mode in ('empty','outside','unclear'),3)
        at_edge=False
        if inside:
            x,y=self.subject.ref.center
            a,b,c,d=self.box
            at_edge=min((x-a)/(c-a),(c-x)/(c-a),(y-b)/(d-b),(d-y)/(d-b))<.10
        check('edge',at_edge,1.5)
        check('sound',sound,0,30)

        score=obs['score']
        if score is None:
            self.quiet=False
            self.quiet_start=None
        elif score<=9:
            if self.quiet_start is None:self.quiet_start=t
            if t-self.quiet_start>=90 and not self.quiet:
                self.quiet=True
                events.append('quiet')
        elif score>=18:
            if self.quiet:events.append('resume')
            self.quiet=False
            self.quiet_start=None
        elif not self.quiet:
            self.quiet_start=None
        elapsed=int(t-self.quiet_start) if self.quiet_start is not None else 0
        check('still',self.quiet and elapsed>=900,0,1800)
        if obs['posture']=='back':flags.append('back')
        if 'lift' in obs['active'] and 'lift' not in flags and not poor:flags.append('lift')
        if poor:obs['active']=[]
        obs.update(track='blocked' if poor else self.subject.mode,view=quality,
                   visibility='unknown' if not inside else 'missing' if not p[0] else
                   'hand_near' if obs['near'] else 'landmarks',
                   quiet_seconds=elapsed,flags=flags)
        return dict(inside=inside,people=count,obs=obs,points=p,roi=list(self.box)),events

