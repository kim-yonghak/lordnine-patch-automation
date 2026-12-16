"""Run the PDF, version planner and Slack formatter entirely in memory."""
import argparse
import json
from pathlib import Path
from threading import Event

from qa4 import Entry, inputs, make_plan
from sites import QA4
from slack_messages import ALL_SECTIONS, SETTINGS, MailReport
from watcher import handle

SAMPLE = Path(__file__).with_name("tests") / "fixture.pdf"
SUBJECT = "[DEMO] 30.03.10 Dev 패치내역 (3월 16일 타겟 1차)"


class Preview:
    """Collect the webhook payload without creating a Slack client."""
    mode = "webhook"

    def __init__(self):
        self.slack = self
        self.messages = []

    def send(self, body):
        self.messages.append(body)

    def schedule(self, label, send):
        send()

    def log(self, text):
        pass


def compare(version, mode, log, stop):
    if mode != "preview":
        raise ValueError("This example only supports preview mode.")
    target, patch, _ = inputs(version, "")
    lines = [f"[{QA4.display}] 조회 전용 · 저장 없음 | {version}"]
    for client, (current, previous) in zip(
        QA4.clients, [("1.10.2", "4"), ("1.10.1", "8"), ("1.10.2", "5")], strict=True
    ):
        config = json.dumps({"patchVersion": previous, "feature": True})
        row = Entry(client, current, current, current, "https://cdn.example.invalid/", config)
        lines.append(make_plan(row, target, patch).label())
    return "\n".join(lines)


def preview(settings_only=False):
    out = Preview()
    report = MailReport(out, SUBJECT, (SETTINGS,) if settings_only else ALL_SECTIONS)
    state = handle(SUBJECT, [(SAMPLE.name, SAMPLE.read_bytes())], "preview",
                   report, out.log, Event(), perform=compare)
    report.finish()
    if state != "finished":
        raise RuntimeError(f"Demo failed ({state})")
    return out.messages[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings-only", action="store_true", help="Show version changes only")
    parser.add_argument("--json", action="store_true", help="Print Slack Block Kit JSON")
    args = parser.parse_args()
    message = preview(args.settings_only)
    if args.json:
        print(json.dumps(message, indent=2, ensure_ascii=False))
    else:
        for block in message["blocks"]:
            print("─" * 48 if block["type"] == "divider" else block["text"]["text"].strip("`"))
