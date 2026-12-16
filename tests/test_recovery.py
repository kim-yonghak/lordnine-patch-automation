"""Reproduce the insert returning a row with no config, without live requests."""
from test_qa4 import sample, CLIENTS, Stop, unittest, json
import test_qa4 as fixture
from qa4 import vacant, make_plan, Entry


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.Fixture.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixture.Fixture.tearDownClass()

    def setUp(self):
        case=self.case=fixture.Fixture("test_create")
        case.setUp()
        self.addCleanup(case.tearDown)
        self.p=case.p
        self.tool=case.tool
        self.tool.blank_wait=0.05
        self.tool.readback_delays=(20,40,50)
        self.logs=[]
        self.tool.log=self.logs.append
        self.p.add_init_script("""window.addEventListener("load",()=>{
            localStorage.radzen=1;
            let add=window.addRow;
            window.addRow=()=>{localStorage.adds=Number(localStorage.adds||0)+1;add()};
            let commit=window.save;
            window.save=()=>{
                let inserting=!data[index][1];
                if(inserting && localStorage.failure==="empty")working[6]="";
                if(localStorage.failure==="missing")localStorage.mode="lost";
                if(localStorage.failure==="still")working[6]="";
                if(localStorage.failure==="late" && inserting)localStorage.once="yes";
                commit();
            };
            let open=window.editor;
            window.editor=()=>{open();if(localStorage.once==='yes'){jsonBox.value='';delete localStorage.once}};
        })""")
        self.base=case.rows[:]
        self.target=[sample(c,"1.10.3","0") for c in CLIENTS]
        case.rows=self.base+self.target[1:]
        case.put()

    def blank(self):
        self.case.rows.append(self.target[0][:-1]+[""])
        self.case.put()

    def plans(self):
        return self.tool.preview(("1.10.3","0",None))

    def check(self,adds,saves):
        self.assertEqual(self.p.evaluate("Number(localStorage.adds||0)"),adds)
        self.assertEqual(self.case.count(),saves)

    def verify(self):
        rows=self.p.evaluate("JSON.parse(localStorage.rows)")
        self.assertCountEqual(rows,self.base+self.target)
        self.assertEqual(self.tool.saved,[CLIENTS[0]])

    def test_resume(self):
        self.blank()
        plans=self.plans()
        self.check(0,0)
        self.assertTrue(plans[0].repair)
        self.tool.run(plans)
        self.check(0,1)
        self.verify()

    def test_new_blank(self):
        self.p.evaluate("localStorage.failure='empty'")
        self.tool.run(self.plans())
        self.check(1,2)
        self.verify()

    def test_late(self):
        self.p.evaluate("localStorage.failure='late'")
        self.tool.run(self.plans())
        self.check(1,1)
        self.verify()

    def test_lost(self):
        self.p.evaluate("localStorage.failure='missing'")
        with self.assertRaisesRegex(Stop,"중복 추가"):
            self.tool.run(self.plans())
        self.check(1,1)
        self.assertTrue(self.tool.pending)

    def test_repair_only_once(self):
        self.p.evaluate("localStorage.failure='still'")
        with self.assertRaisesRegex(Stop,"추가 저장 중단"):
            self.tool.run(self.plans())
        self.check(1,2)
        self.assertEqual(self.tool.saved,[])

    def test_wrong_fields(self):
        self.blank()
        self.case.rows[-1][5]+="/different"
        self.case.put()
        with self.assertRaisesRegex(Stop,"AssetBundle"):
            self.plans()
        self.check(0,0)

    def test_changed(self):
        self.blank()
        plans=self.plans()
        self.case.rows[-1][6]='{"patchVersion":"9"}'
        self.case.put()
        with self.assertRaisesRegex(Stop,"덮어쓰지"):
            self.tool.run(plans)
        self.check(0,0)

    def test_bad_original(self):
        self.blank()
        self.p.add_init_script("""window.addEventListener('load',()=>{
            const f=window.reason;window.reason=()=>{f();
            comparison.rows[6].cells[2].textContent='{"patchVersion":"7"}'}})""")
        with self.assertRaisesRegex(Stop,"원본 Config"):
            self.tool.run(self.plans())
        self.check(0,0)

    def test_empty_definition(self):
        self.assertTrue(vacant(""))
        self.assertTrue(vacant("{ }"))
        for value in ("[]","null",'{"other": 1}','{"patchVersion":"0"}'):
            self.assertFalse(vacant(value))
        with self.assertRaises(Stop):
            vacant("{")

if __name__=="__main__":
    unittest.main(verbosity=2)
