from test_qa4 import Path,os,sync_playwright,unittest,URL,Stop
from unittest.mock import Mock
from threading import Event
import portal

class LocalIp(unittest.TestCase):
    def test_only_opt_in(self):
        pw=Mock()
        portal.launch_qa4(pw)
        pw.chromium.launch.assert_called_once_with(channel="chrome",headless=True,args=[])
        for visible in (True,False):
            portal.launch_qa4(pw,visible=visible,local_ip=True)
            pw.chromium.launch.assert_called_with(channel="chrome",headless=not visible,
                args=["--disable-features=WebRtcHideLocalIpsWithMdns"])

    def test_no_input_on_ip_notice(self):
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.getenv("QA_TEST_BROWSER"),
                channel=None if os.getenv("QA_TEST_BROWSER") else "chrome",args=["--disable-gpu"])
            try:
                for msg,mode,expected in [
                    ("로컬 IP를 찾을 수 없습니다.",False,"체크"),
                    ("로컬 IP를 찾을 수 없습니다.",True,"켠 상태"),
                    ("허용되지 않은 IP입니다.",True,"접근을 제한")]:
                    with self.subTest(msg=msg,mode=mode):
                        ctx=browser.new_context(service_workers="block")
                        info=portal.ConnectionInfo(lambda _:None,local_ip=mode)
                        portal.protect(ctx,info)
                        page=ctx.new_page()
                        info.bind(page)
                        calls=[]
                        def mock(route):
                            calls.append(route.request.url)
                            return route.fulfill(content_type="text/html; charset=utf-8",
                                    body=f'<button onclick="window.bad=true">Login</button><p>{msg}</p>'
                                         '<input type=text><input type=password>')
                        page.route("**/*",mock)
                        credentials=Mock(side_effect=AssertionError("Credentials requested"))
                        with self.assertRaisesRegex(Stop,expected):
                            portal.execute_page(page,"","check",lambda _:None,Event(),credentials,info)
                        self.assertEqual(calls,[URL])
                        self.assertIsNone(page.evaluate("window.bad"))
                        credentials.assert_not_called()
                        ctx.close()
            finally:
                browser.close()

    def test_reports_only_status(self):
        from types import SimpleNamespace as N
        lines=[]
        info=portal.ConnectionInfo(lines.append)
        page=Mock()
        page.url=URL+"?id=hidden"
        page.get_by_text.return_value.filter.return_value.count.return_value=1
        page.locator.return_value.count.return_value=0
        info.report(page)
        self.assertIn("Private IP 표시",lines[0])
        self.assertNotIn("hidden",str(lines))
        self.assertNotIn("192.168.",str(lines))

if __name__=="__main__":
    unittest.main(verbosity=2)
