"""Direct version entry, independent of mail, PDF parsing and Slack."""
import queue
import re
import threading
import tkinter as tk
from tkinter import ttk
from sites import QA1,QA4,ASIA
from qa4 import Stop, require, VERSION
from portal import process, ManualPreview

TARGETS={s.display:s for s in (QA1,QA4,ASIA)}


def direct_input(server, version, patch):
    require(server in TARGETS, "대상 서버 한 곳을 선택하세요.")
    version=version.strip()
    patch=patch.strip()
    require(len(version)<=40 and re.fullmatch(VERSION,version), "클라이언트 버전은 1.10.1 형식으로 입력하세요.")
    if patch==version:
        patch="0"
    if patch.startswith(version+"_"):
        patch=patch[len(version)+1:]
    require(re.fullmatch("[0-9]{1,12}",patch), "CDN 패치 번호를 입력하세요. 예시  5  또는  "+version+"_5")
    return TARGETS[server], version+"_"+str(int(patch))


def run_direct(target, log, cancel, local_ip, preview=None):
    site,version=direct_input(*target)
    require(not cancel.is_set(),"직접 설정 중지 요청")
    if preview is not None:
        require(isinstance(preview,ManualPreview) and preview.enabled and preview.site is site
                and preview.version==version,"입력값이 바뀌었습니다. 다시 조회하세요.")
    return process(version,"manual_preview" if preview is None else "manual_save",log,cancel,
                   site=site,local_ip=local_ip,expected=preview)


def open_dialog(root, selected, local_ip, log):
    win=tk.Toplevel(root)
    win.title("Patch Desk  |  버전 직접 설정")
    win.transient(root)
    win.resizable(False,False)
    win.grab_set()
    frame=ttk.Frame(win,padding=22)
    frame.pack(fill="both",expand=True)
    for col in range(2):
        frame.columnconfigure(col,weight=1,uniform="inputs")
    ttk.Label(frame,text="버전 직접 설정",style="Dialog.TLabel").grid(row=0,columnspan=2,sticky="w")
    ttk.Label(frame,text="메일 감시와 별개로 선택한 서버 한 곳에만 저장합니다. Slack 알림은 보내지 않습니다.",
              style="Sub.TLabel").grid(row=1,columnspan=2,sticky="w",pady=(5,16))
    server=tk.StringVar(value=selected[0].display if len(selected)==1 else "")
    version=tk.StringVar()
    patch=tk.StringVar()
    hint=tk.StringVar()
    note=tk.StringVar()
    refs=(server,version,patch)
    picker=ttk.Frame(frame)
    picker.grid(row=2,columnspan=2,sticky="ew")
    buttons=[]
    for j,name in enumerate(TARGETS):
        picker.columnconfigure(j,weight=1,uniform="sites")
        b=ttk.Radiobutton(picker,text=name,variable=server,value=name,style="Site.TRadiobutton")
        b.grid(row=0,column=j,sticky="ew",padx=(4 if j else 0,4 if j<2 else 0))
        buttons.append(b)
    ttk.Label(frame,textvariable=hint,style="Hint.TLabel",justify="left").grid(row=3,columnspan=2,sticky="w",pady=(8,14))
    inputs=[]
    for j,label in enumerate(("클라이언트 버전","CDN 패치 번호")):
        pad=(0,6) if not j else (6,0)
        ttk.Label(frame,text=label).grid(row=4,column=j,sticky="w",padx=pad)
        box=ttk.Entry(frame,textvariable=refs[j+1],width=22)
        box.grid(row=5,column=j,padx=pad,pady=5,sticky="ew")
        inputs.append(box)
    ttk.Label(frame,text="예시    1.10.1   /   5 또는 1.10.1_5     ·     첫 빌드는 0을 입력하세요.",
              style="Sub.TLabel").grid(row=6,columnspan=2,sticky="w",pady=(0,12))
    ttk.Label(frame,textvariable=note,style="Note.TLabel",justify="left",anchor="nw",
              width=74,wraplength=610).grid(row=7,columnspan=2,sticky="nsew")
    actions=ttk.Frame(frame)
    actions.grid(row=8,columnspan=2,sticky="ew",pady=(14,0))
    cancel=threading.Event()
    results=queue.Queue()
    reviewed=None
    busy=False
    def snapshot():
        return tuple(v.get() for v in refs)
    def changed(*args):
        nonlocal reviewed
        reviewed=None
        site=TARGETS.get(server.get())
        hint.set(site.url+"\n"+site.project+"   ·   "+" / ".join(site.clients) if site else "저장할 서버 한 곳을 선택하세요.\n")
        note.set("‘변경 내역 조회’를 누르면 현재 설정과 저장 예정 값이 표시됩니다.\n\n\n")
        save.configure(state="disabled",text="실제 저장")
    def finish():
        nonlocal busy,reviewed
        try:
            outcome=results.get_nowait()
        except queue.Empty:
            win.after(100,finish)
            return
        busy=False
        for box in (*buttons,*inputs):
            box.configure(state="normal")
        lookup.configure(state="normal")
        close_btn.configure(state="normal",text="닫기")
        reviewed=outcome if isinstance(outcome,ManualPreview) else None
        text=reviewed.text if reviewed else outcome
        note.set(text)
        log("직접 설정 | "+text)
        if reviewed and reviewed.enabled:
            save.configure(text=reviewed.site.display+" 실제 저장",state="normal")
    def launch(write=False):
        nonlocal busy,reviewed
        if busy:
            return
        args=snapshot()
        try:
            site,value=direct_input(*args)
        except Stop as exc:
            note.set(str(exc))
            return
        plan=reviewed if write else None
        if write and (not plan or not plan.enabled):
            note.set("먼저 변경 내역을 조회하세요.")
            return
        reviewed=None
        busy=True
        cancel.clear()
        for box in (*buttons,*inputs,lookup,save):
            box.configure(state="disabled")
        close_btn.configure(text="작업 중지")
        progress=site.display+"  "+value+("  원본 재확인 및 저장 중" if write else "  조회 중 · 저장 없음")
        note.set(progress+"\n진행 내역은 메인 창에서 확인할 수 있습니다.\n\n")
        log("직접 설정 | "+progress)
        def worker():
            try:
                result=run_direct(args,lambda line:log("직접 설정 | "+line),cancel,local_ip,plan)
            except Exception as exc:
                result="직접 설정 중단 | "+(str(exc) if isinstance(exc,Stop) else type(exc).__name__)
            results.put(result)
        threading.Thread(target=worker,daemon=True).start()
        win.after(100,finish)
    def close():
        if busy:
            cancel.set()
            note.set("중지 요청을 전달했습니다. 이미 저장한 값은 유지됩니다.\n결과 확인 중입니다.")
            close_btn.configure(state="disabled")
            return
        win.destroy()
    lookup=ttk.Button(actions,text="변경 내역 조회",style="Primary.TButton",command=launch)
    lookup.pack(side="left")
    save=ttk.Button(actions,text="실제 저장",style="Save.TButton",command=lambda:launch(True),state="disabled")
    save.pack(side="left",padx=10)
    close_btn=ttk.Button(actions,text="닫기",command=close)
    close_btn.pack(side="right")
    win.protocol("WM_DELETE_WINDOW",close)
    for var in refs:
        var.trace_add("write",changed)
    changed()
    (inputs[0] if server.get() else buttons[0]).focus_set()
    return win
