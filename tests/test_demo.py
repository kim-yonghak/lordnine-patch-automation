"""Offline demo and public connection guard."""
from threading import Event
import unittest
from unittest.mock import patch

import demo
import portal
from qa4 import Stop
from sites import Site


class DemoTest(unittest.TestCase):
    def test_no_external_calls(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected network")), \
                patch("watcher.session", side_effect=AssertionError("unexpected Outlook")):
            result = demo.preview()
        text = "\n".join(b.get("text", {}).get("text", "") for b in result["blocks"])
        for expected in ("fixture.pdf", "1.10.2_5", "게임서버 변경 사항", "클라이언트 변경 사항"):
            self.assertIn(expected, text)
        for label in ("AOS 수정", "iOS 신규", "PC 동일"):
            self.assertIn(label, " ".join(text.split()))

    def test_settings_only(self):
        body = str(demo.preview(settings_only=True))
        self.assertIn("운영툴 설정", body)
        self.assertIn("4 → 5", body)
        for excluded in ("fixture.pdf", "게임서버 변경 사항", "클라이언트 변경 사항", demo.SUBJECT):
            self.assertNotIn(excluded, body)

    def test_public_sites_stop_before_login(self):
        with patch("portal.login_data") as credentials:
            for site in Site:
                self.assertTrue(site.host.endswith(".invalid"))
                for mode in ("check", "preview", "apply"):
                    with self.assertRaisesRegex(Stop, "데모 주소"):
                        portal._process("1.10.2_5", mode, print, Event(), site=site)
            credentials.assert_not_called()
