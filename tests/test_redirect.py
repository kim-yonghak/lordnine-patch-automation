"""Login redirect tests, fully intercepted; no real server, data or account."""
from test_qa4 import HTML,sample,os,json,unittest,sync_playwright,CLIENTS,URL,Stop
from threading import Event
from unittest.mock import Mock
import portal

LANDING="/account/overview"


class Redirect(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw=sync_playwright().start()
        cls.b=cls.pw.chromium.launch(executable_path=os.getenv("QA_TEST_BROWSER"),
            channel=None if os.getenv("QA_TEST_BROWSER") else "chrome",args=["--disable-gpu"])

    @classmethod
    def tearDownClass(cls):
        cls.b.close()
        cls.pw.stop()

    def setUp(self):
        self.lines=[]
        self.ctx=self.b.new_context(service_workers="block")
        self.info=portal.ConnectionInfo(self.lines.append,local_ip=True)
        portal.protect(self.ctx,self.info)
        self.p=self.ctx.new_page()
        self.info.bind(self.p)
        self.requests=[]
        self.credential=Mock(return_value=("demo","fixture"))
        self.data=[sample(c) for c in CLIENTS]

    def tearDown(self):
        self.ctx.close()

    def flow(self,destination, *, signed=True, spa=False, post=False, delay=False):
        def mock(route):
            url=route.request.url
            self.requests.append(url)
            if url!=URL:
                # No unmocked connections. Only a blocked request may fall
                # through from the page fake to the production context guard.
                if portal.allowed_document(url):
                    return route.abort()
                return route.fallback()
            if len(self.requests)==1 or not signed:
                dest=json.dumps(destination)
                js="location.href="+dest
                if spa:
                    js="history.pushState({},null,"+dest+")"
                if post:
                    js="document.forms[0].action="+dest+";document.forms[0].submit()"
                if delay:
                    js="setTimeout(()=>{"+js+"},400)"
                return route.fulfill(content_type="text/html; charset=utf-8",body="""<form method=post>
                    <input type=text><input type=password><button type=button onclick='"""+js+"""'>Login</button></form>""")
            return route.fulfill(content_type="text/html; charset=utf-8",body=HTML.replace(
                  "<script>","<script>localStorage.rows="+json.dumps(json.dumps(self.data))+";"))
        self.p.route("**/*",mock)
        return portal.execute_page(self.p,"","check",self.lines.append,Event(),self.credential,self.info)

    def test_default(self):
        result=self.flow(LANDING+"?x=privatevalue")
        self.assertIn("조회 성공",result)
        self.assertEqual(self.requests,[URL,portal.ORIGIN+LANDING+"?x=privatevalue",URL])
        self.assertEqual(self.info.blocked_navigation,"landing")
        self.assertEqual(self.credential.call_count,1)
        self.assertIsNone(self.p.evaluate("localStorage.count"))
        self.assertNotIn("privatevalue",str(self.lines))

    def test_delayed(self):
        self.assertIn("조회 성공",self.flow(LANDING,delay=True))

    def test_spa(self):
        self.assertIn("조회 성공",self.flow(LANDING,spa=True))
        self.assertEqual(self.requests,[URL,URL])

    def test_unknown(self):
        with self.assertRaisesRegex(Stop,"확인되지 않은"):
            self.flow("/account/other")
        self.assertEqual(len(self.requests),2)

    def test_other_origin(self):
        with self.assertRaisesRegex(Stop,"외부"):
            self.flow("https://example.invalid"+LANDING)
        self.assertEqual(len(self.requests),2)

    def test_non_get(self):
        with self.assertRaisesRegex(Stop,"확인되지 않은"):
            self.flow(LANDING,post=True)
        self.assertEqual(len(self.requests),2)

    def test_no_relogin(self):
        with self.assertRaisesRegex(Stop,"로그인 화면으로"):
            self.flow(LANDING,signed=False)
        self.assertEqual(self.credential.call_count,1)
        self.assertEqual(len(self.requests),3)

if __name__=="__main__":
    unittest.main(verbosity=2)
