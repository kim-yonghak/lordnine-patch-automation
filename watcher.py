"""클래식 Outlook의 메일 폴더를 확인하고 PDF 요약을 Slack으로 전송."""
import hashlib
import json
import re
import sqlite3
import tempfile
import threading
import queue
import time
from contextlib import closing, ExitStack
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, HTTPRedirectHandler, build_opener

from patchnote import parse_pdf, NoteError
from slack_messages import ALL_SECTIONS, val, MailReport, DeliveryError, ThreadSlack, payload as slack_payload
from portal import FOLDER, process, process_selected, SelectedFailure
from sites import QA4, ASIA, ASIA_FOLDER, routes, scope_of
from asia_note import is_asia, parse_asia
from qa4 import Stop, require, inputs

MAX_FILE = 40 * 1024 * 1024


class NetworkError(Exception):
    def __init__(self, service, status, wait=0):
        self.status, self.wait = status, wait
        super().__init__(f"{service}: HTTP {status}" if status else f"{service}: 연결 또는 응답 확인 실패")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(service, url, *, headers=None, payload=None, limit=MAX_FILE):
    hdr = dict(headers or {})
    body = None
    if payload is not None:
        hdr["Content-Type"] = "application/json; charset=utf-8"
        body = json.dumps(payload, ensure_ascii=False).encode()
    try:
        with build_opener(NoRedirect()).open(Request(url, data=body, headers=hdr), timeout=45) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError("파일 또는 응답이 허용 크기를 초과했습니다.")
            return data
    except HTTPError as e:
        retry = e.headers.get("Retry-After", "")
        raise NetworkError(service, e.code, int(retry) if retry.isdigit() else 0) from None
    except (OSError, URLError):
        raise NetworkError(service, 0) from None


class Slack:
    mode = "webhook"

    def __init__(self, url):
        self.secret = url.strip()
        if not re.fullmatch(r"https://hooks\.slack\.com/services/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", self.secret):
            raise ValueError("Slack 설정에서 선택한 수신처 행의 Webhook URL을 입력하세요.")

    def send_check(self):
        """An optional stand-alone delivery check. Never include local or mail data."""
        message = "Patch Desk 패치 알림 · 체크 메시지입니다."
        self.send({"text":message})

    def send(self, payload):
        if request("Slack", self.secret, payload=payload).strip() != b"ok":
            raise RuntimeError("Slack 게시 결과 확인 필요")

    def post(self, text):
        self.send_lines(text, "Patch Desk 패치 PDF 분석 결과")

    def send_lines(self, text, fallback):
        self.send(slack_payload(fallback, re.split(r"\n\s*\n", val(text))))


class Local:
    mode, dest = "local", "LOCAL-ONLY"

    def __init__(self, log):
        self.log = log

    def check(self):
        pass

    def post(self, text):
        self.log(text)


def format_note(pdf, subject, name):
    parser = parse_asia if is_asia(pdf) else parse_pdf
    return summary(parser(pdf,subject),subject,name)


def summary(note,subject,name):
    return "\n".join(note_sections(note,name))


def note_sections(note,name):
    lines=[val(note["target"]), "패치일 "+val(note["patch_date"]), "첨부 | "+val(name)]
    lines.extend(val(line) for line in note["details"])
    group = ""
    for label, middle, value in note["rows"][3:]:
        if label=="DBPlan":
            lines.append((group+" " if group else "")+"DBPlan | "+val(middle))
        elif label in {"서버","API","Operation"}:
            keys,vals=middle.split("\n"),(value or "").split("\n")
            group=label
            if label=="서버":
                lines.extend(k+" | "+val(vals[i] if i<len(vals) else "") for i,k in enumerate(keys))
            else:
                lines.append(label+" | "+" / ".join(k+" "+val(vals[i] if i<len(vals) else "") for i,k in enumerate(keys)))
        elif label=="DB":
            lines.append("DB | 버전 "+val(middle)+" / SQL "+val(value).replace("\n"," / ")[:500])
        else:
            lines.append(" | ".join(val(v).replace("\n"," / ") for v in (label,middle,value)))
    patch="\n".join(lines)
    lines=[]
    for label,key in (("게임서버 변경 사항","server_changes"),("클라이언트 변경 사항","client_changes")):
        changes=val(note.get(key))
        lines.extend([label,changes[:700]+("…" if len(changes)>700 else "")])
    return patch,"\n".join(lines)


