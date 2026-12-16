"""App-specific synthetic QA4 sign-in tests. No access to Windows or any website."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import portal
from qa4 import Stop


class Accounts(unittest.TestCase):
    def setUp(self):
        portal.clear_session()
        self.win=SimpleNamespace(CredWrite=Mock(),CredRead=Mock())
        override=patch.dict(sys.modules,{"win32cred":self.win})
        override.start()
        self.addCleanup(override.stop)
        self.addCleanup(portal.clear_session)

    def test_session_worker(self):
        with patch.dict(sys.modules,{"win32cred":None}):
            portal.store_login(" qa-test ","  예시  ",persist=False)
            with ThreadPoolExecutor(max_workers=1) as pool:
                self.assertEqual(pool.submit(portal.login_data).result(),("qa-test","  예시  "))
        portal.clear_session()
        with self.assertRaises(Stop):
            portal.login_data()
        self.win.CredRead.assert_not_called()
        self.win.CredWrite.assert_not_called()

    def test_error_code_redacted_and_session_retry(self):
        self.win.CredWrite.side_effect=OSError(5,"secret_marker")
        with self.assertRaisesRegex(Stop,"Windows 5") as error:
            portal.store_login("test","secret_marker")
        self.assertNotIn("secret_marker",str(error.exception))
        portal.store_login("test","secret_marker",persist=False)
        self.assertEqual(portal.login_data(),("test","secret_marker"))
        self.win.CredRead.assert_not_called()
        self.assertEqual(self.win.CredWrite.call_count,1)

    def test_reject_empty(self):
        for a,b in [("  ","secret"),("test","")]:
            with self.assertRaises(Stop):
                portal.store_login(a,b,persist=False)
            with self.assertRaises(Stop):
                portal.login_data()
        self.win.CredWrite.assert_not_called()

    def test_unicode_fallback(self):
        mem={}
        def write(data,flags):
            if not isinstance(data["CredentialBlob"],str):
                raise TypeError("Need unicode")
            mem.update(data)
        self.win.CredWrite.side_effect=write
        self.win.CredRead.side_effect=lambda *_:mem
        portal.store_login("person","fixture㉿")
        self.assertEqual(portal.login_data(),("person","fixture㉿"))
        self.assertEqual(mem["TargetName"],portal.TARGET)
        self.assertEqual(mem["Type"],1)
        self.assertEqual(mem["Persist"],2)

    def test_wrong_readback_not_used(self):
        self.win.CredRead.return_value={"UserName":"old","CredentialBlob":"old-secret"}
        with self.assertRaises(Stop):
            portal.store_login("new","new-secret")
        with self.assertRaises(Stop):
            portal.login_data()

    def test_readback_failure_redacted(self):
        self.win.CredRead.side_effect=RuntimeError("testsecret")
        with self.assertRaisesRegex(Stop,"읽기") as err:
            portal.store_login("new","testsecret")
        self.assertNotIn("testsecret",str(err.exception))

if __name__=="__main__":
    unittest.main(verbosity=2)
