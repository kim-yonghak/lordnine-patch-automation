from test_qa4 import HTML, sample, os, json, unittest, sync_playwright, CLIENTS, URL, Stop
from threading import Event
from types import SimpleNamespace as Obj
from unittest.mock import patch
import portal

class Diagnosis(unittest.TestCase):
    def test_read_only(self):
        with self.assertRaisesRegex(Stop,"목록 확인 전용"):
            portal.process("1.10.2_5","apply",print,Event(),visible=True)

    def test_omit_sensitive_values(self):
        lines=[]
        info=portal.ConnectionInfo(lines.append)
        info.failure(Obj(url=URL+"?id=hidden",failure="net::ERR_NAME_NOT_RESOLVED secret",resource_type="document"))
        info.report(Obj(url=URL+"?id=hidden"))
        out=" ".join(lines)
        self.assertIn("ERR_NAME_NOT_RESOLVED",out)
        self.assertNotIn("secret",out)
        self.assertNotIn("hidden",out)

    def test_root_fallback_and_form(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("QA_TEST_BROWSER"),
                channel=None if os.getenv("QA_TEST_BROWSER") else "chrome",args=["--disable-gpu"])
            try:
                lines=[]
                info=portal.ConnectionInfo(lines.append)
                ctx=browser.new_context(service_workers="block")
                portal.protect(ctx,info)
                page=ctx.new_page()
                info.bind(page)
                seen=[]
                def mock(route):
                    url=route.request.url
                    seen.append(url)
                    if url==URL and len(seen)==1:
                        return route.fulfill(status=403,content_type="text/html",body="No connection")
                    if url==portal.ORIGIN+"/":
                        return route.fulfill(content_type="text/html",body='<a href="/Login">Login</a>')
                    if url==portal.ORIGIN+"/Login":
                        return route.fulfill(content_type="text/html",body="""<form>
                            <input type="text" id="usr"><input type="password" id="pw">
                            <button type="button" onclick="if(usr.value==='account1' && pw.value==='examplePW'){location.href='/Version'}">Login</button>
                            </form>""")
                    if url==URL:
                        data=[sample(c) for c in CLIENTS]
                        return route.fulfill(content_type="text/html; charset=utf-8",body=HTML.replace("<script>","<script>localStorage.rows="+json.dumps(json.dumps(data))+";"))
                    route.abort()
                page.route('**/*',mock)
                result=portal.execute_page(page,"","check",lines.append,Event(),lambda:("account1","examplePW"),info=info)
                self.assertIn("조회 성공",result)
                self.assertEqual(seen,[URL,portal.ORIGIN+"/",portal.ORIGIN+"/Login",URL])
                out=" ".join(lines)
                self.assertIn("HTTP 403",out)
                self.assertIn("로그인 버튼 클릭",out)
                self.assertNotIn("examplePW",out)
                self.assertNotIn("account1",out)
                self.assertIsNone(page.evaluate("localStorage.count"))
                self.assertIsNone(page.evaluate("localStorage.bad"))
            finally:
                browser.close()

if __name__=="__main__":
    unittest.main(verbosity=2)
