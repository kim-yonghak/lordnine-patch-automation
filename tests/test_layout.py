"""Offline regression checks for Slack layouts and Insert/Update dialogs."""
from test_qa4 import unittest, sample, CLIENTS, Tool, Stop
import test_qa4 as fixture
from qa4 import Entry, make_plan
from slack_messages import payload
import json


class Layout(unittest.TestCase):
    def test_result_labels(self):
        for prefix in ("dev","lab"):
            for suffix, platform in (("aos","AOS"),("ios","iOS"),("pc","PC")):
                src=Entry(*sample(prefix+suffix,"1.10.2","4")[1:])
                created=make_plan(src,"1.10.3","0")
                repair=make_plan(src,"1.10.3","0",repair=True)
                for recovered in (True, False):
                    self.assertEqual(created.label(restored=recovered),
                                     f"{platform} 신규 1.10.3 patchVersion 0 추가")
                self.assertEqual(repair.label(restored=True),f"{platform} 수정 1.10.3 patchVersion 0 빈 JSON 복구")
                self.assertEqual(repair.label(restored=False),f"{platform} 동일 1.10.3 patchVersion 0")
                self.assertEqual(make_plan(src,"1.10.2","5").label(),f"{platform} 수정 1.10.2 patchVersion 4 → 5")
                self.assertEqual(make_plan(src,"1.10.2","4").label(),f"{platform} 동일 1.10.2 patchVersion 4")

    def test_block_boundaries(self):
        parts=["메일 제목","패치 내역\nDB | 버전 없음\r\n게임서버 변경 사항\n- 변경 1\n- 변경 2\n클라이언트 변경 사항\n없음",
               "운영툴 설정\n[QA4] 처리 중단\n저장 확인 플랫폼 | 없음"]
        data=json.loads(json.dumps(payload(parts[0],parts)))
        lines=[b["text"]["text"].strip("*") if b["type"]!="divider" else "|" for b in data["blocks"]]
        self.assertEqual(lines,["메일 제목","|","패치 내역","DB | 버전 없음","|",*parts[1].splitlines()[2:],"|",*parts[2].splitlines()])

    def test_keep_result(self):
        status="운영툴 설정\n[QA1] 완료\nAOS\niOS\nPC"
        data=payload("메일",["메일","패치 내역\n"+"- 항목\n"*120,status,"[QA4] 완료\nAOS\niOS\nPC"])
        self.assertLessEqual(len(data["blocks"]),50)
        lines=[b["text"]["text"] for b in data["blocks"] if "text" in b]
        self.assertEqual(lines[-9:],status.splitlines()+["[QA4] 완료","AOS","iOS","PC"])

    def test_failure_layout(self):
        from unittest.mock import Mock
        from slack_messages import MailReport
        alerts=Mock()
        alerts.slack.mode="webhook"
        report=MailReport(alerts,"메일")
        report.settings("[QA4] 처리 중단 | 변경 비교 및 사유 확인 | CProjectName 비교 열 확인 실패\n저장 확인 플랫폼 | 없음")
        self.assertEqual(report.parts[0].splitlines(),["운영툴 설정","[QA4] 처리 중단","단계 | 변경 비교 및 사유 확인",
                                                      "사유 | CProjectName 비교 열 확인 실패","저장 확인 플랫폼 | 없음"])

    def test_text_safety(self):
        data=payload("메일",["패치 내역\n<!channel>\n<@U12345678>"])
        self.assertTrue(all(b["text"]["type"]=="plain_text" for b in data["blocks"]))


class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.Fixture.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixture.Fixture.tearDownClass()

    def setUp(self):
        self.case=fixture.Fixture("test_create")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.p=self.case.p
        self.entry=Entry(*sample(CLIENTS[0])[1:])
        self.plan=make_plan(self.entry,"1.10.3","0")

    def open(self,plan):
        self.p.evaluate("""a=>{localStorage.radzen=1;addRow();working=a;reason()}""",
                        list(plan.after.fields)+[plan.after.config])

    def test_new_without_expander(self):
        self.open(self.plan)
        self.p.evaluate("for(const row of comparison.rows)row.deleteCell(0)")
        self.case.tool.reason(self.plan)
        self.assertEqual(self.case.count(),1)
        self.assertEqual(self.p.evaluate("JSON.parse(localStorage.rows)[0]"),sample(CLIENTS[0],"1.10.3","0"))

    def test_edit_requires_original(self):
        plan=make_plan(self.entry,"1.10.2","5")
        self.open(plan)
        with self.assertRaisesRegex(Stop,"CProjectName"):
            self.case.tool.reason(plan)
        self.assertEqual(self.case.count(),0)

    def test_bad_fields(self):
        for i,name in enumerate(["CProjectName","CClientType","CVersion","CMinVersion","CReceiveVersion","CAssetBundleUrl","Config"]):
            with self.subTest(column=name):
                self.open(self.plan)
                self.p.evaluate("i=>comparison.rows[i].cells[2].textContent=i==6?'{}':'wrong'",i)
                with self.assertRaisesRegex(Stop,name):
                    self.case.tool.reason(self.plan)
                self.assertEqual(self.case.count(),0)

    def test_ambiguous(self):
        self.open(self.plan)
        self.p.evaluate("comparison.appendChild(comparison.rows[0].cloneNode(true))")
        with self.assertRaisesRegex(Stop,"CProjectName"):
            self.case.tool.reason(self.plan)
        self.assertEqual(self.case.count(),0)

    def test_extra_requires_original(self):
        plan=make_plan(self.entry,"1.10.2","5")
        self.p.evaluate("""a=>{data=[a[0]];show();edit(0);working=a[1];reason();
               let row=comparison.insertRow();row.insertCell().textContent="CIdx";row.insertCell().textContent="5"}""",
               [sample(CLIENTS[0]),sample(CLIENTS[0],patch="5")])
        with self.assertRaisesRegex(Stop,"CIdx"):
            self.case.tool.reason(plan)
        self.assertEqual(self.case.count(),0)

    def test_late_change(self):
        self.open(self.plan)
        self.p.evaluate("why.onchange=()=>comparison.rows[1].cells[2].textContent='devaos'")
        with self.assertRaisesRegex(Stop,"CClientType"):
            self.case.tool.reason(self.plan)
        self.assertEqual(self.case.count(),0)


if __name__=="__main__":
    unittest.main(verbosity=2)
