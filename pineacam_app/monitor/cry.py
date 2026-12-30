"""One-second spectral classifier, 16 kHz PCM. No NumPy required on Maix."""
import math
from array import array
from collections import deque

BINS = tuple(range(3, 31, 2)) + tuple(range(32, 99, 4))
COEFF = tuple(2*math.cos(2*math.pi*i/256) for i in BINS)
WINDOW = tuple(.5-.5*math.cos(2*math.pi*i/256) for i in range(256))


def spectrum(pcm):
    samples = array('h', pcm)
    if len(samples) != 640:
        raise ValueError('Expected 40 ms')
    signal = [(samples[2*i]+samples[2*i+1])*.5*w for i,w in enumerate(WINDOW)]
    power = sum(x*x for x in signal)/96
    frame = []
    for c in COEFF:
        a = b = 0.
        for x in signal:
            a,b = x+c*a-b,a
        frame.append(math.log((a*a+b*b-c*a*b)/(power+1)+.01))
    return power,frame


def features(rows):
    levels = [math.log(1+p) for p,_ in rows]
    series = list(zip(*(f for _,f in rows)))+[levels]
    def describe(s):
        m = sum(s)/len(s)
        return (m,math.sqrt(sum((x-m)**2 for x in s)/len(s)),
                sum(abs(x-y) for x,y in zip(s,s[1:]))/(len(s)-1))
    return [v for s in series for v in describe(s)]


class Cry:
    def __init__(self):
        if __package__:
            from .cry_weights import MODEL
        else:
            from cry_weights import MODEL
        self.model = MODEL
        self.window = deque(maxlen=25)
        self.frames = self.streak = 0
        self.score = 0.
        self.duration = 0.

    def infer(self):
        if sum(p>180**2 for p,_ in self.window)<5:
            return 0.
        hidden,bias,out,offset = self.model
        x = features(self.window)
        y = [max(0.,sum(v*w for v,w in zip(x,row))+b) for row,b in zip(hidden,bias)]
        logit = offset+sum(v*w for v,w in zip(y,out))
        return 1/(1+math.exp(-min(50,max(-50,logit))))

    def feed(self,pcm):
        self.window.append(spectrum(pcm))
        self.frames += 1
        if self.frames>=25 and (self.frames-25)%10==0:
            self.score = self.infer()
            self.streak = self.streak+1 if self.score>=.75 else 0
            self.duration = round(1+(self.streak-1)*.4,1) if self.streak>=3 else 0
        return self.duration
