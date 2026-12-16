"""Synthetic first-page cells for both ASIA templates. No mail or live clients."""
from test_qa4 import unittest
from unittest.mock import patch
from threading import Event
from unittest.mock import Mock
import asia_note as reader
import watcher
from sites import ASIA

SUBJECT="[ASIA_DEMO] 30.03.14 DEV 패치내역 (3/22 타겟 2차 빌드)"


def table():
    return [
        ["","Target Update","2030. 03. 22","",None,None],
        [None,"[Patch Desk_ASIA] 2030.03.14 Dev 패치내역",None,None,None,None],
        [None,"작업 구분","작성 여부","항목","","내용"],
        ["","게임 서버","작성완료","작업 내용","- 서버 수정",None],
        [None,"클라이언트","작성완료","CDN 업로드 S(cid:22539) 경로","folder/1.10.2/7",None],
        [None,None,None,"버전 정보","Client Version1.10.2\nPatch Version1.10.2_1",None],
        [None,None,None,"작업 내용","- 화면 수정",None],
        [None,"DB","작성완료","S(cid:22539) 경로","db/path",None],
        [None,None,None,"작업 내용","- DB 수정",None],
    ]


class Dev(unittest.TestCase):
    def mock_page(self,tab):
        opened=patch.object(reader.pdfplumber,"open")
        obj=opened.start()
        self.addCleanup(opened.stop)
        obj.return_value.__enter__.return_value.pages=[Mock(extract_table=Mock(return_value=tab))]

    def test_dev(self):
        self.mock_page(table())
        self.assertTrue(reader.is_asia(b''))
        n=reader.parse_asia(b'',SUBJECT)
        self.assertEqual((n['patch_date'],n['target'],n['cdn']),('2030.03.14','ASIA 패치 · 30.03.22 타겟','1.10.2_1'))
        self.assertEqual(n['server_changes'],'- 서버 수정')
        self.assertEqual(n['client_changes'],'- 화면 수정')
        self.assertIn('DB | db/path',n['details'])
        self.assertIn('DB 변경 | - DB 수정',n['details'])
        with self.assertRaises(reader.NoteError):
            reader.parse_asia(b'',SUBJECT.replace('.14 ','.13 '))

    def test_header_layout(self):
        tab=table()
        tab[2][4:]=['내용',None]
        self.mock_page(tab)
        self.assertEqual(reader.parse_asia(b'',SUBJECT)['cdn'],'1.10.2_1')
        tab[2][4:]=['다른 항목','내용']
        with self.assertRaises(reader.NoteError):
            reader.parse_asia(b'',SUBJECT)

    def test_missing_or_conflicting_version(self):
        tab=table()
        self.mock_page(tab)
        op=Mock()
        for label,state in [('Client Version1.10.2','empty'),
                            ('Client Version1.10.2\nPatch Version1.10.1_1','parse_error'),
                            ('Client Version1.10.2\nPatch Version1.10.2_1\nPatch Version1.10.2_2','parse_error')]:
            tab[5][4]=label
            result=watcher.handle(SUBJECT,[('dev.pdf',b'')],'apply',Mock(),Mock(),Event(),op,ASIA.display)
            self.assertEqual(result,state)
        op.assert_not_called()

    def test_hotfix_layout(self):
        tab=table()
        tab[0]=["","Target","2030.03.09","",None,None]
        tab[1][1]="[Hotfix] ASIA 2030.03.15 Dev 패치내역"
        tab[2]=[None,"구분","작성여부","항목","내용",None]
        tab[3][3]="패치 내용 설명"
        tab[5][4:]=["Client Version\nPatch Version","1.10.1\n1.10.1_5"]
        self.mock_page(tab)
        n=reader.parse_asia(b'','[ASIA_DEMO] 30.03.15 Hotfix DEV 패치내역')
        self.assertEqual((n['cdn'],n['server_changes']),('1.10.1_5','- 서버 수정'))


if __name__=='__main__':
    unittest.main(verbosity=2)
