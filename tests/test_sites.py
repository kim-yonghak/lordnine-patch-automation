"""All browser traffic is fulfilled locally. No real server, mail or Slack connection."""
import json
from threading import Event
from unittest.mock import Mock
from test_qa4 import HTML, sample, os, unittest, sync_playwright, Stop
from sites import QA1, QA4, scope_of
import portal


class Sites(unittest.TestCase):
    def test_targets(self):
        for s,other in ((QA1,QA4),(QA4,QA1)):
            self.assertTrue(portal.allowed_document(s.url,s))
            self.assertFalse(portal.allowed_document(other.url,s))
            self.assertFalse(portal.allowed_socket("wss://"+other.host+"/_blazor",s))
            self.assertFalse(portal.allowed_document(s.origin+portal.LANDING_PATH,s))
            self.assertTrue(portal.is_login_landing(s.origin+portal.LANDING_PATH,s))
            self.assertFalse(portal.allowed_document(s.origin+"/Version/Delete",s))
        for option in ((),("QA1",),(QA4,QA4),("QA3",)):
            with self.assertRaises(ValueError):
                scope_of(option)

    def test_account_separation(self):
        self.addCleanup(portal.clear_session)
        self.assertNotEqual(QA4.target,QA1.target)
        portal.store_login("first","a",persist=False,site=QA1)
        portal.store_login("other","b",persist=False)
        self.assertEqual(portal.login_data(QA1),("first","a"))
        self.assertEqual(portal.login_data(),("other","b"))
        portal.clear_session(QA1)
        with self.assertRaises(Stop):
            portal.login_data(QA1)
        self.assertEqual(portal.login_data(),("other","b"))

    def test_partial(self):
        fake=Mock(side_effect=[Stop("로그인 실패"),"[QA4] 조회 성공"])
        with self.assertRaises(portal.SelectedFailure) as exc:
            portal.process_selected("1.10.2_4","preview",print,Event(),sites=(QA1,QA4),operation=fake)
        self.assertIn("[QA1] 처리 중단",str(exc.exception))
        self.assertIn("[QA4] 조회 성공",str(exc.exception))
        self.assertEqual([x.kwargs["site"] for x in fake.call_args_list],[QA1,QA4])


class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw=sync_playwright().start()
        cls.browser=cls.pw.chromium.launch(executable_path=os.getenv("QA_TEST_BROWSER"),
              channel=None if os.getenv("QA_TEST_BROWSER") else "chrome",args=["--disable-gpu"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.versions={}
        self.logins=[]
        self.counts={}

    def operate(self,version,mode,log,stop,*,site,**kwargs):
        info=portal.ConnectionInfo(log,site=site)
        ctx=self.browser.new_context(service_workers="block")
        portal.protect(ctx,info,site)
        page=ctx.new_page()
        other=QA4 if site is QA1 else QA1
        rows=self.versions.setdefault(site,[sample(c,patch="3") for c in site.clients+other.clients])
        urls=[]
        def mock(route):
            url=route.request.url
            urls.append(url)
            if url!=site.url:
                return route.abort()
            if len(urls)==1:
                self.logins.append(site)
                return route.fulfill(status=200,content_type="text/html",body="""<form>
                   <input type="text"><input type="password">
                   <button type="button" onclick="history.pushState({},'', '/account/overview')">Login</button></form>""")
            init="<script>localStorage.radzen=1;if(!localStorage.rows)localStorage.rows="+json.dumps(json.dumps(rows))+";"
            return route.fulfill(status=200,content_type="text/html; charset=utf-8",body=HTML.replace("<script>",init))
        page.route("**/*",mock)
        try:
            result=portal.execute_page(page,version,mode,log,stop,lambda:("dummy","fixture"),info,site=site,expected=kwargs.get("expected"))
            self.counts[site]=int(page.evaluate("localStorage.count||0"))
            self.versions[site]=page.evaluate("JSON.parse(localStorage.rows)")
            self.assertEqual(set(urls),{site.url})
            self.assertIsNone(page.evaluate("localStorage.bad"))
            self.assertEqual(self.versions[site][-3:],[sample(c,patch="3") for c in other.clients])
            return result
        finally:
            ctx.close()

    def test_both_then_qa1_new_browser(self):
        result=portal.process_selected("1.10.2_4","apply",print,Event(),sites=(QA1,QA4),operation=self.operate)
        self.assertEqual(result.count("재조회 확인"),2)
        self.assertEqual(self.counts,{QA1:3,QA4:3})
        for site in (QA1,QA4):
            self.assertEqual(self.versions[site][:3],[sample(c,patch="4") for c in site.clients])
        result=portal.process_selected("1.10.2_4","apply",print,Event(),sites=(QA1,),operation=self.operate)
        self.assertIn("[QA1] 변경사항 없음",result)
        self.assertEqual(self.logins,[QA1,QA4,QA1])
        self.assertEqual(self.counts[QA1],0)

    def test_new_qa1(self):
        result=portal.process_selected("1.10.3_1","apply",print,Event(),sites=(QA1,),operation=self.operate)
        self.assertIn("[QA1] 버전 설정 완료",result)
        self.assertEqual(self.counts,{QA1:3})
        self.assertCountEqual(self.versions[QA1][:3],[sample(c,"1.10.3","1") for c in QA1.clients])
        self.assertEqual(self.versions[QA1][3:],[sample(c,patch="3") for c in QA1.clients+QA4.clients])


if __name__=="__main__":
    unittest.main(verbosity=2)
