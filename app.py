"""Desktop UI for PatchDesk.pyw."""
import os
import queue
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from watcher import Local, Slack, format_note, run, handle, request, ThreadSlack
from slack_messages import ALL_SECTIONS, DeliveryError, payload
from watcher import NetworkError
from sites import QA1, QA4, ASIA, ASIA_FOLDER, scope_of, routes
from asia_note import is_asia
import ui_style as ui
from manual import open_dialog
from portal import FOLDER, store_login, process, process_selected, clear_session
from qa4 import Stop
HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "PatchDeskDemo"
HOME.mkdir(exist_ok=True)


def destination_for(mode, url, log, channel=""):
    if mode == "local":
        return Local(log)
    if mode == "thread":
        return ThreadSlack(url,channel,request)
    if mode=="webhook":
        return Slack(url)
    raise ValueError("Slack 수신 방식을 선택하세요.")


def compare_pdf(path, log, stop, local_ip,sites=(QA4,)):
    """Local PDF comparison always uses preview, independent of GUI watch mode."""
    data=path.read_bytes()
    groups=routes(sites)
    try:
        folder=ASIA_FOLDER if is_asia(data) else FOLDER
    except Exception as exc:
        log("패치 PDF 분석 실패 · 서버 조회 없음 · "+type(exc).__name__)
        return "parse_error"
    if folder not in groups:
        log(f"이 PDF의 대상 폴더 {folder}가 선택되지 않았습니다. 서버 조회 없음")
        return "wrong_product"
    sites=groups[folder]
    scope=scope_of(sites)
    log(f"PDF로 {scope} 조회 | 클라이언트 설정 비교 · 저장 없음 · Slack 전송 없음")
    def read_only(version, mode, report, cancel):
        if mode != "preview":
            raise Stop("PDF 조회에서 저장 모드는 사용할 수 없습니다.")
        if sites==(QA4,):
            return process(version, "preview", report, cancel, local_ip=local_ip)
        return process_selected(version,"preview",report,cancel,sites=sites,local_ip=local_ip)
    return handle(path.stem, [(path.name,data)], "preview", log, log, stop, read_only,scope)


def watch_prompt(selected, sel, destination,sites=(QA4,)):
    scope=scope_of(sites)
    status={"off":"운영툴 끔 · 접속 없음","preview":scope+" 조회 전용 · 저장 없음",
            "apply":scope+" 자동 적용 · 실제 저장"}[selected]
    slack="Slack 끔 · 알림 없이 로컬에만 기록" if sel=="local" else "Slack 켬 · "+destination
    details="감시 시작 후 각 폴더에 도착하는 새 메일만 처리합니다.\n"+"\n".join(
        folder+"  →  "+scope_of(targets) for folder,targets in routes(sites).items())
    if selected!="off":
        details+="\n\n"+"\n".join(site.display+"   "+site.url+"\n"+site.project+" · "+" / ".join(site.clients) for site in sites)
    if selected=="apply":
        details+=("\n\n각 폴더에 지정된 프로젝트와 클라이언트의 버전 설정만 변경합니다.\n"
                  "신규 버전은 직전 행을 복사합니다. 신규 행과 버전 및 URL이 일치하면 빈 JSON도 복구합니다.\n"
                  "서버와 플랫폼마다 따로 저장하므로 일부만 성공할 수 있습니다.")
    return status+"\n"+slack+"\n\n"+details+"\n\n이 설정으로 감시를 시작할까요?"


def test_thread_delivery(slack,log,stop):
    parent="Patch Desk · Slack 스레드 연결 테스트"
    ts=slack.send(payload(parent,[parent]))
    log("Slack 테스트 본문 전송 완료")
    if stop.wait(1.1):
        log("테스트 중지 · 댓글 생략")
        return
    slack.send(payload("스레드 댓글 테스트",["댓글 연결 확인 · 운영툴 변경 없음"],divider_first=True),parent=ts)
    log("Slack 테스트 댓글 전송 완료 · 수신처에서 스레드를 확인하세요.")


