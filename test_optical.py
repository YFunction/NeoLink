import unittest
from unittest.mock import patch
import optical
import stream
from test_motion import packet


class Tracking(unittest.TestCase):
    def test_loss(self):
        t=optical.Optical()
        home=(0,0,0)
        for i in range(31):
            p=t.step(home,home,(i/30,(min(i,20)*.01,0,.5)),i/30)
        self.assertAlmostEqual(p[0],.20,delta=.002)
        self.assertEqual(t.step(home,home,None,1.1),p)
        for i in range(1,25):
            p=t.step(home,home,None,1.1+i/30)
        self.assertEqual(p,home)

    @patch('viz.save_cfg')
    @patch('pathlib.Path.write_text')
    def test_bridge(self,write,save):
        bus=bytearray(96)
        c=stream.Controllers(bus=bus)
        q=(1,0,0,0)
        for i in range(101):
            t=i/25
            optical.publish(bus,0,(min(i,20)*.01,.05,.5),t)
            hands=c.frame(packet(q,(.3,.2,.1),255 if i>=50 else 0),t)
            if i==49:
                self.assertAlmostEqual(hands[0][3][0],-.04,delta=.003)
                self.assertEqual(tuple(hands[1][3]),stream.arm_position(c.hands[1].home,hands[1][2]))
        self.assertAlmostEqual(hands[0][3][0],-.24)
        write.assert_called_once()
        self.assertIsNone(optical.read(bus,0,5))
        optical.publish(bus,0,(float('nan'),0,.5),5)
        self.assertIsNone(optical.read(bus,0,5))

    def test_image(self):
        import sys
        sys.path.insert(0,'visionlib')
        try:
            import cv2 as cv
            import numpy as np
        except ImportError:
            self.skipTest('Optional camera dependencies unavailable')
        detector=optical.detector_for(cv)
        d=cv.aruco.getPredefinedDictionary(cv.aruco.DICT_4X4_50)
        def frame(x,y,size):
            gray=np.full((720,1280),255,np.uint8)
            for i,cx in enumerate((x,960)):
                a,b=cx-size//2,y-size//2
                gray[b:b+size,a:a+size]=cv.aruco.generateImageMarker(d,i,size)
            return optical.locate(cv,np,gray,detector,1000)
        start=frame(760,360,110)
        end=frame(360,160,110)
        closer=frame(360,160,138)
        self.assertAlmostEqual(end[0][0][0]-start[0][0][0],.2,delta=.005)
        self.assertAlmostEqual(end[0][0][1]-start[0][0][1],.1,delta=.005)
        self.assertAlmostEqual(closer[0][0][2]-end[0][0][2],-.10,delta=.005)
        self.assertAlmostEqual(end[1][0][0],start[1][0][0],delta=.005)
