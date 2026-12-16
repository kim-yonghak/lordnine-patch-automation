"""Manual entry tests. Every portal request uses a local mock."""
from test_qa4 import unittest, Stop, sample
import test_asia
import test_sites
from threading import Event
from unittest.mock import patch,Mock
import portal,manual
from sites import ASIA,QA1,QA4


class Values(unittest.TestCase):
    def test_input(self):
        for server,site in (("ASIA QA1",ASIA),("QA1",QA1),("QA4",QA4)):
            for value,result in (("5","5"),("1.10.1_5","5"),("1.10.1","0"),("0","0"),("1.10.1_0","0")):
                self.assertEqual(manual.direct_input(server,"1.10.1",value),(site,"1.10.1_"+result))

    def test_reject(self):
        for args in [("QA1 + QA4","1.10.1","5"),("QA4","1.12","5"),("QA4","1.10.1",""),
                     ("QA4","1.10.1","1.10.2_5"),("ASIA QA1","1.10.1","-1"),("QA2","1.10.1","1")]:
            with self.assertRaises(Stop):
                manual.direct_input(*args)

    def test_server_changed(self):
        snapshot=portal.ManualPreview(QA1,"1.10.1_5",(),"",True)
        with patch("manual.process") as proc:
            for params in [("QA4","1.10.1","5"),("QA1","1.10.1","6")]:
                with self.assertRaises(Stop):
                    manual.run_direct(params,print,Event(),False,snapshot)
            proc.assert_not_called()

    def test_mail_busy_cancel(self):
        cancel=Event()
        with patch.object(portal,"_process") as proc,portal._portal_lock:
            with self.assertRaises(Stop):
                portal.process("1.10.3_0","manual_preview",lambda _:cancel.set(),cancel,site=QA1)
            proc.assert_not_called()


class ManualAsia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_asia.AsiaBrowser.setUpClass()

    @classmethod
    def tearDownClass(cls):
        test_asia.AsiaBrowser.tearDownClass()

    def setUp(self):
        self.case=test_asia.AsiaBrowser("test_hotfix")
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        def fake(version,mode,log,stop,*,site,expected,**kw):
            self.assertIs(site,ASIA)
            return portal.execute_page(self.case.page,version,mode,log,stop,site=site,expected=expected)
        m=patch("manual.process",side_effect=fake)
        m.start()
        self.addCleanup(m.stop)

    def direct(self,version="1.10.1",number="5",preview=None):
        return manual.run_direct(("ASIA QA1",version,number),lambda _:None,Event(),False,preview)

    def test_update(self):
        p=self.direct()
        self.assertTrue(p.enabled)
        self.assertEqual(self.case.read(),self.case.rows)
        result=self.direct(preview=p)
        self.assertIn("재조회 확인",result)
        for i in (0,2):
            self.case.rows[i]=test_asia.example(self.case.rows[i][1],patch="5")
        self.assertEqual(self.case.read(),self.case.rows)
        self.assertFalse(self.direct().enabled)
        self.assertFalse(self.direct(number="3").enabled)

    def test_create(self):
        p=self.direct("1.10.3","0")
        self.assertEqual(p.text.count("신규"),2)
        self.direct("1.10.3","0",p)
        self.assertEqual(self.case.read()[2:],self.case.rows)
        for row in self.case.read()[:2]:
            self.assertEqual(row[2:5],["1.10.3"]*3)
            self.assertEqual(test_asia.json.loads(row[-1]),{"patchVersion":"0","different":row[1]})

    def test_stale(self):
        p=self.direct()
        self.case.page.evaluate("""let rows=JSON.parse(localStorage.rows);rows[0][9]='{"patchVersion":"1"}';localStorage.rows=JSON.stringify(rows)""")
        with self.assertRaisesRegex(Stop,"다시 조회"):
            self.direct(preview=p)
        self.assertIsNone(self.case.page.evaluate("localStorage.count"))


class ManualDomestic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_sites.Browser.setUpClass()

    @classmethod
    def tearDownClass(cls):
        test_sites.Browser.tearDownClass()

    def cycle(self,site,version,patchno):
        case=test_sites.Browser("test_new_qa1")
        case.setUp()
        args=((site.display,version,patchno),lambda _:None,Event(),True)
        with patch("manual.process",side_effect=case.operate):
            p=manual.run_direct(*args)
            self.assertEqual(case.counts,{site:0})
            self.assertTrue(p.enabled)
            result=manual.run_direct(*args,preview=p)
            self.assertIn("재조회 확인",result)
        self.assertEqual(case.counts,{site:3})
        self.assertCountEqual(case.versions[site][:3],[sample(c,version,patchno) for c in site.clients])

    def test_qa1(self):
        self.cycle(QA1,"1.10.2","5")

    def test_qa4(self):
        self.cycle(QA4,"1.10.3","0")

if __name__=="__main__":
    unittest.main(verbosity=2)
