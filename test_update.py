import unittest,io,hashlib,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
import link,wireless

class Updates(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root=Path(folder.name)
        (root/'Neo1USB.apk').write_bytes(b'test')
        p=patch.object(link,'ROOT',root)
        p.start()
        self.addCleanup(p.stop)
        self.target=(8,'0.6.1',hashlib.sha256(b'test').hexdigest())
        self.adb=Mock()

    def test_no_downgrade(self):
        with self.assertRaises(RuntimeError):link.upgrade(self.adb,(9,'1'),self.target)
        self.adb.assert_not_called()

    def test_same(self):
        self.assertFalse(link.upgrade(self.adb,(8,'0.6.1'),self.target))
        self.adb.assert_not_called()

    def test_corrupt(self):
        with self.assertRaises(RuntimeError):link.upgrade(self.adb,(6,'old'),(8,'new','0'*64))
        self.adb.assert_not_called()

    def test_install(self):
        self.adb.side_effect=['Success','versionCode=8 minSdk=24\nversionName=0.6.1']
        self.assertTrue(link.upgrade(self.adb,(6,'old'),self.target))
        self.assertEqual(self.adb.call_args_list[0].args[:2],('install','-r'))

    def test_recheck(self):
        self.adb.side_effect=['Success','versionCode=6\nversionName=old']
        with self.assertRaises(RuntimeError):link.upgrade(self.adb,(6,'old'),self.target)

    def test_bad_signer(self):
        self.adb.side_effect=RuntimeError('INSTALL_FAILED_UPDATE_INCOMPATIBLE')
        with self.assertRaisesRegex(RuntimeError,'签名'):link.upgrade(self.adb,(6,'old'),self.target)
        self.assertEqual(self.adb.call_count,1)

    def test_new_install(self):
        self.adb.side_effect=['Unable to find package','']
        self.assertEqual(link.installed(self.adb),(0,'未安装'))

    @patch('wireless.connect')
    def test_tls_version(self,connect):
        sock=connect.return_value.__enter__.return_value
        for data,want in ((b'',None),(b'\0\0\0\x08\0\x050.6.1',(8,'0.6.1')),(b'\0'*4,None)):
            sock.makefile.return_value=io.BytesIO(data)
            self.assertEqual(wireless.verify({}),want)
