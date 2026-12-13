import json, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import wireless as w

class DynamicAddress(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory(dir='out')
        self.addCleanup(d.cleanup)
        state=patch.object(w,'STATE',Path(d.name)/'wifi.json')
        state.start()
        self.addCleanup(state.stop)
        self.cfg=dict(host='192.0.2.1',token='42'*32,pin='12'*32)
        w._save(self.cfg)

    def test_known(self):
        with patch.object(w,'verify'),patch.object(w,'discover') as lookup:
            w.resolve(self.cfg)
            lookup.assert_not_called()

    def test_dhcp_change(self):
        expected=dict(self.cfg,host='192.0.2.44')
        with patch.object(w,'verify',side_effect=[TimeoutError(),None]) as tls,patch.object(w,'discover',return_value=expected['host']):
            w.resolve(self.cfg)
            self.assertEqual(2,tls.call_count)
            self.assertEqual(expected,self.cfg)
            self.assertEqual(expected,json.loads(w.STATE.read_text()))

    def test_reject_wrong_cert(self):
        old=w.STATE.read_bytes()
        with patch.object(w,'verify',side_effect=OSError('wrong pin')),patch.object(w,'discover',return_value='192.0.2.3'):
            with self.assertRaises(OSError):w.resolve(self.cfg)
        self.assertEqual(old,w.STATE.read_bytes())
        self.assertEqual('192.0.2.1',self.cfg['host'])

    def test_reconnect(self):
        with patch.object(w,'verify') as tls,patch.object(w,'discover',return_value='192.0.2.8'):
            w.resolve(self.cfg,stale=True)
            tls.assert_called_once()
            self.assertEqual('192.0.2.8',self.cfg['host'])

    def test_manual(self):
        with patch.object(w,'verify') as tls,patch.object(w,'discover') as lookup:
            w.resolve(self.cfg,'192.0.2.9')
            self.assertEqual('192.0.2.9',json.loads(w.STATE.read_text())['host'])
            with self.assertRaises(ValueError):w.resolve(self.cfg,'invalid')
            tls.assert_called_once()
            lookup.assert_not_called()

    def test_no_reply(self):
        with patch.object(w,'verify',side_effect=TimeoutError()),patch.object(w,'discover',return_value=None):
            with self.assertRaises(TimeoutError):w.resolve(self.cfg)
        self.assertEqual(self.cfg,json.loads(w.STATE.read_text()))

    def test_domain_separation(self):
        key=bytes(32)
        self.assertNotEqual(w.packet(key,b'NLQ1',bytes(16)),w.packet(key,b'NLR1',bytes(16)))

if __name__=='__main__':unittest.main()
