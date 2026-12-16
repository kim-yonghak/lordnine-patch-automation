from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
import sys
import subprocess

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bootstrap as b


class Startup(unittest.TestCase):
    def test_missing_browser_only(self):
        with patch.object(b.importlib.util,"find_spec",side_effect=lambda name: None if name=="playwright" else True):
            self.assertEqual(b.missing(),["playwright>=1.51,<2"])

    def test_existing_outlook_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            with patch.multiple(b,HOME=path,LOG=path/"setup.log",OLD=path,PACKAGES=path/"pkgs"),\
                patch.object(b,"attach") as add,patch.object(b,"missing",side_effect=[list(b.REQUIREMENTS),["playwright>=1.51,<2"]]):
                self.assertEqual(b.prepare(),["playwright>=1.51,<2"])
                add.assert_called_with(path)

    def test_no_install_when_available(self):
        with patch.object(b.subprocess,"run") as run:
            b.install([])
            run.assert_not_called()

    def test_no_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            with patch.multiple(b,HOME=path,LOG=path/"setup.log",PACKAGES=path/"pkgs"),\
                 patch.object(b.subprocess,"run",return_value=subprocess.CompletedProcess([],0,b"")) as run:
                installed=b.install(["playwright>=1.51,<2"])
                self.assertTrue(installed.exists())
                cmd=run.call_args.args[0]
                self.assertIn("--target",cmd)
                self.assertNotIn("venv",cmd)
                self.assertNotIn("pywin32>=306,<400",cmd)

    def test_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            with patch.multiple(b,HOME=path,LOG=path/"setup.log",PACKAGES=path/"pkgs"),\
                 patch.object(b.subprocess,"run",return_value=subprocess.CompletedProcess([],1,b"SSLerror https://u:secret@host/hidden")):
                with self.assertRaisesRegex(b.SetupError,"인증서"):
                    b.install(["playwright>=1.51,<2"])
                self.assertFalse(b.PACKAGES.exists())
                self.assertNotIn("secret",b.LOG.read_text(encoding="utf-8"))
                self.assertEqual(list(path.iterdir()),[b.LOG])

if __name__=="__main__":
    unittest.main(verbosity=2)
