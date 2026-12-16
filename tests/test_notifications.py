"""Mailbox to Slack selection tests using offline mail and portal doubles."""
from threading import Event
from unittest.mock import Mock, patch
from test_flow import unittest, PDF, Items, Obj
from slack_messages import ALL_SECTIONS, PATCH, CHANGES, SETTINGS, MailReport
import sqlite3
import watcher


class Selection(unittest.TestCase):
    def deliver(self, mode, selected, *, data=PDF, scope="QA4", fail=None):
        client=Mock(mode=mode)
        client.send.return_value="12.345"
        logs=[]
        op=Mock(return_value=f"[{scope}] 버전 설정 완료 · 재조회 확인 | 1.10.2_4")
        source=Mock()
        source.pdf.return_value=data
        source.pdf.side_effect=fail
        folder=Obj(Name=watcher.ASIA_FOLDER if scope=="ASIA QA1" else watcher.FOLDER,Items=Items("m1"))
        folder.Items.msg.Subject="MAIL_SUBJECT"
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table seen(id text primary key,state text, stamp real)")
        with patch('watcher.time.sleep'):
            q=watcher.Alerts(client,logs.append,sections=selected)
            try:
                watcher.batch(db,folder,source,0,"apply",q,logs.append,Event(),op,scope)
            finally:
                q.close()
        messages=[c.args[0] for c in client.send.call_args_list]
        return messages, "\n".join(logs), op

    def test_combinations(self):
        for mode in ("webhook","thread"):
            for bits in range(8):
                selected=tuple(k for n,k in enumerate(ALL_SECTIONS) if bits & (1<<n))
                with self.subTest(mode=mode,selected=selected):
                    msgs,logs,op=self.deliver(mode,selected)
                    op.assert_called_once()
                    for label in ("패치일","게임서버 변경 사항","클라이언트 변경 사항","버전 설정 완료"):
                        self.assertIn(label,logs)
                    if not selected:
                        self.assertEqual(msgs,[])
                        continue
                    if mode=="thread":
                        self.assertEqual(len(msgs),1+int(bool(bits&3))+int(bool(bits&4)))
                        self.assertEqual(msgs[0]["text"],"MAIL_SUBJECT")
                    else:
                        self.assertEqual(len(msgs),1)
                        if selected==(SETTINGS,):
                            self.assertNotIn("MAIL_SUBJECT",str(msgs))
                            self.assertEqual(msgs[0]["text"],SETTINGS)
                    full=str(msgs)
                    for label in ("패치일","첨부 |","CDN | Patch Version","패치 내역"):
                        self.assertEqual(label in full,PATCH in selected)
                    for label in (CHANGES,"클라이언트 변경 사항"):
                        self.assertEqual(label in full,CHANGES in selected)
                    for label in (SETTINGS,"버전 설정 완료"):
                        self.assertEqual(label in full,SETTINGS in selected)

    def test_failure_omits_attachment(self):
        for mode in ('thread','webhook'):
            for error in (None,ValueError("read")):
                msgs,logs,op=self.deliver(mode,(SETTINGS,),data=b"broken",fail=error)
                self.assertEqual(len(msgs),2 if mode=="thread" else 1)
                self.assertIn("변경 없음",str(msgs))
                self.assertIn(SETTINGS,str(msgs))
                self.assertNotIn("note.pdf",str(msgs))
                self.assertNotIn("패치 내역",str(msgs))
                op.assert_not_called()

    def test_asia_multiple_attachments(self):
        client=Mock(mode="thread")
        client.send.return_value="1.23"
        alerts=Mock(slack=client)
        alerts.schedule.side_effect=lambda label,job:job()
        report=MailReport(alerts,"ASIA",(SETTINGS,))
        note=dict(target="Asia",details=[],patch_date="2030.03.14",rows=[],cdn="1.10.2_1",
                  server_changes="SERVER_ONLY",client_changes="CLIENT_ONLY")
        op=Mock(return_value="[ASIA QA1] 변경사항 없음 | 1.10.2_1")
        with patch('watcher.parse_asia',return_value=note):
            watcher.handle("ASIA",[("A.pdf",b"a"),("B.pdf",b"b")],"apply",report,Mock(),Event(),op,"ASIA QA1")
        report.finish()
        op.assert_called_once()
        self.assertEqual(client.send.call_count,2)
        self.assertEqual(client.send.call_args.kwargs,dict(parent="1.23"))
        self.assertIn("변경사항 없음",str(client.send.call_args))
        self.assertNotIn("ONLY",str(client.send.call_args_list))
        self.assertIn("CLIENT_ONLY",str(alerts.log.call_args_list))

    def test_conflict_reports_status_only(self):
        client=Mock(mode="webhook")
        alerts=Mock(slack=client)
        alerts.schedule.side_effect=lambda label,job:job()
        report=MailReport(alerts,"subject_hidden",(SETTINGS,))
        op=Mock()
        note=dict(target="Asia",details=[],patch_date="2030.03.14",rows=[])
        with patch('watcher.parse_asia',side_effect=[dict(note,cdn="1.10.2_1"),dict(note,cdn="1.10.2_2")]):
            result=watcher.handle("subject_hidden",[("A.pdf",b"a"),("B.pdf",b"b")],"apply",report,Mock(),Event(),op,"ASIA QA1")
        report.finish()
        self.assertEqual(result,"conflict")
        op.assert_not_called()
        self.assertIn("변경 보류",str(client.send.call_args))
        self.assertNotIn("subject_hidden",str(client.send.call_args))

    def test_off_is_independent(self):
        client=Mock(mode="webhook")
        alerts=Mock(slack=client)
        alerts.schedule.side_effect=lambda label,job:job()
        op=Mock()
        report=MailReport(alerts,"title",(SETTINGS,))
        watcher.handle("title",[("note.pdf",PDF)],"off",report,Mock(),Event(),op)
        report.finish()
        op.assert_not_called()
        self.assertIn("자동화 꺼짐",str(client.send.call_args))
        self.assertNotIn("패치일",str(client.send.call_args))


if __name__=="__main__":
    unittest.main(verbosity=2)