def main():
    root = tk.Tk()
    root.title("Patch Desk 2.2  ·  DEMO  |  Outlook 패치 감시 · QA1 / QA4 / ASIA QA1")
    ui.install_theme(root)
    frame = ttk.Frame(root, padding=(20,16), style="Base.TFrame")
    frame.pack(fill="both",expand=True)
    for col in range(2):
        frame.columnconfigure(col, weight=1, uniform="cards")
    frame.rowconfigure(2,weight=1)
    header=ttk.Frame(frame,style="Base.TFrame")
    header.grid(row=0,columnspan=2,sticky="ew",pady=(0,14))
    ttk.Label(header,text="Patch Desk 패치 자동화",style="Title.TLabel").pack(side="left")
    ttk.Label(header,text="v2.2",style="Version.TLabel").pack(side="left",padx=12)
    bar=ttk.Frame(header,style="Base.TFrame")
    bar.pack(side="right")
    ops=ttk.Frame(frame,padding=(18,14))
    ops.grid(row=1,column=0,sticky="nsew",padx=(0,7))
    alerts=ttk.Frame(frame,padding=(18,14))
    alerts.grid(row=1,column=1,sticky="nsew",padx=(7,0))
    for panel in (ops,alerts):
        panel.columnconfigure(0,weight=1)
        panel.rowconfigure(8,weight=1)
    def row(panel,number,pady=0):
        section=ttk.Frame(panel)
        section.grid(row=number,column=0,sticky="ew",pady=pady)
        return section
    def even(parent,items):
        for i,item in enumerate(items):
            parent.columnconfigure(i,weight=1,uniform="cells")
            item.grid(row=0,column=i,sticky="ew",padx=(4 if i else 0,4 if i<len(items)-1 else 0))

    top=row(ops,0)
    ttk.Label(top,text="대상 서버",style="Heading.TLabel").pack(side="left")
    count=ttk.Label(top,style="Accent.TLabel")
    count.pack(side="right")
    targets=row(ops,1,(10,0))
    flags={site:tk.BooleanVar(value=site is QA4) for site in (QA1,QA4,ASIA)}
    server_buttons=[ttk.Checkbutton(targets,text=site.display,variable=flag,style="Site.TCheckbutton")
                    for site,flag in flags.items()]
    even(targets,server_buttons)
    def selected_sites():
        return tuple(s for s,flag in flags.items() if flag.get())
    site_hint=tk.StringVar()
    def update_target(*args):
        sites=selected_sites()
        count.configure(text=f"{len(sites)}개 선택",style="Accent.TLabel" if sites else "Warning.TLabel")
        site_hint.set("     ".join(k+" → "+scope_of(v) for k,v in routes(sites).items())
                      if sites else "감시할 서버를 한 곳 이상 선택하세요.")
    for flag in flags.values():
        flag.trace_add("write",update_target)
    update_target()
    ttk.Label(ops,textvariable=site_hint,style="Hint.TLabel").grid(row=2,sticky="w",pady=(6,9))
    toolbar=row(ops,3)
    register1=ttk.Button(toolbar,text="QA1 계정 등록")
    register=ttk.Button(toolbar,text="QA4 계정 등록")
    register_asia=ttk.Button(toolbar,text="ASIA 계정 등록")
    even(toolbar,[register1,register,register_asia])
    settings=row(ops,4,(12,8))
    settings.columnconfigure(1,weight=1)
    qa_options={"운영툴 끔":"off","조회 전용 · 저장 없음":"preview","자동 적용 · 실제 저장":"apply"}
    qa=tk.StringVar(value=list(qa_options)[1])
    execution=ttk.Label(settings,text="실행 모드",style="Sub.TLabel")
    execution.grid(row=0,column=0,sticky="w",padx=(0,12))
    qa_field=ttk.Combobox(settings,textvariable=qa,values=list(qa_options),state="readonly",width=24)
    qa_field.grid(row=0,column=1,sticky="ew")
    def show_execution(*args):
        write=qa_options[qa.get()]=="apply"
        execution.configure(text="실제 저장" if write else "실행 모드",
                            style="Warning.TLabel" if write else "Sub.TLabel")
    qa.trace_add("write",show_execution)
    rtc=tk.BooleanVar(value=False)
    rtc_toggle=ttk.Checkbutton(ops,text="운영툴 전용 Chrome에서 WebRTC 로컬 IP 표시",variable=rtc)
    rtc_toggle.grid(row=5,sticky="w")
    ttk.Label(ops,text="선택한 운영툴 사이트에 PC의 로컬 IP가 보일 수 있습니다.",
              style="Sub.TLabel").grid(row=6,sticky="w",pady=(2,0))
    tools=row(ops,9,(12,0))
    check=ttk.Button(tools,text="로그인 및 목록 확인")
    diagnose=ttk.Button(tools,text="창 표시 진단")
    even(tools,[check,diagnose])

    modes = {"Slack 끔 · 결과는 로컬 기록":"local","Webhook · DM / 단체 채널":"webhook",
             "스레드 · Slack 봇 + 채널 ID":"thread"}
    mode = tk.StringVar(value=next(iter(modes)))
    ttk.Label(alerts,text="Slack 알림",style="Heading.TLabel").grid(row=0,sticky="w")
    choose=ttk.Combobox(alerts,textvariable=mode,values=list(modes),state="readonly")
    choose.grid(row=1,sticky="ew",pady=(10,0))
    credentials=row(alerts,2,(10,0))
    credentials.columnconfigure(1,weight=1)
    fields,widgets,labels={},{},{}
    for i,key in enumerate(("credential","channel")):
        fields[key]=tk.StringVar()
        labels[key]=ttk.Label(credentials,text="채널 또는 대화 ID",style="Sub.TLabel")
        labels[key].grid(row=i,column=0,sticky="w",padx=(0,10),pady=3)
        widgets[key]=ttk.Entry(credentials,textvariable=fields[key],show="*" if i==0 else "",width=18)
        widgets[key].grid(row=i,column=1,sticky="ew",pady=3)
    trial=ttk.Button(alerts,text="Slack 스레드 전송 테스트",command=lambda:launch(thread_test=True))
    check_message=ttk.Button(alerts,text="체크 메시지 전송",command=lambda:launch(webhook_test=True))
    for ctrl in (trial,check_message):
        ctrl.grid(row=4,sticky="w",pady=(8,0))
    hint=tk.StringVar()
    tip=ttk.Label(alerts,textvariable=hint,style="Sub.TLabel",justify="left")
    tip.grid(row=3,sticky="ew",pady=(8,0))
    filters=row(alerts,5,(10,0))
    section_flags={name:tk.BooleanVar(value=True) for name in ALL_SECTIONS}
    section_checks=[]
    section_hint=ttk.Label(filters,style="Sub.TLabel")
    section_hint.grid(row=0,column=0,columnspan=3,sticky="w",pady=(0,4))
    def selected_sections():
        return tuple(name for name,flag in section_flags.items() if flag.get())
    def update_sections(*args):
        if not selected_sections():
            section_hint.configure(text="선택 없음 · Slack 자동 전송 끔",style="Warning.TLabel")
        else:
            section_hint.configure(text="전송 항목  ·  게임서버 변경 사항에 클라이언트 변경 사항 포함",style="Sub.TLabel")
    for j,(name,flag) in enumerate(section_flags.items()):
        ctrl=ttk.Checkbutton(filters,text=name,variable=flag)
        ctrl.grid(row=1,column=j,sticky="w",padx=(0,12 if j<2 else 0))
        filters.columnconfigure(j,weight=1)
        section_checks.append(ctrl)
        flag.trace_add("write",update_sections)
    update_sections()
    def enable_destination():
        sel=modes[mode.get()]
        for ctrl in section_checks:
            ctrl.configure(state="normal" if sel!="local" else "disabled")
        widgets["credential"].configure(state="disabled" if sel=="local" else "normal")
        widgets["channel"].configure(state="normal" if sel=="thread" else "disabled")
        trial.configure(state="normal" if sel=="thread" else "disabled")
        check_message.configure(state="normal" if sel=="webhook" else "disabled")

    def show_mode(*args):
        sel=modes[mode.get()]
        for var in fields.values():
            var.set("")
        for item,visible in ((credentials,sel!="local"),(labels["channel"],sel=="thread"),
                             (widgets["channel"],sel=="thread"),(trial,sel=="thread"),
                             (check_message,sel=="webhook")):
            if visible:
                item.grid()
            else:
                item.grid_remove()
        labels["credential"].configure(text="봇 토큰 (xoxb-)" if sel=="thread" else "Webhook URL")
        tip.configure(style="Note.TLabel" if sel=="local" else "Sub.TLabel")
        hint.set("chat:write 권한이 있는 봇을 채널에 초대하세요." if sel=="thread"
                 else "URL에 연결된 DM 또는 채널 한 곳에 보냅니다." if sel=="webhook"
                 else "진행 내역은 이 PC에만 기록합니다.\n알림을 받으려면 Webhook 또는 스레드를 선택하세요.")
        enable_destination()
    mode.trace_add("write",show_mode)
    show_mode()
    ttk.Label(alerts,text="PDF 확인  ·  저장 및 Slack 전송 없음",style="Sub.TLabel").grid(row=8,sticky="sw",pady=(10,0))
    pdf=row(alerts,9,(6,0))
    history=ttk.Frame(frame,padding=(18,12,18,16))
    history.grid(row=2,columnspan=2,sticky="nsew",pady=(14,0))
    history.columnconfigure(0,weight=1)
    history.rowconfigure(1,weight=1)
    info=row(history,0,(0,10))
    state=tk.StringVar(value="대기 중   |   감시를 시작하려면 클래식 Outlook을 켜 두세요.")
    ttk.Label(info,text="진행 내역",style="Heading.TLabel").pack(side="left")
    ttk.Button(info,text="기록 폴더 열기",command=lambda:os.startfile(HOME)).pack(side="right")
    ttk.Label(info,textvariable=state,style="Accent.TLabel").pack(side="left",padx=16)
    logbox=tk.Text(history,width=1,height=7,wrap="word",state="disabled",font=ui.BODY,
                   bg=ui.FIELD,fg=ui.TEXT,selectbackground=ui.SELECT,selectforeground=ui.TEXT,
                   relief="flat",highlightthickness=0,padx=14,pady=10,spacing1=2,spacing3=3)
    logbox.grid(row=1,column=0,sticky="nsew")
    scroll=ttk.Scrollbar(history,orient="vertical",command=logbox.yview)
    scroll.grid(row=1,column=1,sticky="ns")
    logbox.configure(yscrollcommand=scroll.set)
    for tag,color in (("time",ui.SUB),("error",ui.PINK),("ok",ui.MINT),("normal",ui.TEXT)):
        logbox.tag_configure(tag,foreground=color)
    events = queue.Queue()
    active = False
    stop = threading.Event()
    def log(msg):
        events.put(("msg",msg))
    def save_account(site=QA4):
        if active: return
        win=tk.Toplevel(root)
        win.title(f"{site.display} 계정 등록 · 2.2")
        win.transient(root)
        win.resizable(False, False)
        win.grab_set()
        panel=ttk.Frame(win,padding=18)
        panel.pack()
        ttk.Label(panel,text=f"{site.display} 운영툴 로그인",style="Dialog.TLabel").pack(anchor="w")
        ttk.Label(panel,text=site.url,style="Hint.TLabel").pack(anchor="w",pady=(2,10))
        ttk.Label(panel,text="아이디",style="Sub.TLabel").pack(anchor="w",pady=(4,5))
        user=ttk.Entry(panel,width=50)
        user.pack(fill="x")
        ttk.Label(panel,text="비밀번호",style="Sub.TLabel").pack(anchor="w",pady=(10,5))
        password=ttk.Entry(panel,show="*",width=50)
        password.pack(fill="x")
        ttk.Label(panel,text="이번 실행에서만 사용하면 프로그램을 다시 열 때 재입력이 필요합니다.",style="Sub.TLabel").pack(anchor="w",pady=(12,0))
        def save(persist):
            try:
                store_login(user.get(),password.get(),persist=persist,site=site)
            except Stop as error:
                msg=str(error)
                log(f"{site.name} 계정 등록 | "+msg)
                if persist and "Windows" in msg:
                    msg+="\n\n입력한 상태에서 ‘이번 실행에서만 사용’을 선택할 수 있습니다."
                messagebox.showerror("계정 등록",msg,parent=win)
                return
            except Exception as error:
                messagebox.showerror("계정 등록","등록 처리 오류 ("+type(error).__name__+")",parent=win)
                return
            password.delete(0,"end")
            win.destroy()
            kind="Windows 저장 및 읽기 확인 완료" if persist else "이번 실행에서만 사용 · Windows에 저장하지 않음"
            log(f"{site.name} 계정 등록 | "+kind)
            state.set(f"{site.name} 계정 등록 완료   |   대상 서버에서 {site.name} 선택 후 목록을 확인하세요.")
        choices=ttk.Frame(panel)
        choices.pack(fill="x",pady=(12,0))
        ttk.Button(choices,text="이번 실행에서만 사용",command=lambda:save(False)).pack(side="left")
        ttk.Button(choices,text="Windows에 저장",style="Primary.TButton",command=lambda:save(True)).pack(side="right")
        user.focus_set()
    register.configure(command=save_account)
    register1.configure(command=lambda:save_account(QA1))
    register_asia.configure(command=lambda:save_account(ASIA))
    def poll():
        nonlocal active
        while not events.empty():
            typ,msg = events.get_nowait()
            if typ == "done":
                active = False
                state.set("대기 중   |   최근 작업이 종료되었습니다.")
                qa_field.configure(state="readonly")
                stop_button.configure(state="disabled")
                enable_destination()
                rtc_toggle.configure(state="normal")
                for ctrl in (*server_buttons,register,register1,register_asia,check,diagnose):
                    ctrl.configure(state="normal")
                choose.configure(state="readonly")
                start.configure(state="normal")
                preview.configure(state="normal")
                compare.configure(state="normal")
                continue
            if msg.startswith("감시 중 |"):
                delivery=mode.get() if selected_sections() else "Slack 끔"
                state.set("감시 중   |   "+scope_of(selected_sites())+"   ·   "+qa.get()+"   ·   "+delivery)
            line = datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " | " + msg + "\n"
            logbox.configure(state="normal")
            tag=("error" if any(w in msg for w in ("실패","중단","확인 필요","오류 발생")) else
                 "ok" if any(w in msg for w in ("완료","성공","연결 정상")) else "normal")
            logbox.insert("end",line[:22],"time",line[22:],tag)
            if int(logbox.index("end-1c").split(".")[0]) > 1300:
                logbox.delete("1.0","301.0")
            logbox.see("end")
            logbox.configure(state="disabled")
            try:
                logfile=HOME/"test.log"
                if logfile.exists() and logfile.stat().st_size>2_000_000:
                    logfile.replace(HOME/"test.previous.log")
                with logfile.open("a",encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass
        root.after(200,poll)
    def launch(file=None,test=False,visible=False,compare_only=False,thread_test=False,webhook_test=False):
        nonlocal active
        if active:
            return
        values = {k:v.get().strip() for k,v in fields.items()}
        sel = modes[mode.get()]
        selected=qa_options[qa.get()]
        local_ip=bool(rtc.get())
        sites=selected_sites()
        if not sites and (test or compare_only or not (file or webhook_test or thread_test)):
            messagebox.showwarning("대상 서버 선택","QA1, QA4, ASIA QA1 중 한 곳 이상 선택하세요.",parent=root)
            return
        scope=scope_of(sites) if sites else ""
        sections=selected_sections() if sel!="local" else ()
        destination=mode.get()
        if not sections and not (webhook_test or thread_test):
            sel="local"
            destination="Slack 끔 · 결과는 로컬 기록"
        if not file and not test:
            try:
                slack = destination_for(sel,values["credential"],log,values["channel"])
                if sel=="thread":
                    destination+="  ·  "+slack.channel
                if sections:
                    destination+="\n전송 항목 | "+" / ".join(sections)
            except ValueError as e:
                messagebox.showerror("Slack 수신처 확인",str(e))
                return
            if webhook_test:
                if sel!="webhook":
                    return
            elif thread_test:
                if sel!="thread" or not messagebox.askyesno("Slack 스레드 테스트",
                        f"{slack.channel}에 테스트 글 1개와 댓글 1개를 전송할까요?\n메일과 운영툴에는 접속하지 않습니다.",default="no"):
                    return
            elif not messagebox.askyesno("감시 설정 확인",watch_prompt(selected,sel,destination,sites),default="no"):
                return
        active = True
        state.set("Slack 체크 메시지 전송 중" if webhook_test else
                  "Slack 테스트 글과 댓글을 보내는 중" if thread_test else
                  f"PDF로 {scope} 조회 중 · 저장 및 전송 없음" if compare_only else
                  "PC에서 PDF 분석 중 · 저장 및 전송 없음" if file else
                  "연결 확인 중" if test else "준비 중 · 감시 중 표시 후 메일을 보내세요.")
        qa_field.configure(state="disabled")
        stop_button.configure(state="normal")
        rtc_toggle.configure(state="disabled")
        for ctrl in (*section_checks, *server_buttons, register, register1, register_asia, check, diagnose, trial, check_message, *widgets.values()):
            ctrl.configure(state="disabled")
        choose.configure(state="disabled")
        start.configure(state="disabled")
        preview.configure(state="disabled")
        compare.configure(state="disabled")
        stop.clear()
        def work():
            try:
                if webhook_test:
                    if not stop.is_set():
                        slack.send_check()
                        log("Slack 체크 메시지 전송 완료 · 수신처를 확인하세요.")
                    return
                if thread_test:
                    test_thread_delivery(slack,log,stop)
                    return
                if file and compare_only:
                    compare_pdf(Path(file),log,stop,local_ip,sites)
                    return
                if file:
                    log("미리보기에서는 운영툴을 변경하지 않습니다.")
                    path = Path(file)
                    log("파일 미리보기 · Slack 전송 없음\n" + format_note(path.read_bytes(),path.stem,path.name))
                    return
                if test:
                    log(process_selected("","check",log,stop,visible=visible,local_ip=local_ip,sites=sites))
                    return
                log("감시 설정 | "+{"off":"운영툴 끔","preview":scope+" 조회 전용 · 저장 없음",
                                   "apply":scope+" 자동 적용 · 실제 저장"}[selected]+" | "+destination)
                if stop.is_set():
                    return
                import pythoncom
                pythoncom.CoInitialize()
                try:
                    log("클래식 Outlook에 연결해 폴더를 찾고 있습니다.")
                    run(HOME,slack,next(iter(routes(sites))),log,stop,selected,local_ip=local_ip,sites=sites,sections=sections)
                finally:
                    pythoncom.CoUninitialize()
            except Exception as e:
                message = str(e) if isinstance(e,(Stop,ValueError,RuntimeError,DeliveryError,NetworkError)) else type(e).__name__
                for secret in (values["credential"],):
                    if secret:
                        message=message.replace(secret,"[숨김]")
                log("확인 필요 | "+message[:500])
            finally:
                log("종료")
                events.put(("done",""))
        threading.Thread(target=work,daemon=True).start()
    check.configure(command=lambda:launch(test=True))
    diagnose.configure(command=lambda:launch(test=True,visible=True))
    def choose_file(compare_only=False):
        file = filedialog.askopenfilename(filetypes=[("PDF","*.pdf")])
        if file:
            launch(file,compare_only=compare_only)
    start=ttk.Button(bar,text="Outlook 감시 시작",style="Primary.TButton",command=launch)
    stop_button=ttk.Button(bar,text="감시 중지",state="disabled",style="Stop.TButton",
                           command=lambda:(stop.set(),state.set("중지 요청 · 처리 종료 대기") if active else None))
    preview=ttk.Button(pdf,text="내 PC의 PDF만 미리보기",command=choose_file)
    compare=ttk.Button(pdf,text="PDF로 서버 조회 · 저장 없음",command=lambda:choose_file(True))
    even(pdf,[preview,compare])
    manual_window=None
    def direct():
        nonlocal manual_window
        if manual_window is not None and manual_window.winfo_exists():
            manual_window.lift()
            return
        manual_window=open_dialog(root,selected_sites(),bool(rtc.get()),log)
    ttk.Button(bar,text="버전 직접 설정",style="Action.TButton",command=direct).pack(side="left")
    start.pack(side="left",padx=8)
    stop_button.pack(side="left")
    ui.size_main(root)
    def close():
        if manual_window is not None and manual_window.winfo_exists():
            manual_window.lift()
            return
        stop.set()
        if active:
            state.set("중지 요청 · 현재 작업을 정리하고 있습니다.")
            root.after(300,close)
        else:
            clear_session()
            root.destroy()
    root.protocol("WM_DELETE_WINDOW",close)
    log("공개 데모 | 예제 PDF를 미리 볼 수 있습니다. 실제 계정이나 사내 자료를 입력하지 마세요.")
    poll()
    root.mainloop()


if __name__=="__main__":
    main()