class OutlookBusy(Exception):
    pass


def session():
    from win32com.client import GetActiveObject
    return GetActiveObject("Outlook.Application").GetNamespace("MAPI")


def find_folder(ns, name):
    # If the user has several stores they can select the folder in classic Outlook before starting.
    wanted = name.strip().replace("\\","/").strip("/").casefold()
    explorer = ns.Application.ActiveExplorer()
    if explorer is not None:
        selected = explorer.CurrentFolder
        if selected and wanted in (selected.Name.casefold(), selected.FolderPath.replace("\\","/").strip("/").casefold()):
            return selected
    root = ns.GetDefaultFolder(6).Store.GetRootFolder()
    todo = [(root,root.Name)]
    matches = []
    while todo:
        folder, path = todo.pop()
        if wanted in (path.casefold(),folder.Name.casefold(),path.partition("/")[2].casefold()):
            matches.append(folder)
        for child in folder.Folders:
            todo.append((child,path+"/"+child.Name))
    if len(matches) != 1:
        raise ValueError(f"폴더 일치 {len(matches)}개. 클래식 Outlook에서 원하는 폴더를 직접 선택하고 감시를 다시 시작하세요.")
    return matches[0]


class Outlook:
    def __init__(self, ns, store_id, folder_id, folder_name=FOLDER):
        self.folder_name=folder_name
        self.folder_id=folder_id
        self.ns = ns
        self.store_id = store_id

    def pdf(self, mid, index, name):
        from pywintypes import com_error
        try:
            msg = self.ns.GetItemFromID(mid,self.store_id)
            require(msg.Parent.EntryID==self.folder_id and msg.Parent.Name==self.folder_name,"메일이 대상 폴더를 벗어났습니다.")
            att = msg.Attachments.Item(index)
            if att.FileName != name:
                raise ValueError("발견 시점과 첨부파일 이름이 달라 확인이 필요합니다.")
            if att.Size > MAX_FILE:
                raise ValueError("첨부 PDF가 40 MiB를 초과합니다.")
            # Use a fixed local name. Never interpret a mail-supplied filename as a path.
            with tempfile.TemporaryDirectory(prefix="PatchDesk-") as temp:
                target = Path(temp)/"attachment.pdf"
                att.SaveAsFile(str(target))
                if target.stat().st_size > MAX_FILE:
                    raise ValueError("첨부 PDF가 40 MiB를 초과합니다.")
                return target.read_bytes()
        except com_error as exc:
            raise OutlookBusy(f"COM 오류 {exc.hresult}. Outlook 동기화 및 접근 허용 창을 확인하세요.") from None


class Alerts:
    """Serialize Slack independently. A delivery failure cannot cause a second QA4 write."""
    def __init__(self,slack,log,sections=ALL_SECTIONS):
        self.sections=tuple(sections)
        self.slack,self.log=slack,log
        self.queue=queue.Queue()
        self.thread=threading.Thread(target=self.work,daemon=True)
        self.thread.start()

    def schedule(self,label,send):
        self.log("Slack 전송 대기 | "+label)
        self.queue.put((label,send))

    def post(self,text):
        self.log(text)
        if self.slack.mode=="webhook":
            self.schedule(text.splitlines()[0][:100],lambda:self.slack.post(text))

    def work(self):
        while True:
            job=self.queue.get()
            if job is None:
                return
            label,send=job
            for attempt in range(3):
                try:
                    send()
                    self.log("Slack 전송 완료 | "+label)
                    break
                except NetworkError as e:
                    if e.status==429 and attempt<2 and e.wait<=60:
                        time.sleep(max(2,e.wait))
                        continue
                    self.log(f"Slack 전송 확인 필요 | {e} | "+label)
                    break
                except DeliveryError as e:
                    self.log(f"Slack 전송 확인 필요 | {e} | "+label)
                    break
                except Exception:
                    self.log("Slack 결과 확인 필요 | "+label)
                    break
            time.sleep(1.1)

    def close(self):
        self.queue.put(None)
        self.thread.join(50)
        if self.thread.is_alive():
            self.log("Slack 전송 대기 중 종료 · 수신 여부 확인 필요")


