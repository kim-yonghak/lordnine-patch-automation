"""Test UI defaults, credentials and start/stop decisions using doubles. No Windows access."""
import unittest
from unittest.mock import Mock,patch
import sys,os
from pathlib import Path
import tempfile
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import portal

class Variable:
    def __init__(self,value=""):
        self.value=value
        self.callback=None
    def set(self,value):
        self.value=value
        if self.callback:self.callback()
    def get(self):
        return self.value
    def trace_add(self,mode,callback):
        self.callback=callback


class Desktop(unittest.TestCase):
    def test_storage(self):
        mem={}
        fake=SimpleNamespace(CRED_TYPE_GENERIC=1,CRED_PERSIST_LOCAL_MACHINE=2,
            CredWrite=lambda rec,_:mem.update(rec),CredRead=lambda *_:mem)
        with patch.dict(sys.modules,{"win32cred":fake}):
            portal.store_login("tester","가상의 비밀번호1!")
            self.assertEqual(portal.login_data(),("tester","가상의 비밀번호1!"))
            self.assertIn(portal.HOST,mem["TargetName"])
            self.assertEqual(mem["Persist"],2)

    def test_default_and_gate(self):
        with tempfile.TemporaryDirectory() as temp,patch.dict(os.environ,{"LOCALAPPDATA":temp}):
            import app
            buttons={}
            combo=[]
            def button(*args,**kw):
                result=Mock()
                result.command=kw.get("command")
                buttons[kw["text"]]=result
                return result
            def combo_factory(*args,**kw):
                combo.append(kw)
                return Mock()
            tk=SimpleNamespace(Tk=Mock(),Text=Mock(),StringVar=Variable,BooleanVar=Variable,Toplevel=Mock())
            tk.Text.return_value.index.return_value="1.0"
            ttk=SimpleNamespace(Scrollbar=Mock(),Frame=Mock(),Label=Mock(),Button=button,Combobox=combo_factory,Entry=Mock(),Checkbutton=Mock())
            com=SimpleNamespace(CoInitialize=Mock(),CoUninitialize=Mock())
            with patch.object(app.ui,"install_theme"),patch.object(app.ui,"size_main"),\
                 patch.object(app,"tk",tk),patch.object(app,"ttk",ttk),patch.dict(sys.modules,{"pythoncom":com}),\
                 patch.object(app,"run") as run, patch.object(app.messagebox,"askyesno",return_value=False) as ask,\
                 patch.object(app.threading,"Thread",side_effect=lambda target,daemon:SimpleNamespace(start=target)):
                app.main()
                buttons["QA4 계정 등록"].configure.call_args.kwargs["command"]()
                ttk.Entry.return_value.get.return_value="fixture"
                with patch.dict(sys.modules,{"win32cred":None}):
                    buttons["이번 실행에서만 사용"].command()
                    self.assertEqual(portal.login_data(),("fixture","fixture"))
                portal.clear_session()
                checks={c.kwargs["text"]:c.kwargs["variable"] for c in ttk.Checkbutton.call_args_list}
                rtc=checks["운영툴 전용 Chrome에서 WebRTC 로컬 IP 표시"]
                self.assertFalse(rtc.get())
                self.assertEqual(len(combo),2)
                flags={k:v for k,v in checks.items() if k in ("QA1","QA4","ASIA QA1")}
                self.assertEqual(list(flags),["QA1","QA4","ASIA QA1"])
                self.assertEqual([v.get() for v in flags.values()],[False,True,False])
                poll=tk.Tk.return_value.after.call_args.args[1]
                with patch.object(app,"process_selected",return_value="ok") as op, \
                     patch.object(app.messagebox,"showwarning") as warning:
                    flags["QA4"].set(False)
                    buttons["Outlook 감시 시작"].command()
                    warning.assert_called_once()
                    run.assert_not_called()
                    ask.assert_not_called()
                    rtc.set(False)
                    buttons["로그인 및 목록 확인"].configure.call_args.kwargs["command"]()
                    op.assert_not_called()
                    check=buttons["로그인 및 목록 확인"].configure.call_args.kwargs["command"]
                    expected=(app.QA1,app.QA4,app.ASIA)
                    for mask in range(1,8):
                        sites=tuple(site for j,site in enumerate(expected) if mask & (1<<j))
                        for site in expected:
                            flags[site.display].set(site in sites)
                        check()
                        self.assertEqual(op.call_args.kwargs["sites"],sites)
                        self.assertFalse(op.call_args.kwargs["local_ip"])
                        self.assertEqual(op.call_count,mask)
                        poll()
                        ask.return_value=True
                        buttons["Outlook 감시 시작"].command()
                        self.assertEqual(run.call_args.kwargs["sites"],sites)
                        self.assertFalse(run.call_args.kwargs["local_ip"])
                        self.assertEqual(run.call_count,mask)
                        for folder,targets in app.routes(sites).items():
                            self.assertIn(folder+"  →  "+app.scope_of(targets),ask.call_args.args[1])
                        poll()
                run.reset_mock()
                ask.return_value=False
                rtc.set(True)
                flags["ASIA QA1"].set(False)
                qa=combo[0]
                self.assertIn("조회 전용",qa["textvariable"].get())
                qa["textvariable"].set(qa["values"][-1])
                buttons["Outlook 감시 시작"].command()
                self.assertFalse(run.called)
                ask.return_value=True
                buttons["Outlook 감시 시작"].command()
                self.assertEqual(run.call_args.args[-1],"apply")
                self.assertEqual(run.call_args.kwargs["sites"],(app.QA1,app.QA4))
                self.assertIn(app.QA1.url,ask.call_args.args[1])
                self.assertIn(app.QA4.url,ask.call_args.args[1])
                self.assertTrue(run.call_args.kwargs["local_ip"])
                self.assertEqual(run.call_args.args[2],"PatchInbox")
                self.assertEqual(run.call_args.args[1].mode,"local")

if __name__=="__main__":
    unittest.main(verbosity=2)
