import json,struct,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
import link,stream,optical,viz

class Height(unittest.TestCase):
    def test_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'seat'
            other=dict(universeID='123',standing=dict(translation=[0,-1.55,0]))
            u=dict(universeID='65421',standing=dict(translation=[1,-1.54999995,2]),seated=dict(translation=[0,-1.55,0]))
            custom=dict(universeID=65421,standing=dict(translation=[0,-.26,0]))
            p.write_text(json.dumps(dict(universes=[u,other,custom])))
            link.migrate_floor(p)
            link.migrate_floor(p)
            a,b,c=json.loads(p.read_text())['universes']
            self.assertEqual(a['standing']['translation'],[1,0,2])
            self.assertEqual(a['seated']['translation'],[0,0,0])
            self.assertEqual((b,c),(other,custom))

    def test_values(self):
        for value,want in [('100',100),('220',220),('178',178),('nan',165),('0',165),('999',165)]:
            with patch.object(Path,'read_text',return_value=value):
                self.assertEqual(stream.read_height(),want)

    def test_live(self):
        mm=bytearray(64)
        hand=stream.HandPosition(0)
        tracker=optical.Optical()
        with patch.object(stream,'HEAD_Y',1.65),patch.dict(viz.S):
            for i,cm in enumerate([165,190,120]):
                stream.set_height(mm,cm)
                self.assertEqual(struct.unpack_from('<I',mm,36)[0],cm)
                self.assertAlmostEqual(hand.home[1],cm/100-.38)
                pos=tracker.step(hand.home,hand.home,(i,(0,0,.55)),i)
                self.assertAlmostEqual(pos[1],hand.home[1])
