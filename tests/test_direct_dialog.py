"""Exercise the register -> preview -> save path without a live UI or server."""
from test_desktop import Variable,unittest,Mock,patch,SimpleNamespace
import manual
from sites import ASIA,QA4
from portal import ManualPreview


class Dialog(unittest.TestCase):
    def test_no_implicit_save_target(self):
        for selection in ((),(QA4,ASIA),(manual.QA1,QA4,ASIA)):
            with self.subTest(selection=selection):
                radio=Mock()
                button=Mock()
                tk=SimpleNamespace(StringVar=Variable,Toplevel=Mock())
                ttk=SimpleNamespace(Frame=Mock(),Label=Mock(),Radiobutton=radio,Entry=Mock(),Button=button)
                with patch.object(manual,"tk",tk),patch.object(manual,"ttk",ttk),patch.object(manual,"process") as op:
                    manual.open_dialog(Mock(),selection,True,Mock())
                    self.assertEqual([c.kwargs["value"] for c in radio.call_args_list],["QA1","QA4","ASIA QA1"])
                    choice=radio.call_args.kwargs["variable"]
                    self.assertEqual(choice.get(),"")
                    for call in radio.call_args_list:
                        self.assertIs(choice,call.kwargs["variable"])
                    for call in button.call_args_list[:2]:
                        call.kwargs["command"]()
                    op.assert_not_called()

    def test_clicks(self):
        buttons={}
        inputs=[]
        def button(*a,**kw):
            b=Mock()
            b.command=kw["command"]
            buttons[kw["text"]]=b
            return b
        def entry(*a,**kw):
            inputs.append(kw["textvariable"])
            return Mock()
        def radio(*a,**kw):
            if not inputs:
                inputs.append(kw["variable"])
            self.assertIs(kw["variable"],inputs[0])
            return Mock()
        win=Mock()
        tk=SimpleNamespace(StringVar=Variable,Toplevel=Mock(return_value=win))
        ttk=SimpleNamespace(Frame=Mock(),Separator=Mock(),Label=Mock(),Radiobutton=radio,Entry=entry,Button=button)
        with patch.object(manual,"tk",tk),patch.object(manual,"ttk",ttk),patch.object(manual,"process") as proc, \
             patch.object(manual.threading,"Thread",side_effect=lambda target,daemon:SimpleNamespace(start=target)):
            manual.open_dialog(Mock(),(ASIA,),True,Mock())
            server,version,patchno=inputs
            self.assertEqual(server.get(),"ASIA QA1")
            version.set("1.10.1")
            patchno.set("5")
            save=buttons["실제 저장"]
            lookup=buttons["변경 내역 조회"]
            save.command()
            proc.assert_not_called()
            p=ManualPreview(ASIA,"1.10.1_5",(),"조회",True)
            proc.return_value=p
            lookup.command()
            win.after.call_args.args[1]()
            self.assertEqual(proc.call_args.args[1],"manual_preview")
            self.assertEqual(save.configure.call_args.kwargs["state"],"normal")
            server.set("QA4")
            self.assertEqual(save.configure.call_args.kwargs["state"],"disabled")
            save.command()
            proc.assert_called_once()
            server.set("ASIA QA1")
            lookup.command()
            win.after.call_args.args[1]()
            patchno.set("6")
            self.assertEqual(save.configure.call_args.kwargs["state"],"disabled")
            patchno.set("5")
            lookup.command()
            win.after.call_args.args[1]()
            proc.return_value="저장 성공"
            save.command()
            win.after.call_args.args[1]()
            self.assertEqual(proc.call_args.args[1],"manual_save")
            self.assertIs(proc.call_args.kwargs["expected"],p)
            self.assertIs(proc.call_args.kwargs["site"],ASIA)
            self.assertEqual(save.configure.call_args.kwargs["state"],"disabled")
            buttons["닫기"].command()
            win.destroy.assert_called_once()

if __name__=="__main__":
    unittest.main(verbosity=2)
