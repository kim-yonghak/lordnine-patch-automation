"""End-to-end mailbox simulation; all Slack and portal operations are doubles."""
import json
import sqlite3
from unittest.mock import Mock,patch
from threading import Event
from test_flow import Items, Obj, PDF, unittest
from slack_messages import ThreadSlack, val
import watcher
import app

SUBJECT="[DEMO] 패치 테스트"
CHANNEL="C11111111"


class Threads(unittest.TestCase):
    def setUp(self):
        self.logs=[]
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("create table seen(id text primary key,state text, stamp real)")
        self.sent=[]
        self.op=Mock(return_value="[QA1] 완료\nAOS 3 → 4\n\n[QA4] 완료\nPC 3 → 4")
        self.bot=ThreadSlack("xoxb-example-only",CHANNEL,self.request)
        self.responses=[]

    def request(self,service,url,*,headers,payload,limit):
        assert service=="Slack" and url=="https://slack.com/api/chat.postMessage"
        assert headers["Authorization"]=="Bearer xoxb-example-only"
        self.sent.append(payload)
        if self.responses:
            obj=self.responses.pop(0)
            if isinstance(obj,Exception):
                raise obj
            return json.dumps(obj).encode()
        return json.dumps({"ok":True,"channel":CHANNEL,"ts":str(len(self.sent))+".000001"}).encode()

    def deliver(self,ids,client=None,pdf=PDF,subject=SUBJECT):
        with patch("watcher.time.sleep"):
            queue=watcher.Alerts(client or self.bot,self.logs.append)
            try:
                for mid in ids:
                    folder=Obj(Name=watcher.FOLDER,Items=Items(mid))
                    folder.Items.msg.Subject=subject
                    watcher.batch(self.db,folder,Obj(pdf=lambda *_:pdf),0,"apply",queue,self.logs.append,
                                  Event(),self.op,"QA1 + QA4")
            finally:
                queue.close()
        self.assertNotIn(self.bot.secret,str(self.logs))

    def assert_server_divider(self,body):
        blocks=body["blocks"]
        index=next(i for i,b in enumerate(blocks) if b.get("text",{}).get("text")=="*게임서버 변경 사항*")
        self.assertGreater(index,0)
        self.assertEqual(blocks[index-1],{"type":"divider"})

    def test_aligned_site_results(self):
        self.op.return_value=(
            "[QA1] 버전 설정 완료 · 재조회 확인 | 1.10.3_0\n"
            "AOS 수정 1.10.3 patchVersion 0 빈 JSON 복구\n"
            "iOS 신규 1.10.3 patchVersion 0 추가\n"
            "PC 신규 1.10.3 patchVersion 0 추가\n\n"
            "[QA4] 조회 전용 · 저장 없음 | 1.10.3_12\n"
            "AOS 수정 1.10.3 patchVersion 9 → 12\n"
            "iOS 동일 1.10.3 patchVersion 12\n"
            "PC 신규 1.10.3 patchVersion 12 추가")
        self.deliver(["thread"])
        hook=Mock(mode="webhook")
        self.deliver(["hook"],hook)
        for message in (self.sent[-1],hook.send.call_args.args[0]):
            blocks=[b["text"] for b in message["blocks"] if b.get("text",{}).get("text","").startswith("```")]
            self.assertEqual(len(blocks),2)
            for block in blocks:
                self.assertEqual(block["type"],"mrkdwn")
                self.assertTrue(block["verbatim"])
                lines=block["text"].splitlines()
                self.assertEqual([lines[0],lines[-1]],["```","```"])
                self.assertEqual(len(lines),5)
                self.assertEqual([r[:5] for r in lines[1:4]],["AOS  ","iOS  ","PC   "])
                for marker in ["1.10.3","patchVersion"]:
                    self.assertEqual(len({row.index(marker) for row in lines[1:4]}),1)
            self.assertIn("PC   신규  1.10.3  patchVersion 0  추가",blocks[0]["text"])
            self.assertIn("patchVersion 9 → 12",blocks[1]["text"])

    def test_unexpected_lines_remain_literal(self):
        from slack_messages import payload
        text="[QA4] 조회 전용\nAOS 수정 1.10.3 patchVersion 0 빈 JSON 복구\niOS 신규 1.10.3 patchVersion 0 추가\nPC 신규 1.10.3 patchVersion 0 추가 ``` <!channel>"
        blocks=payload("운영툴 설정",[text])["blocks"]
        self.assertEqual([b["text"]["text"] for b in blocks],text.splitlines())
        self.assertTrue(all(b["text"]["type"]=="plain_text" for b in blocks))

    def test_threads_same_subject(self):
        self.deliver(["1","1","2"])
        self.assertEqual(len(self.sent),6)
        for i in (0,3):
            root,detail,settings=self.sent[i:i+3]
            self.assertEqual(root["text"],SUBJECT)
            self.assertNotIn("thread_ts",root)
            for reply in (detail,settings):
                self.assertEqual(reply["thread_ts"],str(i+1)+".000001")
                self.assertFalse(reply["reply_broadcast"])
            self.assertIn("CDN",str(detail))
            self.assert_server_divider(detail)
            self.assertIn("운영툴 설정",str(settings))
            self.assertEqual(sum(b["type"]=="divider" for b in settings["blocks"]),2)
        self.assertEqual(self.op.call_count,2)

    def test_no_orphan(self):
        self.responses=[{"ok":False,"error":"missing_scope"}]
        self.deliver(["a","b"])
        self.assertEqual(len(self.sent),4)
        self.assertIn("missing_scope",str(self.logs))
        self.assertEqual(self.op.call_count,2)
        self.assertEqual(self.sent[-1]["thread_ts"],"2.000001")

    def test_no_duplicate_on_timeout(self):
        self.responses=[watcher.NetworkError("Slack",0)]
        self.deliver(["a"])
        self.assertEqual(len(self.sent),1)
        self.op.assert_called_once()

    def test_webhook_one_per_mail(self):
        hook=Mock(mode="webhook")
        self.deliver(["a"],hook)
        hook.send.assert_called_once()
        body=hook.send.call_args.args[0]
        self.assertEqual(body["text"],SUBJECT)
        self.assertIn("패치 내역",str(body))
        self.assert_server_divider(body)
        self.assertIn("운영툴 설정",str(body))
        self.assertIn("divider",str(body))
        self.assertNotIn("thread_ts",body)

    def test_bad_note(self):
        self.deliver(["a"],pdf=b"bad",subject="")
        self.op.assert_not_called()
        self.assertIn("제목 없음",self.sent[0]["text"])
        self.assertIn("분석 실패",str(self.sent[1]))
        self.assertIn("QA1 + QA4 변경 없음",str(self.sent[1]))

    def test_blanks(self):
        for raw in ("",None," ","-","해당 없음"):
            self.assertEqual(val(raw),"없음")
        note={"target":"","patch_date":"","details":[],"server_changes":" ", "rows":[[],[],[],
              ["DB","",""],["API","auth\nnoti\nlog",""],["CDN","Patch Version",""],["DBPlan","",""]]}
        s=watcher.summary(note,"","")
        for text in ("DB | 버전 없음 / SQL 없음","auth 없음 / noti 없음 / log 없음",
                     "CDN | Patch Version | 없음","DBPlan | 없음","게임서버 변경 사항\n없음","클라이언트 변경 사항\n없음"):
            self.assertIn(text,s)
        self.assertNotIn("\n\n",s)

    def test_manual_trial(self):
        with patch.object(app,"run") as watch,patch.object(app,"process_selected") as portal:
            app.test_thread_delivery(self.bot,self.logs.append,Mock(wait=Mock(return_value=False)))
            self.assertEqual(len(self.sent),2)
            self.assertEqual(self.sent[1]["thread_ts"],"1.000001")
            portal.assert_not_called()
            watch.assert_not_called()

    def test_credentials(self):
        for token,chan in (("bad",CHANNEL),("xoxb-example","https://example.invalid")):
            with self.assertRaises(ValueError):
                app.destination_for("thread",token,print,chan)
        self.assertEqual(app.destination_for("thread","xoxb-example",print,CHANNEL).channel,CHANNEL)


if __name__=="__main__":
    unittest.main(verbosity=2)
