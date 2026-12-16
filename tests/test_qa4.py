"""Offline only. Every browser request is intercepted. No real login or QA4 data."""
import os
import sys
import json
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from qa4 import CLIENTS, URL, change, inputs, Tool, Stop
from playwright.sync_api import sync_playwright

HTML = Path(__file__).with_name("mock.html").read_text(encoding="utf8")


def sample(client, version="1.10.2", patch="4"):
    return ["sample_app", client, version, version, version, f"https://example.invalid/{client}/keep-me",
            json.dumps({"key": client, "patchVersion": patch, "other": [True, {"nested": 4}]})]


class Logic(unittest.TestCase):
    def test_inputs(self):
        for value in ("x","1.10.2","1.10.2_-1","1.10.2_3_4"):
            with self.assertRaises(Stop):
                inputs(value,"")
        self.assertEqual(inputs("1.10.2_5", ""), ("1.10.2","5",""))

    def test_precision(self):
        raw = '{"patchVersion":"4", "other": 0.000000000000000000012340}'
        self.assertEqual(change(raw,"5")[1],raw.replace('"4"','"5"'))
        self.assertEqual(change('{"patchVersion":4}',"5")[1],'{"patchVersion":5}')

    def test_fail_closed(self):
        for raw in ['{}','{"patchVersion":true}','{"patchVersion":1,"patchVersion":2}',
                    '{"patchVersion":"4","x":{"patchVersion":5}}','{"patchVersion":4.2}', 'null']:
            with self.assertRaises(Stop):
                change(raw,"5")


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=os.getenv("QA_TEST_BROWSER"),
                                            channel=None if os.getenv("QA_TEST_BROWSER") else "chrome",
                                            args=["--disable-gpu"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.p = self.browser.new_page(service_workers="block")
        self.p.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8",body=HTML)
                     if route.request.url==URL else route.abort())
        self.p.goto(URL)
        self.rows = [sample(c) for c in CLIENTS]+[sample(CLIENTS[0],"2.1.1","9")]
        self.put()
        self.tool = Tool(self.p, lambda _:None)

    def tearDown(self):
        bad = self.p.evaluate("localStorage.bad")
        self.p.close()
        self.assertIsNone(bad)

    def put(self):
        self.p.evaluate("r=>localStorage.rows=JSON.stringify(r)",self.rows)

    def count(self):
        return int(self.p.evaluate("localStorage.count||0"))

    def test_update_and_skip(self):
        self.rows[0][3:5]=["1.10.0","1.11.0"]
        self.rows[1]=sample(CLIENTS[1],patch="5")
        self.put()
        plans = self.tool.preview(inputs("1.10.2_5",""))
        self.assertEqual(self.count(),0)
        self.tool.run(plans)
        self.assertEqual(self.count(),2)
        rows=self.p.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(rows[0][3:5],["1.10.0","1.11.0"])
        self.assertEqual(rows[3],self.rows[3])
        self.assertEqual([json.loads(r[6])["patchVersion"] for r in rows[:3]],["5"]*3)

    def test_create(self):
        plans = self.tool.preview(inputs("1.10.3_1","1.10.2"))
        self.assertEqual(self.count(),0)
        self.tool.run(plans)
        self.assertEqual(self.count(),3)
        rows=self.p.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(rows[3:],self.rows)
        for row in rows[:3]:
            self.assertEqual(row,sample(row[1],"1.10.3","1"))

    def test_mixed(self):
        self.rows += [sample(CLIENTS[1],"1.10.3","2"),sample(CLIENTS[2],"1.10.3","3")]
        self.put()
        plans=self.tool.preview(inputs("1.10.3_3","1.10.2"))
        self.assertEqual([p.action for p in plans],["신규","수정","동일"])
        self.tool.run(plans)
        self.assertEqual(self.count(),2)
        rows=self.p.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(len([r for r in rows if r[2]=="1.10.3"]),3)

    def test_no_other_environment(self):
        class Other:
            url = "https://example.invalid/Version"
        self.tool.page = Other()
        with self.assertRaisesRegex(Stop, "QA4"):
            self.tool.check()

    def test_missing(self):
        with self.assertRaises(Stop):
            self.tool.preview(inputs("1.10.3_2",""))
        self.assertEqual(self.count(),0)

    def test_duplicate(self):
        self.rows.append(self.rows[0])
        self.put()
        with self.assertRaises(Stop):
            self.tool.preview(inputs("1.10.2_1",""))
        self.assertEqual(self.count(),0)

    def test_stale(self):
        plans = self.tool.preview(inputs("1.10.2_5",""))
        self.rows[0] = sample(CLIENTS[0],patch="7")
        self.put()
        with self.assertRaisesRegex(Stop,"원본"):
            self.tool.run(plans)
        self.assertEqual(self.count(),0)

    def test_wrong_client(self):
        self.p.evaluate("localStorage.mode='wrong'")
        with self.assertRaisesRegex(Stop,"CClientType"):
            self.tool.run(self.tool.preview(inputs("1.10.2_5","")))
        self.assertEqual(self.count(),0)

    def test_invalid(self):
        self.p.evaluate("localStorage.mode='invalid'")
        with self.assertRaisesRegex(Stop,"유효성"):
            self.tool.run(self.tool.preview(inputs("1.10.2_5","")))
        self.assertEqual(self.count(),0)

    def test_lost(self):
        self.p.evaluate("localStorage.mode='lost'")
        with self.assertRaisesRegex(Stop,"저장 결과"):
            self.tool.run(self.tool.preview(inputs("1.10.2_5","")))
        self.assertEqual(self.count(),1)
        self.assertTrue(self.tool.pending)


if __name__ == "__main__":
    unittest.main(verbosity=2)
