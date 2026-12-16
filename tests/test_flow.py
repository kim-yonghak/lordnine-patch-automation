"""Local fixtures only. No live credentials, mail, webhooks or operations server."""
from test_qa4 import HTML, sample, Path, os, json, unittest, sync_playwright, CLIENTS, URL, Stop
import portal
from portal import allowed_document, allowed_socket, protect, execute_page
from watcher import batch, handle, FOLDER
import sqlite3
from types import SimpleNamespace as Obj
from datetime import datetime
from threading import Event
from unittest.mock import patch
from qa4 import Tool
PDF=Path(__file__).with_name("fixture.pdf").read_bytes()
LOGIN="""<div><button onclick="localStorage.bad='top'">Login</button><section>
<label>Username</label><input id="usr" type="text">
<label>Password</label><input id="pw" type="password">
<button onclick="if(usr.value==='dummy' && pw.value==='fixture'){localStorage.ok='1';location.reload()}">Login</button>
</section></div>"""
stop=Event()

class Items:
    def __init__(self,mid):
        self.msg=Obj(ReceivedTime=datetime.now(),Class=43,DownloadState=1,EntryID=mid,Subject="test",
                     Attachments=Obj(Count=1,Item=lambda _:Obj(FileName="note.pdf")))
    def Sort(self,*_): pass
    def GetFirst(self):return self.msg
    def GetNext(self):return None


class Rules(unittest.TestCase):
    def test_domain(self):
        for url in (URL+".evil",URL+"/add",URL.replace("lab.",""),URL.replace("https","http"),
                    URL.replace("Version","User"),URL.replace(".invalid/",".invalid.evil/")):
            self.assertFalse(allowed_document(url))
        self.assertTrue(allowed_document(URL))
        self.assertFalse(allowed_socket("wss://example.invalid/_blazor"))
        self.assertFalse(allowed_socket("wss://"+portal.HOST+"/other"))

    def test_parser_failure(self):
        reports=[]
        proto=lambda *x: self.fail("write attempted")
        self.assertEqual(handle("x",[("b.pdf",b"bad")],"apply",reports.append,print,stop,proto),"parse_error")
        self.assertIn("분석 실패",reports[0])

    def test_previous(self):
        data=[dict(fields=sample("labaos",v)) for v in ("1.9.1","1.10.2","2.1.1")]
        self.assertEqual(Tool.previous(data,"labaos","1.13.0"),"1.10.2")
        with self.assertRaises(Stop):
            Tool.previous(data,"labios","2.1.2")

    def test_disabled(self):
        self.assertEqual(handle("x",[("a.pdf",PDF)],"off",print,print,stop,lambda *a:self.fail()),"off")

    def test_conflicts(self):
        with patch("watcher.summary",return_value="test"),patch("watcher.parse_pdf",side_effect=[
             {"cdn":""},{"cdn":"1.10.2_5"},{"cdn":"1.10.2_6"}]):
            def test(n):
                return handle("x",[("a.pdf",PDF)]*n,"apply",print,print,stop,lambda *a:self.fail())
            self.assertEqual(test(1),"empty")
            self.assertEqual(test(2),"conflict")

    def test_login_retry(self):
        with patch("portal.enter",side_effect=portal.LoginFailed("x")) as call:
            with self.assertRaises(Stop):
                portal.login(None,None,print,Obj(is_set=lambda:False, wait=lambda x:None))
            self.assertEqual(call.call_count,2)


class Browser(unittest.TestCase):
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
        self.ctx=self.b.new_context(service_workers="block")
        protect(self.ctx)
        self.page=self.ctx.new_page()
        self.calls=[]
        def mock(route):
            self.calls.append(route.request.url)
            if route.request.url!=URL:
                route.abort()
                return
            route.fulfill(status=200,content_type="text/html; charset=utf-8",body=HTML.replace("show()\n</script>",
                """if (!localStorage.ok){document.body.innerHTML="""+json.dumps(LOGIN)+"""} else {show()}
                </script>"""))
        self.page.route("**/*",mock)
        self.page.goto(URL)
        self.rows=[sample(c) for c in CLIENTS]+[sample(CLIENTS[0],"2.1.1","9"),sample("devios")]
        self.page.evaluate("r=>localStorage.rows=JSON.stringify(r)",self.rows)
        portal.store_login("dummy","fixture",persist=False)
        self.operate=lambda *args:execute_page(self.page,*args)

    def tearDown(self):
        self.assertEqual(set(self.calls),{URL})
        self.assertIsNone(self.page.evaluate("localStorage.bad"))
        self.ctx.close()
        portal.clear_session()

    def test_mail_to_version(self):
        posts=[]
        folder=Obj(Name=FOLDER,Items=Items("m1"))
        db=sqlite3.connect(":memory:")
        db.execute("create table seen(id text primary key,state text, stamp real)")
        def run(cutoff=0):
            batch(db,folder,Obj(pdf=lambda *_:PDF),cutoff,"apply",posts.append,print,stop,self.operate)
        run(9999999999)
        self.assertEqual(len(posts),0)
        run()
        self.assertIn("재조회 확인",posts[-1])
        self.assertEqual(self.page.evaluate("localStorage.count"),"3")
        rows=self.page.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(rows[3:],self.rows[3:])
        self.assertEqual([json.loads(r[6])["patchVersion"] for r in rows[:3]],["5"]*3)
        run()
        self.assertEqual(len(posts),2)
        folder.Items=Items("m2")
        run()
        self.assertIn("변경사항 없음",posts[-1])
        self.assertEqual(self.page.evaluate("localStorage.count"),"3")
        db.close()

    def test_auto_create(self):
        res=self.operate("1.10.3_1","apply",print,stop)
        self.assertIn("재조회 확인",res)
        rows=self.page.evaluate("JSON.parse(localStorage.rows)")
        self.assertEqual(rows[3:],self.rows)
        for row in rows[:3]:
            self.assertEqual(row,sample(row[1],"1.10.3","1"))

    def test_lower_preview_check(self):
        self.assertIn("로그인",self.operate("","check",print,stop))
        self.assertIn("조회 전용",self.operate("1.10.2_6","preview",print,stop))
        self.assertIn("변경 보류",self.operate("1.10.2_3","apply",print,stop))
        self.assertIsNone(self.page.evaluate("localStorage.count"))

    def test_extra_field(self):
        self.page.add_init_script("""window.addEventListener('load',()=>{
         const orig=window.reason;window.reason=()=>{orig();let row=comparison.insertRow();
         row.insertCell().textContent="Unexpected"; row.insertCell().textContent="A";row.insertCell().textContent="B";}})""")
        with self.assertRaisesRegex(Stop,"이외의 열"):
            self.operate("1.10.2_5","apply",print,stop)
        self.assertIsNone(self.page.evaluate("localStorage.count"))


if __name__=="__main__":
    unittest.main(verbosity=2)
