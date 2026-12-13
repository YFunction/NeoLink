import math, struct, unittest
from unittest.mock import patch
import stream as s
import viz

def packet(q,p,trigger=0):
    w,x,y,z=q
    keys=[0]*10
    keys[7]=trigger
    hand=struct.pack('!i4f3f10ii',1,x,y,z,w,*p,*keys,0)
    return b'NCTL'+hand*2

class Motion(unittest.TestCase):
    @patch('viz.save_cfg')
    @patch('pathlib.Path.write_text')
    def test_calibration(self,write,save):
        t=s.Controllers(sdk_position=True)
        q0=viz.qnorm((.45,.2,.3,.1))
        p=(.23,-.28,-.45)
        for now in [0,1.99]:
            t.frame(packet(q0,p,255),now)
        write.assert_not_called()
        for state in t.frame(packet(q0,p,255),2):
            self.assertLess(math.dist(state[2],(1,0,0,0)),1e-6)
        for axis in range(3):
            q=[math.sqrt(.5),0,0,0]
            q[axis+1]=q[0]
            a=t.frame(packet(viz.qmul((q[0],-q[1],-q[2],q[3]),q0),(.33,-.28,-.45),255),3+axis)
            self.assertLess(math.dist(a[0][2],q),1e-6)
            self.assertAlmostEqual(a[0][3][0],-.14,places=5)
        write.assert_called_once()
        t.frame(packet(q0,p),6)
        t.frame(packet(q0,p,255),7)
        t.frame(packet(q0,p,255),9)
        self.assertEqual(write.call_count,2)

    @patch('viz.save_cfg')
    @patch('pathlib.Path.write_text')
    def test_left_replay(self,write,save):
        c=s.Controllers()
        q0=(.98746,.01295,-.10757,-.11482)
        up=(.92660,-.33852,-.15957,-.03692)
        right=(.91131,-.31605,.25985,-.04578)
        p=(.29,.2,-.62)
        c.frame(packet(q0,p,255),0)
        neutral=c.frame(packet(q0,p,255),2)[0]
        raised=c.frame(packet(up,p),3)[0]
        turned=c.frame(packet(right,p),4)[0]
        self.assertGreater(s.qrot(raised[2],(0,0,-1))[1],.60)
        self.assertGreater(s.qrot(turned[2],(0,0,-1))[0],.50)
        self.assertGreater(raised[3][1],neutral[3][1]+.10)
        self.assertGreater(turned[3][0],neutral[3][0]+.08)
        for raw in ((.1,.5,.8),(-.5,.1,.4),(0,0,0)):
            self.assertLess(math.dist(c.frame(packet(q0,raw),5)[0][3],neutral[3]),1e-6)

    def test_jump(self):
        h=s.HandPosition(1)
        for pos in [(.1,.2,.3),(.101,.2,.3),(0,0,0),(math.nan,0,0),(.9,.2,.3),(.9,.2,.3)]:
            self.assertEqual(h.update(pos),h.home)
        for _ in range(5):pos=h.update((.15,.2,.3))
        self.assertAlmostEqual(pos[0],.29,delta=.006)

    def test_still(self):
        h=s.HandPosition(0)
        for k in range(60):
            h.update((.1,.2+max(0,k-10)*.01,.3),(1,0,0,0),k/26)
        self.assertEqual(h.position(),h.home)

    def test_placeholder(self):
        t=s.Controllers(sdk_position=True)
        a=t.frame(packet((-1,0,0,0),(-.0065,-.017,-.01)),0)
        self.assertEqual(a[1][1],0)
        b=t.frame(packet((1,0,0,0),(.22,-.1,-.18)),1)
        self.assertEqual(tuple(b[1][3]),t.hands[1].home)

if __name__=='__main__':unittest.main()
