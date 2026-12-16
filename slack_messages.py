"""One Outlook item owns one Slack thread. Never use a subject as an ID."""
import json
import re


PATCH = "패치 내역"
CHANGES = "게임서버 변경 사항"
SETTINGS = "운영툴 설정"
ALL_SECTIONS = (PATCH, CHANGES, SETTINGS)


def val(value):
    s = "" if value is None else str(value).strip()
    return "없음" if not s or s in ("-", "해당없음", "해당 없음") else s


def title_for(subject):
    return " ".join((subject or "").split())[:500] or "Patch Desk 패치 메일 · 제목 없음"


def section(text):
    return {"type":"section", "text":{"type":"plain_text","text":val(text),"emoji":False}}


# Only the generated result rows can enter a Slack code block.
_RESULT = re.compile(
    r"(AOS|iOS|PC|standard|partner) (수정|신규|동일) ([0-9]+\.[0-9]+\.[0-9]+) patchVersion "
    r"([0-9]+(?: → [0-9]+)?)(?: (추가|빈 JSON 복구))?"
)


def platform_block(lines):
    matches = [_RESULT.fullmatch(line) for line in lines]
    if not all(matches) or [m[1] for m in matches] not in (["AOS","iOS","PC"],["standard","partner"]):
        return None
    rows = [m.groups("") for m in matches]
    platform_width = max(len(row[0]) for row in rows)
    version_width = max(len(row[2]) for row in rows)
    patch_width = max(len(row[3]) for row in rows)
    # Each action has two Hangul syllables. Pad only the variable ASCII columns.
    formatted = [
        f"{platform:<{platform_width}}  {action}  {version:<{version_width}}  patchVersion {number:<{patch_width}}  {note}".rstrip()
        for platform, action, version, number, note in rows
    ]
    code = "```\n" + "\n".join(formatted) + "\n```"
    if len(code)>2900:
        return None
    return {"type":"section","text":{"type":"mrkdwn","text":code,"verbatim":True}}


def line_blocks(part):
    lines = [raw.strip() for raw in val(part).splitlines()]
    i = 0
    while i < len(lines):
        if i and ((lines[i].startswith("AOS ") and re.match(r"^\[QA[14]\] ", lines[i-1]))
                  or (lines[i].startswith("standard ") and lines[i-1].startswith("[ASIA QA1] "))):
            size = 2 if lines[i].startswith("standard ") else 3
            block = platform_block(lines[i:i+size])
            if block:
                yield block
                i += size
                continue
        line = lines[i]
        i += 1
        if not line:
            continue
        if line in ("패치 내역", "운영툴 설정"):
            yield {"type":"header", "text":{"type":"plain_text","text":line,"emoji":False}}
        elif line in ("게임서버 변경 사항", "게임 서버 변경 사항", "클라이언트 변경 사항"):
            if line in ("게임서버 변경 사항", "게임 서버 변경 사항"):
                yield {"type":"divider"}
            # Only fixed labels use markup. Never interpret mail text or filenames.
            yield {"type":"section","text":{"type":"mrkdwn","text":"*"+line+"*","verbatim":True}}
        else:
            for start in range(0, len(line), 2600):
                piece = line[start:start+2600].strip()
                if piece:
                    yield section(piece)


def payload(title, parts, *, divider_first=False):
    groups = [list(line_blocks(part)) for part in parts]
    blocks = [{"type":"divider"}] if divider_first else []
    for group in groups:
        if blocks and blocks[-1]["type"] != "divider":
            blocks.append({"type":"divider"})
        for block in group:
            if block["type"]=="divider" and blocks and blocks[-1]["type"]=="divider":
                continue
            blocks.append(block)
    # Preserve the entire normal QA1 + QA4 outcome, even for long change lists.
    if len(blocks)>50:
        tail = next((i for i,b in enumerate(blocks) if b.get("type")=="header"
                     and b["text"]["text"]=="운영툴 설정"),len(blocks)-11)
        keep = min(20, max(11,len(blocks)-tail+1))
        blocks=blocks[:49-keep]+[section("일부 내역 생략 · 전체 내역은 로컬 기록 확인")]+blocks[-keep:]
    return {"text":title_for(title),"blocks":blocks,"mrkdwn":False,"unfurl_links":False,"unfurl_media":False}


class DeliveryError(Exception):
    pass


