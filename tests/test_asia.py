"""Two distinct projects, browsers, PDFs and Outlook folders. All requests intercepted."""
from test_qa4 import HTML, os, unittest, json, Stop, sync_playwright
from threading import Event
from unittest.mock import patch,Mock
from types import SimpleNamespace as Obj
from pathlib import Path
import portal,watcher,app
from qa4 import Tool
from sites import ASIA,QA1,QA4,FOLDER,ASIA_FOLDER,routes
from asia_note import dates,versions,NoteError
from slack_messages import payload

SUBJECT="[ASIA_DEMO] 30.03.15 Hotfix DEV 패치내역"
HEADER="Target 2030.03.09\n[Hotfix] ASIA 2030.03.15 Dev 패치내역"


def example(client,v="1.10.1",patch="4"):
    return ["sample_region",client,v,v,v,"","https://example.invalid/asia/"+client,"","",
            json.dumps({"patchVersion":patch,"auth":client,"other":{"sample":True}})]


def asia_html():
    return (HTML.replace("index<7","index<10").replace("index>=8","index>=11").replace("slice(0,6)","slice(0,9)")
        .replace("['sample_app','','1.10.2','','','','{}']","['sample_region','','1.10.2','','','','','','','{}']")
        .replace("j<=5","j<=8").replace("working[6]","working[9]")
        .replace("row.cells[7]","row.cells[10]").replace("row.cells[8]","row.cells[11]")
        .replace("'CAssetBundleUrl','Config'","'CLoginServerUrl','CAssetBundleUrl','CTempValue1','CTempValue2','Config'")
        .replace("box.oninput=()=>working[j]=box.value","box.oninput=()=>[5,7,8].includes(j)?bad():working[j]=box.value")
        .replace("index=n;working","if(!fresh && (!['standard','partner'].includes(data[n][1])||data[n][0]!=='sample_region'))bad();index=n;working")
        .replace("<script>","<script>localStorage.radzen=1;"))


class AsiaBrowser(unittest.TestCase):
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
        self.rows=[example(c,v) for c in ("standard","partner","other_region","qa2","partner_test") for v in ("1.10.1","1.10.2")]
        self.rows[1][-1]=json.dumps({"patchVersion":"8","different":"standard"})
        self.rows[3][-1]=json.dumps({"patchVersion":"6","different":"partner"})
        self.rows.append(["sample_app"]+example("standard")[1:])
        self.ctx=self.browser.new_context(service_workers="block")
        portal.protect(self.ctx,site=ASIA)
        self.page=self.ctx.new_page()
        self.urls=[]
        def serve(route):
            self.urls.append(route.request.url)
            if route.request.url!=ASIA.url:
                return route.abort()
            init="<script>if(!localStorage.rows)localStorage.rows="+json.dumps(json.dumps(self.rows))+";"
            return route.fulfill(status=200,content_type="text/html; charset=utf-8",body=asia_html().replace("<script>",init))
        self.page.route("**/*",serve)
        self.logs=[]

    def tearDown(self):
        try:
            self.assertEqual(set(self.urls),{ASIA.url})
            self.assertIsNone(self.page.evaluate("localStorage.bad"))
        finally:
            self.ctx.close()

    def operate(self,version,mode,log,stop,**kw):
        return portal.execute_page(self.page,version,mode,log,stop,site=ASIA)

    def read(self):
        return self.page.evaluate("JSON.parse(localStorage.rows)")

    def test_hotfix(self):
        self.assertIn("partner",self.operate("","check",print,Event()))
        self.operate("1.10.1_5","preview",print,Event())
        self.assertEqual(self.read(),self.rows)
        r=self.operate("1.10.1_5","apply",self.logs.append,Event())
        self.assertIn("[ASIA QA1]",r)
        for i in (0,2):
            self.rows[i]=example(self.rows[i][1],patch="5")
        self.assertEqual(self.read(),self.rows)
        self.assertIn("변경사항 없음",self.operate("1.10.1_5","apply",print,Event()))
        self.assertIn("보류",self.operate("1.10.1_3","apply",print,Event()))
        self.assertEqual(self.page.evaluate("localStorage.count"),"2")
        table=payload("운영툴 설정",["운영툴 설정\n"+r])["blocks"][-1]["text"]
        self.assertEqual(table["type"],"mrkdwn")
        self.assertEqual(table["text"].count("수정"),2)

    def test_create(self):
        self.operate("1.10.3_0","apply",self.logs.append,Event())
        rows=self.read()
        self.assertEqual(rows[2:],self.rows)
        for i in (1,3):
            client=self.rows[i][1]
            e=example(client,"1.10.3","0")
            e[-1]=json.dumps({"patchVersion":"0","different":client})
            self.assertIn(e,rows[:2])
        self.assertEqual(self.page.evaluate("localStorage.count"),"2")

    def test_empty(self):
        self.rows[0][-1]=""
        self.rows.append(example("standard","1.9.2","7"))
        with patch.object(Tool,"blank_wait",0.1):
            self.operate("1.10.1_5","apply",self.logs.append,Event())
        self.rows[0]=example("standard",patch="5")
        self.rows[2]=example("partner",patch="5")
        self.assertEqual(self.read(),self.rows)

    def test_no_partner(self):
        self.rows[:]=[row for row in self.rows if row[1]!="partner"]
        with self.assertRaisesRegex(Stop,"클라이언트"):
            self.operate("1.10.1_5","apply",print,Event())
        self.assertEqual(self.read(),self.rows)

    def test_duplicate(self):
        self.rows.append(self.rows[2])
        with self.assertRaisesRegex(Stop,"중복"):
            self.operate("1.10.1_5","apply",print,Event())
        self.assertIsNone(self.page.evaluate("localStorage.count"))


