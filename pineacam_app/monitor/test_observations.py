from observations import Observations
from motion import Motion

def person():
    return [[320,115],[345,100],[295,100],[360,120],[280,120],[400,190],[240,190],
            [425,250],[215,250],[450,300],[190,300],[380,400],[260,400],
            [380,490],[260,490],[380,580],[260,580]]

def track(seq,fps=30):
    m=Motion()
    o=Observations()
    total=[]
    for n,(p,count) in enumerate(seq):
        flat=sum(p,[]) if count==1 else []
        pts,ev=m.update(n/fps,flat)
        status=o.update(n/fps,pts,count,m.metrics,ev)
        total.extend(ev)
    return total,status

if __name__=='__main__':
    for fps in (15,30,45):
        def hold(p,count=1,sec=2):
            return [(p,count)]*int(fps*sec)
        base=hold(person())
        ev,state=track(base,fps)
        assert not ev and state['posture']=='front' and state['score']==0
        for i,name in [(0,'turnL'),(9,'handL'),(10,'handR'),(15,'legL'),(16,'legR')]:
            p=person()
            p[i][0]+=95
            ev,state=track(base+hold(p),fps)
            assert ev.count(name)==1,(name,ev)
        p=person()
        p[0][0]-=70
        assert 'turnR' in track(base+hold(p),fps)[0]
        p=person()
        p[9]=p[0]
        assert track(base+hold(p),fps)[0].count('nearL')==1
        p=person()
        p[5],p[6],p[11],p[12]=[355,190],[285,190],[345,400],[295,400]
        ev,state=track(base+hold(p),fps)
        assert ev.count('roll')==1 and state['posture']=='side'
        ev,state=track(base+hold([],2)+hold([],0),fps)
        assert ev==['multi','lift'] and state['score'] is None,ev
        p=person()
        p[15]=[-1,-1]
        ev,state=track(base+hold(p)+base,fps)
        assert 'legL' not in ev
        assert track(hold(p),fps)[1]['limbs'][0]['leg'] is None
        p[0]=[-1,-1]
        assert track(hold(p),fps)[1]['face']=='partial'
    print('observations OK')