class ThreadSlack:
    mode="thread"
    def __init__(self, token, channel, request):
        self.secret=token.strip()
        self.channel=channel.strip()
        self.request=request
        if not re.fullmatch(r"xoxb-[a-zA-Z0-9_-]+",self.secret):
            raise ValueError("Slack 앱의 봇 토큰(xoxb-)을 입력하세요. Webhook만 있으면 통합 메시지를 선택하세요.")
        if not re.fullmatch(r"[CGDU][A-Z0-9]{7,24}",self.channel):
            raise ValueError("Slack 채널 또는 대화 ID를 입력하세요. 링크와 채널명은 사용할 수 없습니다.")

    def send(self, body, *, parent=None):
        data=dict(body,channel=self.channel)
        if parent is not None:
            if not re.fullmatch(r"[0-9]+\.[0-9]+",parent):
                raise DeliveryError("부모 메시지 ID 확인 실패")
            data.update(thread_ts=parent,reply_broadcast=False)
        raw=self.request("Slack","https://slack.com/api/chat.postMessage",
                         headers={"Authorization":"Bearer "+self.secret},payload=data,limit=2*1024*1024)
        result=json.loads(raw)
        if result.get("ok") is not True:
            code=result.get("error")
            if code not in ("invalid_auth","not_authed","token_revoked","token_expired","missing_scope",
                            "not_in_channel","channel_not_found","is_archived","no_permission","invalid_blocks",
                            "restricted_action","thread_not_found","account_inactive","ratelimited"):
                code="응답 확인 필요"
            raise DeliveryError("Slack "+code)
        ts=result.get("ts")
        channel=result.get("channel")
        if not isinstance(ts,str) or not re.fullmatch(r"[0-9]+\.[0-9]+",ts):
            raise DeliveryError("메시지 ID 확인 실패")
        if not (channel==self.channel or (self.channel.startswith("U") and
                isinstance(channel,str) and re.fullmatch(r"D[A-Z0-9]{7,24}",channel))):
            raise DeliveryError("Slack 응답 수신처 불일치")
        return ts


class MailReport:
    """Only the alert worker touches parent_ts. Queue order isolates simultaneous mails."""
    def __init__(self, alerts, subject, sections=ALL_SECTIONS):
        self.alerts=alerts
        self.client=alerts.slack
        self.title=title_for(subject)
        self.selected=frozenset(sections).intersection(ALL_SECTIONS)
        self.parts=[]
        self.parent_ts=None
        if self.selected and self.client.mode=="thread":
            alerts.schedule("메일 제목",self.start)

    def start(self):
        self.parent_ts=self.client.send(payload(self.title,[self.title]))

    def reply(self, body):
        if not self.parent_ts:
            raise DeliveryError("부모 메시지 미확인 · 댓글 전송 생략")
        self.client.send(body,parent=self.parent_ts)

    def note(self,patch,changes):
        # Decide by source fields, never by matching words in a PDF or subject.
        full=PATCH+"\n"+patch
        self.alerts.log(full+"\n"+changes)
        parts=[]
        if PATCH in self.selected:
            parts.append(full)
        if CHANGES in self.selected:
            parts.append(changes)
        if parts:
            self._send(PATCH if PATCH in self.selected else CHANGES,["\n".join(parts)])

    def failure(self,text,status):
        """Keep the failure notice, without sending unchecked attachment details."""
        self.alerts.log(PATCH+"\n"+text)
        if PATCH in self.selected:
            self._send(PATCH,[PATCH+"\n"+text])
        elif SETTINGS in self.selected:
            self._send(SETTINGS,[SETTINGS+"\n"+status])
        elif CHANGES in self.selected:
            self._send(CHANGES,[CHANGES+"\n"+status])

    def settings(self,text):
        text = re.sub(r"^(\[(?:QA[14]|ASIA QA1)\] 처리 중단) \| ([^|\n]+) \| ",r"\1\n단계 | \2\n사유 | ",val(text),flags=re.M)
        body=SETTINGS+"\n"+text
        self.alerts.log(body)
        if SETTINGS in self.selected:
            self._send(SETTINGS,body.split("\n\n"))

    def _send(self,heading,parts):
        if self.client.mode=="thread":
            content=payload(heading,parts,divider_first=heading==SETTINGS)
            self.alerts.schedule(heading+" 댓글",lambda:self.reply(content))
        elif self.client.mode=="webhook":
            self.parts.extend(parts)

    def finish(self):
        if self.client.mode=="webhook" and self.parts:
            if self.selected=={SETTINGS}:
                body=payload(SETTINGS,self.parts)
            else:
                body=payload(self.title,[self.title,*self.parts])
            self.alerts.schedule("통합 메시지",lambda:self.client.send(body))