class Routing(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(routes((QA1,QA4,ASIA)),{FOLDER:(QA1,QA4),ASIA_FOLDER:(ASIA,)})
        self.assertFalse(portal.allowed_document(QA1.url,ASIA))
        self.assertFalse(portal.allowed_document(ASIA.url,QA4))
        self.assertFalse(portal.allowed_document(ASIA.origin+"/account/overview",ASIA))
        with self.assertRaises(Stop):
            portal.process_selected("1.10.1_5","apply",print,Event(),sites=(QA1,ASIA))
        self.assertNotEqual(ASIA.target,QA1.target)

    def test_dates(self):
        t,d,_=dates(HEADER,SUBJECT)
        self.assertEqual((t.day,d),(9,"2030.03.15"))
        with self.assertRaises(NoteError):
            dates(HEADER,SUBJECT.replace(".15",".14"))

    def test_values(self):
        for value in ("1.10.1_5","1.10.1","1.10.1_0"):
            for cells in [[["Client Version\nPatch Version","1.10.1\n"+value]],
                          [["Client Version\nPatch Version","1.10.1"],["",value]],
                          [["Client Version1.10.1\nPatch Version"+value]]]:
                self.assertEqual(versions(cells),("1.10.1",value))
        self.assertEqual(versions([["Client Version\nPatch Version","1.10.1"]])[1],"")
        for bad in ("1.10.2_1","1.10.1_","1.10.1_4,1.10.1_5"):
            with self.assertRaises(NoteError):
                versions([["Client Version\nPatch Version","1.10.1\n"+bad]])

    def test_preview_single_route(self):
        path=Mock(stem="sheet",read_bytes=Mock(return_value=b"test"))
        path.name="sheet.pdf"
        with patch("app.is_asia",return_value=True),patch("app.handle",return_value="finished") as handler,patch("app.process_selected") as op:
            self.assertEqual(app.compare_pdf(path,print,Event(),True,(QA4,)),"wrong_product")
            handler.assert_not_called()
            app.compare_pdf(path,print,Event(),True,(QA1,QA4,ASIA))
            self.assertEqual(handler.call_args.args[-1],"ASIA QA1")
            handler.call_args.args[-2]("1.10.1_5","preview",print,Event())
            self.assertEqual(op.call_args.kwargs["sites"],(ASIA,))

    def test_credentials(self):
        self.addCleanup(portal.clear_session)
        portal.store_login("asia","dummy",persist=False,site=ASIA)
        portal.store_login("domestic","fixture",persist=False,site=QA1)
        self.assertEqual(portal.login_data(ASIA),("asia","dummy"))
        self.assertEqual(portal.login_data(QA1),("domestic","fixture"))

    def test_regular_note_cannot_trigger_asia(self):
        report=Mock()
        op=Mock()
        data=Path(__file__).with_name("fixture.pdf").read_bytes()
        self.assertEqual(watcher.handle(SUBJECT,[("x.pdf",data)],"apply",report,print,Event(),op,ASIA.display),"parse_error")
        op.assert_not_called()

    def test_empty_patch_skips(self):
        op=Mock()
        with patch("watcher.parse_asia",return_value={"cdn":""}),patch("watcher.summary",return_value="없음"):
            self.assertEqual(watcher.handle(SUBJECT,[("x.pdf",b"x")],"apply",Mock(),print,Event(),op,ASIA.display),"empty")
        op.assert_not_called()

    def test_wrong_folder(self):
        with self.assertRaises(Stop):
            watcher.batch(None,Obj(Name=ASIA_FOLDER),None,0,"apply",print,print,Event())
        with self.assertRaises(Stop):
            watcher.batch(None,Obj(Name=FOLDER),None,0,"apply",print,print,Event(),scope=ASIA.display)

if __name__=="__main__":
    unittest.main(verbosity=2)
