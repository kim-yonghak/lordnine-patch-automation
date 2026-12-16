"""Synthetic inputs only. No real emails, webhooks or operating tools."""
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

import pdfplumber
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patchnote as pn
from watcher import handle

PDF = Path(__file__).with_name("fixture.pdf").read_bytes()
HEADER = "Target 2030.03.16\n2030.03.11_V2 Dev 패치내역"
SUBJECT = "[DEMO] 30.03.11_V2 Dev 패치내역 (3월 16일 타겟 추가 패치)"


class PatchNote(unittest.TestCase):
    def test_supported_headers(self):
        for label in ("Dev", "QA", "QA1", "[QA1] Dev", "QA4", "Dev (QA)"):
            for rev in ("", "_V2", "_v3", "-V12"):
                text = HEADER.replace("Dev", label).replace("_V2", rev)
                subject = SUBJECT.replace("Dev", label).replace("_V2", rev)
                with self.subTest(text=text):
                    target, date, revision = pn.parse_dates(text,subject)
                    self.assertEqual(target.strftime("%Y.%m.%d"), "2030.03.16")
                    self.assertEqual(date, "2030.03.11")
                    self.assertEqual(revision,rev[2:])

    def test_reject_mismatch(self):
        for bad in ("30.03.10_V2 QA1", "2030.03.11_V3 Dev", "3월 17일 타겟"):
            with self.assertRaises(pn.NoteError):
                pn.parse_dates(HEADER,bad)

    def test_reject_invalid_header(self):
        for bad in (HEADER.replace("Dev","QA2"),HEADER.replace("Dev","Live"),
                    HEADER+"\n2030.03.10 Dev 패치내역",HEADER.replace("11_V2","32")):
            with self.assertRaises(pn.NoteError):
                pn.parse_dates(bad,SUBJECT)

    def test_source_tags(self):
        for text in ("Patch Version : 1.10.2_4", "QA1 Patch Version : 1.10.2_4",
                     "Patch Version [QA] : 1.10.2_4", "Patch Version : 1.10.2_4 (QA1)",
                     "Patch Version : QA1: 1.10.2_4", "[QA] CDN Patch Version：1.10.2_4"):
            self.assertEqual(pn.cdn_version("Client Version : 1.10.2\n"+text),"1.10.2_4")

    def test_first_build(self):
        for text in ("Patch Version : 1.10.3", "QA1 Patch Version：1.10.3", "Patch Version : 1.10.3_0"):
            self.assertEqual(pn.cdn_version("Client Version : 1.10.3\n"+text),"1.10.3_0")

    def test_first_build_mismatch(self):
        for text in ("Client Version : 1.10.2\nPatch Version : 1.10.3",
                     "Patch Version : 1.10.3_", "Patch Version : 1.10.3\n1.10.4"):
            with self.assertRaises(pn.NoteError):
                pn.cdn_version(text)

    def test_no_patch(self):
        for text in ("", "없음", "Client Version : 1.10.2", "Client Version : 1.10.3\nPatch Version : ", "Patch Version : 없음"):
            self.assertEqual(pn.cdn_version(text),"")

    def test_ambiguous_values(self):
        for tail in ("1.10.2_4\n1.10.2_5", "1.10.2_4\nPatch Version : 1.10.2_4",
                     "1.10.2_4 (LIVE)", "1.10.2_4 (QA2)", "1.10.2_4.5"):
            with self.assertRaises(pn.NoteError):
                pn.cdn_version("Patch Version : "+tail)

    def test_source_to_fixed_operation(self):
        with pdfplumber.open(Path(__file__).with_name("fixture.pdf")) as pdf:
            _, cells = pn.table_cells(pdf.pages[0])
        for label in ("QA", "QA1", "Dev"):
            cells["클라이언트"] = [("버전정보", "Client Version : 1.10.2\nPatch Version : 1.10.2_4")]
            posts=[]
            action=Mock(return_value="OK")
            with patch.object(pn,"table_cells",return_value=(HEADER.replace("Dev", label),cells)):
                state=handle(SUBJECT.replace("Dev",label),[("note.pdf",PDF)],"apply",
                             posts.append,lambda _:None,Event(),action)
            self.assertEqual(state,"finished")
            self.assertEqual(action.call_count,1)
            self.assertEqual(action.call_args.args[:2],("1.10.2_4","apply"))
            self.assertIn("30.03.16 타겟 추가 패치",posts[0])
            self.assertIn("문서 수정본 V2",posts[0])

    def test_no_action_on_mismatch(self):
        action=Mock()
        posts=[]
        state=handle("30.03.09_V2 QA1 패치내역",[("note.pdf",PDF)],"apply",
                     posts.append,lambda _:None,Event(),action)
        self.assertEqual(state,"parse_error")
        action.assert_not_called()
        self.assertIn("QA4 변경 없음",posts[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