def handle(subject, files, mode, post, log, stop, perform=process, scope="QA4"):
    require(scope in ("QA1","QA4","QA1 + QA4",ASIA.display), "한 메일에 여러 게임을 적용할 수 없습니다.")
    require(scope!=ASIA.display or perform is not process or mode=="off","ASIA 전용 처리기가 필요합니다.")
    settings = post.settings if isinstance(post,MailReport) else post
    results=[]
    for name, data in files:
        try:
            note=parse_asia(data,subject) if scope==ASIA.display else parse_pdf(data,subject)
            if note["cdn"]:
                inputs(note["cdn"],"")
            content=note_sections(note,name) if isinstance(post,MailReport) else summary(note,subject,name)
            results.append((note,content))
        except Exception as exc:
            reason=str(exc) if isinstance(exc,(Stop,NoteError)) else type(exc).__name__
            error=f"[패치 PDF 분석 실패 · {scope} 변경 없음]\n메일 | {val(subject)[:300]}\n첨부 | {val(name)[:180]}\n사유 | {reason[:220]}"
            if isinstance(post,MailReport):
                post.failure(error,f"[{scope}] PDF 분석 실패 · 변경 없음\n사유 | {reason[:220]}")
            else:
                post(error)
            return "parse_error"
    for _,content in results:
        if isinstance(post,MailReport):
            post.note(*content)
        else:
            post(content)
    if mode=="off" or stop.is_set():
        if isinstance(post,MailReport): settings(f"[{scope}] "+("자동화 꺼짐" if mode=="off" else "감시 중지 · 저장 없음"))
        return "off"
    versions={note["cdn"] for note,_ in results if note["cdn"]}
    if not versions:
        settings(f"[{scope}] CDN Patch Version 없음 · 설정 생략")
        return "empty"
    if len(versions)!=1:
        error=f"[{scope}] PDF 간 CDN 버전 불일치 · 변경 보류"
        settings(error if isinstance(post,MailReport) else error+"\n"+val(subject)[:300])
        return "conflict"
    version=versions.pop()
    log(f"PDF 인식 | {version} · {scope} "+("자동 적용" if mode=="apply" else "조회 전용"))
    try:
        response=perform(version,mode,log,stop)
        state="finished"
    except Exception as exc:
        reason=str(exc) if isinstance(exc,Stop) else type(exc).__name__
        response=reason if isinstance(exc,SelectedFailure) else f"[{scope}] 처리 중단 | {version}\n{reason}"
        state="review"
    settings(response)
    return state


def discover(db,folder,cutoff,stop,expected=FOLDER):
    require(expected in (FOLDER,ASIA_FOLDER) and folder.Name==expected,"감시 폴더 이름이 일치하지 않습니다.")
    items=folder.Items
    items.Sort("[ReceivedTime]",True)
    msg=items.GetFirst()
    pending=[]
    while msg is not None and not stop.is_set():
        if msg.Class==43:
            stamp=msg.ReceivedTime.timestamp()
            if stamp<cutoff:
                break
            mid=msg.EntryID
            if mid and msg.DownloadState==1 and not db.execute("SELECT 1 FROM seen WHERE id=?",(mid,)).fetchone():
                attachments=msg.Attachments
                files=[]
                for i in range(1,attachments.Count+1):
                    name=attachments.Item(i).FileName or ""
                    if name.lower().endswith(".pdf"):
                        files.append((i,name))
                if files:
                    pending.append((mid,msg.Subject or "",files))
        msg=items.GetNext()
    return list(reversed(pending))


