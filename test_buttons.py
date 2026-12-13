import unittest
from vrchat_pad import VivePad

class Buttons(unittest.TestCase):
    def setUp(self):
        self.pad=VivePad()
    def send(self,x,y,t,hand=0,single=False,back=0,trig=0):
        return self.pad.map(hand,(x,y,back,0,0,0,0,trig,8,0),0,t,single)[0]
    def test_idle(self):
        for i in range(20):
            self.assertEqual(self.send(124,202,i*.04)[:6],(128,128,0,0,0,0))
    def test_axes(self):
        for hand,x,y,expected in [(0,124,204,(122,7)),(1,216,128,(255,128)),(1,128,208,(128,1))]:
            self.send(128,128,0,hand)
            k=self.send(x,y,.10,hand)
            self.assertEqual(k[:2],expected)
            self.assertEqual(k[4],1)
            self.assertEqual(self.send(0,0,.16,hand)[:6],(128,128,0,0,0,0))
    def test_menu(self):
        self.assertEqual(self.send(0,0,0,back=1)[2:6],(0,0,0,1))
        self.send(128,128,.05,1)
        self.assertEqual(self.send(128,32,.15,1)[4:6],(0,1))
    def test_grip(self):
        for t in range(14):k=self.send(128,128,t*.04)
        self.assertEqual(k[3:5],(1,0))
        self.assertEqual(self.send(0,0,.56)[3],0)
    def test_one(self):
        for t in (0,.08,.12):self.send(128,128,t,single=True)
        self.assertEqual(self.send(0,0,.20,single=True)[4],1)
        self.assertEqual(self.send(0,0,.34,single=True)[4],0)
    def test_trigger(self):
        self.assertEqual(self.send(0,0,0,trig=255)[7],255)
