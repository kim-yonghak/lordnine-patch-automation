"""Readability and sizing without requiring a desktop."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ui_style as u


def luminance(color):
    rgb = [v/255 for v in bytes.fromhex(color[1:])]
    return sum(k*(c/12.92 if c<=0.04045 else ((c+0.055)/1.055)**2.4)
               for k,c in zip((0.2126,0.7152,0.0722),rgb))


class Theme(unittest.TestCase):
    def test_contrast(self):
        pairs=[(u.TEXT,u.BG),(u.TEXT,u.CARD),(u.TEXT,u.FIELD),(u.TEXT,u.SELECT),
               (u.SUB,u.CARD),(u.SUB,u.FIELD),(u.MINT,u.PICK),(u.MINT,u.CARD),
               (u.AMBER,u.CARD),(u.BLUE,u.CARD),(u.FADED,u.DISABLED),(u.PINK,u.FIELD)]
        style=Mock()
        with patch.object(u.ttk,"Style",return_value=style):
            u.install_theme(Mock())
        for c in style.configure.call_args_list:
            if c.args[0].endswith("TButton"):
                pairs.append((c.kwargs["foreground"],c.kwargs["background"]))
        for pair in pairs:
            with self.subTest(pair=pair):
                low,high=sorted(map(luminance,pair))
                self.assertGreaterEqual((high+.05)/(low+.05),4.5)

    def test_main_size(self):
        for w,h in ((1366,768),(1920,1080),(1280,720)):
            root=Mock()
            root.winfo_screenwidth.return_value=w
            root.winfo_screenheight.return_value=h
            root.winfo_reqwidth.return_value=992
            root.winfo_reqheight.return_value=717
            u.size_main(root)
            width,height=map(int,root.geometry.call_args.args[0].split("+")[0].split("x"))
            self.assertLessEqual(height,h-96)
            self.assertLessEqual(width,w-32)
            self.assertLessEqual(root.minsize.call_args.args[0],width)
            self.assertLessEqual(root.minsize.call_args.args[1],height)


if __name__=="__main__":
    unittest.main(verbosity=2)