def batch(db,folder,source,cutoff,mode,post,log,stop,perform=process,scope="QA4"):
    expected=ASIA_FOLDER if scope==ASIA.display else FOLDER
    for mid,subject,files in discover(db,folder,cutoff,stop,expected):
        if stop.is_set():
            break
        try:
            blobs=[(name,source.pdf(mid,i,name)) for i,name in files]
        except OutlookBusy:
            log("Outlook 첨부 동기화 대기 · 다음 확인 시 재시도")
            break
        except Exception as exc:
            text=f"[PDF 읽기 실패 · {scope} 변경 없음]\n{val(subject)[:300]}\n{type(exc).__name__}"
            if isinstance(post,Alerts):
                notice=MailReport(post,subject,post.sections)
                notice.failure(text,f"[{scope}] PDF 읽기 실패 · 변경 없음")
                notice.finish()
            else:
                post(text)
            with db:
                db.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?)",(mid,"read_error",time.time()))
            continue
        with db:
            new=db.execute("INSERT OR IGNORE INTO seen VALUES(?,?,?)",(mid,"running",time.time())).rowcount
        if not new:
            continue
        log("새 패치 메일 감지 | "+expected+" | "+subject[:250])
        report=MailReport(post,subject,post.sections) if isinstance(post,Alerts) else post
        try:
            state=handle(subject,blobs,mode,report,log,stop,perform,scope)
        finally:
            if isinstance(report,MailReport):
                report.finish()
        with db:
            db.execute("UPDATE seen SET state=? WHERE id=?",(state,mid))


def run(home,slack,folder_name,log,stop,mode="off",*,local_ip=False,sites=(QA4,),sections=ALL_SECTIONS):
    from functools import partial
    from pywintypes import com_error
    from portal import login_data
    groups=routes(sites)
    require(folder_name==next(iter(groups)) and mode in ("off","preview","apply"),"운영툴 감시 설정이 다릅니다.")
    if mode!="off":
        for site in sites:
            login_data(site)
    with ExitStack() as stack:
        lock=stack.enter_context(closing(sqlite3.connect(home/"qa4.lock",timeout=0)))
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            raise Stop("패치 감시 프로그램이 이미 실행 중입니다.") from None
        jobs=[]
        for name,targets in groups.items():
            try:
                folder=find_folder(session(),name)
                require(folder.Name==name,f"정확한 {name} 폴더가 필요합니다.")
                fid,sid,path=folder.EntryID,folder.StoreID,folder.FolderPath
                del folder
            except com_error as exc:
                raise Stop(f"{name} Outlook 메일함 연결 확인 필요 · COM {exc.hresult}") from None
            except ValueError as exc:
                raise Stop(f"{name} | {exc}") from None
            ident=hashlib.sha256((sid+"|"+fid).encode()).hexdigest()[:20]
            db=stack.enter_context(closing(sqlite3.connect(home/(ident+".sqlite3"))))
            db.execute("CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY,state TEXT,stamp REAL)")
            if db.execute("SELECT count(*) FROM seen WHERE state='running'").fetchone()[0]:
                log(name+" 이전 실행 중단 이력 있음 · 운영툴 확인 필요, 자동 재적용 없음")
            operation=partial(process_selected,local_ip=local_ip,sites=targets)
            jobs.append((name,fid,sid,db,operation,scope_of(targets)))
            log("폴더 확인 | "+path+" → "+scope_of(targets))
        alerts=Alerts(slack,log,sections)
        try:
            cutoff=time.time()
            log("감시 중 | "+" / ".join(groups)+" | 5초 간격 · 이후 수신한 새 메일부터 처리")
            last=time.monotonic()
            while not stop.is_set():
                healthy=True
                for name,fid,sid,db,operation,scope in jobs:
                    if stop.is_set():
                        break
                    try:
                        ns=session()
                        folder=ns.GetFolderFromID(fid,sid)
                        require(folder.EntryID==fid and folder.StoreID==sid and folder.Name==name,
                                f"{name} 폴더가 변경되었습니다. 감시를 다시 시작하세요.")
                        batch(db,folder,Outlook(ns,sid,fid,name),cutoff,mode,alerts,log,stop,operation,scope)
                    except com_error as exc:
                        healthy=False
                        log(f"{name} Outlook 연결 재시도 예정 | COM {exc.hresult}")
                if healthy and time.monotonic()-last>=60:
                    log("감시 중 | Outlook 연결 정상")
                    last=time.monotonic()
                stop.wait(5)
        finally:
            alerts.close()
