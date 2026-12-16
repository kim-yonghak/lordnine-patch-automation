"""Radzen-like controls and alert dispatch, entirely offline."""
import os
from threading import Event
from unittest.mock import patch, Mock
import test_flow as flow
from test_qa4 import Path, unittest, CLIENTS, Stop, Tool, sample
import watcher
import app

FILE=Path(__file__).with_name("fixture.pdf")


class Delivery(unittest.TestCase):
    def test_local_once(self):
        logs=[]
        alerts=watcher.Alerts(watcher.Local(logs.append), logs.append)
        try:
            with patch.object(watcher.Slack,"post") as send:
                def fail(*a):
                    raise Stop("button")
                self.assertEqual(watcher.handle("QA1",[("x.pdf",flow.PDF)],"preview",alerts.post,
                                               logs.append,Event(),fail),"review")
                send.assert_not_called()
        finally:
            alerts.close()
        self.assertEqual(sum("[QA4] 처리 중단" in x for x in logs),1)
        self.assertEqual(sum("CDN |" in x for x in logs),1)

    def test_alerts_on_failure(self):
        logs=[]
        fake=Mock(mode="webhook")
        with patch("watcher.time.sleep"):
            alerts=watcher.Alerts(fake,logs.append)
            try:
                def fail(*a):
                    raise Stop("연필")
                watcher.handle("QA1",[("x.pdf",flow.PDF)],"apply",alerts.post,logs.append,Event(),fail)
            finally:
                alerts.close()
        self.assertEqual(fake.post.call_count,2)
        self.assertIn("CDN |",fake.post.call_args_list[0].args[0])
        self.assertIn("처리 중단",fake.post.call_args_list[1].args[0])
        self.assertEqual(sum("Slack 전송 완료" in x for x in logs),2)

    def test_slack_failure_does_not_repeat_write(self):
        logs=[]
        fake=Mock(mode="webhook")
        fake.post.side_effect=watcher.NetworkError("Slack",403)
        op=Mock(return_value="saved")
        with patch("watcher.time.sleep"):
            alerts=watcher.Alerts(fake,logs.append)
            try:
                watcher.handle("QA1",[("x.pdf",flow.PDF)],"apply",alerts.post,logs.append,Event(),op)
            finally:
                alerts.close()
        op.assert_called_once()
        self.assertEqual(sum("HTTP 403" in x for x in logs),2)

    def test_modes(self):
        s=app.watch_prompt("preview","local","local")
        self.assertIn("저장 없음",s)
        self.assertIn("Slack 끔",s)
        s=app.watch_prompt("apply","webhook","DM")
        self.assertIn("실제 저장",s)
        self.assertIn("Slack 켬",s)

    def test_bad_file_offline(self):
        path=Mock(stem="sample")
        path.name="invalid.pdf"
        path.read_bytes.return_value=b"invalid"
        with patch.object(app,"process") as op,patch.object(watcher.Slack,"post") as send:
            self.assertEqual(app.compare_pdf(path,lambda _:None,Event(),True),"parse_error")
            op.assert_not_called()
            send.assert_not_called()


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        flow.Browser.setUpClass()

    @classmethod
    def tearDownClass(cls):
        flow.Browser.tearDownClass()

    def setUp(self):
        self.case=flow.Browser("test_mail_to_version")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.page=self.case.page
        self.page.evaluate("localStorage.radzen=1")

    def test_read_only_local_pdf(self):
        logs=[]
        def operate(version,mode,report,cancel,local_ip):
            self.assertEqual(mode,"preview")
            self.assertTrue(local_ip)
            return self.case.operate(version,mode,report,cancel)
        with patch.object(app,"process",side_effect=operate),patch.object(watcher.Slack,"post") as send:
            self.assertEqual(app.compare_pdf(FILE,logs.append,Event(),True),"finished")
            send.assert_not_called()
        self.assertEqual(sum("JSON 읽기 완료" in x for x in logs),3)
        self.assertIn("조회 전용",logs[-1])
        self.assertIsNone(self.page.evaluate("localStorage.count"))

    def test_wrong_or_duplicate_controls(self):
        self.page.evaluate("localStorage.ok=1")
        tool=Tool(self.page,lambda _:None)
        row=tool.load()[0]
        for labels in (["unknown"],["delete"],["edit","edit"],["edit","delete"],["save"],["cancel"],["test"]):
            with self.subTest(labels=labels):
                self.page.evaluate("""labels=>grid.rows[0].cells[8].innerHTML=labels.map(label=>
                 '<button class="rz-button" onclick="bad()"><i class="rzi">'+label+'</i></button>').join('')""",labels)
                with self.assertRaises(Stop):
                    tool.command(row)
                self.assertIsNone(self.page.evaluate("localStorage.bad"))

    def test_radzen_save_and_untouched_rows(self):
        self.assertIn("재조회 확인",self.case.operate("1.10.2_5","apply",lambda _:None,Event()))
        self.assertEqual(self.page.evaluate("localStorage.count"),"3")
        rows=self.page.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(rows[3:],self.case.rows[3:])
        self.assertEqual(rows[:3],[sample(c,patch="5") for c in CLIENTS])


if __name__=="__main__":
    unittest.main(verbosity=2)
