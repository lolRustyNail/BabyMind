"""Deterministic trajectory tests, no image or model required."""
import unittest
from pineacam_app.monitor.watch import Watch,light_grid,View
from pineacam_app.monitor.tracking import Subject


def body(x=320,y=210,w=120,h=165,visible=True):
    pairs=[[0,-.55],[.19,-.68],[-.19,-.68],[.32,-.5],[-.32,-.5],
           [.5,0],[-.5,0],[.65,.4],[-.65,.4],[.78,.69],[-.78,.69],
           [.36,1],[-.36,1],[.33,1.5],[-.33,1.5],[.35,2],[-.35,2]]
    return [coord for i,(u,v) in enumerate(pairs)
            for coord in ((round(x+w*u),round(y+h*v)) if visible or i>=3 else (-1,-1))]


class TrackTest(unittest.TestCase):
    def test_reordering_and_occlusion(self):
        watch=Watch()
        far=body(x=530,w=161)
        baby=body()
        watch.update(0,[baby])
        for i in range(1,21):
            state,events=watch.update(i*.1,[baby,far][::1 if i%2 else -1])
            self.assertTrue(state['inside'])
            self.assertEqual(state['obs']['track'],'retained')
            self.assertEqual(state['points'][0][0],320)
        state,_=watch.update(2.1,[body(330),body(310)])
        self.assertFalse(state['inside'])
        self.assertEqual(state['obs']['track'],'ambiguous')
        self.assertEqual(state['points'],[None]*17)
        state,_=watch.update(2.2,[far])
        self.assertFalse(state['inside'])
        state,events=watch.update(2.3,[baby])
        self.assertTrue(state['inside'])
        self.assertNotIn('hand',events)

    def test_cold_multi_and_reacquisition(self):
        w=Watch()
        for i in range(30):
            state,_=w.update(i/10,[body(),body(441)])
            self.assertFalse(state['inside'])
        for i in range(30,63):
            state,_=w.update(i/10,[body()])
            if i<=50:self.assertFalse(state['inside'])
        self.assertTrue(state['inside'])
        for i in range(63,120):
            state,_=w.update(i/10,[body(w=245,h=240)])
            self.assertFalse(state['inside'])
        self.assertTrue(w.update(12,[body()])[0]['obs']['track']=='acquiring')

    def test_invalid_roi_and_keypoints(self):
        s=Subject()
        box=[160,100,400,450]
        for i,row in enumerate(([],[-1]*34,[0]*34,[float('nan')]*34,body(78))):
            self.assertEqual(s.update(i/10,[row],box),[])
        self.assertTrue(s.update(.6,[body()],box))
        self.assertFalse(s.update(.7,[body(407)],box))
        self.assertEqual(s.mode,'outside')

    def test_partial_face_not_coverage(self):
        w=Watch()
        p=body()
        p[:2]=[-1,-1]
        events=[]
        for i in range(51):
            a,e=w.update(i/10,[p])
            events.extend(e)
        self.assertEqual(events,['nose'])
        self.assertEqual(a['obs']['face'],'partial')
        self.assertEqual(a['obs']['visibility'],'missing')
        self.assertNotIn('cover',a['obs']['flags'])
        events=[]
        for i in range(51,101):
            a,e=w.update(i/10,[body(visible=False)])
            events.extend(e)
        self.assertEqual(events,['hidden'])
        self.assertNotEqual(a['obs']['posture'],'back')
        self.assertEqual(a['obs']['flags'],['hidden'])
        self.assertEqual(w.update(10.1,[body()])[0]['obs']['flags'],[])

    def test_pose_and_missing_intervals(self):
        for gap in (0,3):
            w=Watch()
            events=[]
            for i in range(26):w.update(i/12,[body()])
            for i in range(26,61):
                state,e=w.update(i/12+gap,[body(w=-120,visible=False)])
                events.extend(e)
            self.assertEqual(events.count('back'),1)
            self.assertEqual(events.count('roll'),int(not gap))
            self.assertEqual(state['obs']['posture'],'back')

    def test_view_and_loss(self):
        w=Watch()
        dark=light_grid(bytes([5]*768))
        events=[]
        for i in range(60):
            s,e=w.update(i/10,[body()] if i<20 else [],dark if i>=20 and not i%5 else None)
            events+=e
        self.assertEqual(events,['view'])
        self.assertEqual(s['obs']['view'],'dark')
        self.assertFalse(s['inside'])
        self.assertNotIn('lift',events)
        with self.assertRaises(ValueError):light_grid(bytes(32))
        view=View()
        texture=tuple((i*83)%256 for i in range(256))
        for i in range(5):view.sample(i,texture,1)
        for i in range(5,11):view.sample(i,tuple(255-v for v in texture),1)
        self.assertEqual(view.reason,'shift')
        for i in range(11,25):view.sample(i,texture,1)
        self.assertEqual(view.reason,'frozen')

    def test_lift_after_retention(self):
        w=Watch()
        events=[]
        for i in range(85):
            rows=[body()] if i<18 else [body(),body(536)] if i<37 else []
            s,e=w.update(i/10,rows)
            events+=e
        self.assertEqual(events,['multi','lift','away'])
        self.assertIn('away',s['obs']['flags'])

    def test_no_false_lift_after_departure(self):
        w=Watch()
        events=[]
        for i in range(97):
            rows=[body(),body(520)] if 14<=i<29 else [body()] if i<45 else []
            s,e=w.update(i/10,rows)
            events+=e
        self.assertEqual(events,['multi','away'])

    def test_activity_continuity(self):
        w=Watch()
        p=body(62)
        events=[]
        for i in range(9200):
            s,e=w.update(i/10,[p])
            events.extend(e)
        self.assertEqual(events,['edge','quiet','still'])
        self.assertIn('still',s['obs']['flags'])
        s,e=w.update(920,[])
        self.assertFalse(s['obs']['flags'])
        self.assertEqual(s['obs']['quiet_seconds'],0)
        self.assertNotIn('resume',e)

if __name__=='__main__':unittest.main()
