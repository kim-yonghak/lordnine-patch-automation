"""Exercise the desktop webhook flow with an offline Slack transport and fake Outlook."""
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from test_desktop import Variable
import app
import watcher

HOOK="https://hooks.slack.com/services/T_FAKE/B_FAKE/dummy"
HOOK_MODE="Webhook · DM / 단체 채널"
THREAD="스레드 · Slack 봇 + 채널 ID"


class DMDelivery(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(app,"HOME",home))
        self.buttons={}
        self.entries=[]
        combos=[]
        def button(*args,**kw):
            self.buttons[kw['text']]=kw.get('command')
            return Mock()
        def combo(*args,**kw):
            combos.append(kw)
            return Mock()
        def entry(*args,**kw):
            self.entries.append(kw['textvariable'])
            return Mock()
        self.root=Mock()
        self.text=Mock()
        self.text.index.return_value="1.0"
        tk=NS(Tk=Mock(return_value=self.root),Text=Mock(return_value=self.text),StringVar=Variable,BooleanVar=Variable)
        ttk=NS(Scrollbar=Mock(),Button=button,Frame=Mock(),Label=Mock(),Entry=entry,Checkbutton=Mock(),Combobox=combo)
        stack.enter_context(patch.object(app,"tk",tk))
        stack.enter_context(patch.object(app,"ttk",ttk))
        stack.enter_context(patch.object(app.ui,"install_theme"))
        stack.enter_context(patch.object(app.ui,"size_main"))
        self.com=Mock()
        stack.enter_context(patch.dict(sys.modules,{"pythoncom":self.com}))
        self.run=stack.enter_context(patch.object(app,"run"))
        self.op=stack.enter_context(patch.object(app,"process_selected"))
        self.single=stack.enter_context(patch.object(app,"process"))
        self.ask=stack.enter_context(patch.object(app.messagebox,"askyesno",return_value=True))
        self.error=stack.enter_context(patch.object(app.messagebox,"showerror"))
        self.request=stack.enter_context(patch.object(watcher,"request",return_value=b"ok"))
        stack.enter_context(patch.object(app.threading,"Thread",side_effect=lambda target,daemon:NS(start=target)))
        app.main()
        self.mode=combos[1]["textvariable"]
        self.assertEqual(combos[1]["values"],["Slack 끔 · 결과는 로컬 기록",HOOK_MODE,THREAD])
        self.flags={c.kwargs["text"]:c.kwargs["variable"] for c in ttk.Checkbutton.call_args_list
                    if c.kwargs["text"] in app.ALL_SECTIONS}
        self.assertEqual(tuple(self.flags),app.ALL_SECTIONS)
        self.assertTrue(all(flag.get() for flag in self.flags.values()))
        self.mode.set(HOOK_MODE)
        self.assertEqual(len(self.entries),2)
        self.url=self.entries[0]
        self.url.set(HOOK)

    def poll(self):
        self.root.after.call_args.args[1]()
        self.assertNotIn(HOOK,str(self.text.insert.call_args_list))

    def test_direct_watch(self):
        self.buttons["Outlook 감시 시작"]()
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[1].secret,HOOK)
        self.request.assert_not_called()
        self.assertIn(HOOK_MODE,self.ask.call_args.args[1])
        self.error.assert_not_called()

    def test_optional_check(self):
        self.buttons["체크 메시지 전송"]()
        self.poll()
        self.request.assert_called_once()
        self.assertEqual(self.request.call_args.args,("Slack",HOOK))
        self.assertEqual(self.request.call_args.kwargs["payload"],{"text":"Patch Desk 패치 알림 · 체크 메시지입니다."})
        self.op.assert_not_called()
        self.single.assert_not_called()
        self.com.CoInitialize.assert_not_called()
        self.run.assert_not_called()
        self.buttons["Outlook 감시 시작"]()
        self.run.assert_called_once()
        self.request.assert_called_once()

    def test_failed_check_is_not_a_gate(self):
        self.request.side_effect=watcher.NetworkError("Slack",403)
        self.buttons["체크 메시지 전송"]()
        self.poll()
        self.assertIn("403",str(self.text.insert.call_args_list))
        self.buttons["Outlook 감시 시작"]()
        self.run.assert_called_once()
        self.request.assert_called_once()

    def test_switch_receiver(self):
        self.url.set(HOOK+"CHANNEL")
        self.buttons["체크 메시지 전송"]()
        self.poll()
        self.assertEqual(self.request.call_args.args[1],HOOK+"CHANNEL")
        self.mode.set(THREAD)
        self.assertEqual(self.url.get(),"")
        self.url.set("xoxb-test-value")
        self.mode.set(HOOK_MODE)
        self.assertEqual(self.url.get(),"")

    def test_settings_only(self):
        for name,flag in self.flags.items():
            flag.set(name=="운영툴 설정")
        for mode in [HOOK_MODE,THREAD]:
            if mode==THREAD:
                self.mode.set(mode)
                self.url.set("xoxb-mock")
                self.entries[1].set("C12345678")
            self.buttons["Outlook 감시 시작"]()
            self.assertEqual(self.run.call_args.kwargs["sections"],("운영툴 설정",))
            self.assertIn("전송 항목 | 운영툴 설정",self.ask.call_args.args[1])
            self.poll()
        self.assertEqual(self.run.call_count,2)

    def test_no_items(self):
        for flag in self.flags.values():
            flag.set(False)
        self.url.set("")
        self.buttons["Outlook 감시 시작"]()
        self.assertEqual(self.run.call_args.args[1].mode,"local")
        self.assertEqual(self.run.call_args.kwargs["sections"],())
        self.assertIn("Slack 끔",self.ask.call_args.args[1])
        self.request.assert_not_called()

    def test_invalid_url(self):
        self.url.set("https://example.invalid/not-slack")
        self.buttons["체크 메시지 전송"]()
        self.buttons["Outlook 감시 시작"]()
        self.assertEqual(self.error.call_count,2)
        self.request.assert_not_called()
        self.run.assert_not_called()


if __name__=="__main__":
    unittest.main(verbosity=2)
