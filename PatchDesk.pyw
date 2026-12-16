"""QA 2.2 — double-click this file on Windows."""
import sys
import queue
import threading
import tkinter as tk
from tkinter import messagebox,ttk
import bootstrap as boot
from ui_style import install_theme


def setup(needed):
    root=tk.Tk()
    root.title("QA 2.2 · 실행 준비")
    install_theme(root)
    frame=ttk.Frame(root,padding=20)
    frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="필요한 라이브러리를 준비하고 있습니다.",style="Heading.TLabel").pack(anchor="w")
    ttk.Label(frame,text="설치 대상   " + "   ·   ".join(spec.split(">")[0].split("=")[0] for spec in needed)).pack(anchor="w",pady=10)
    progress=ttk.Progressbar(frame,length=440,mode="indeterminate")
    progress.pack()
    progress.start()
    result=queue.Queue()
    def work():
        try:
            result.put(boot.install(needed))
        except Exception as exc:
            result.put(exc)
    root.protocol("WM_DELETE_WINDOW",lambda:None)
    def poll():
        if result.empty():
            root.after(150,poll)
        else:
            root.destroy()
    threading.Thread(target=work,daemon=True).start()
    root.after(150,poll)
    root.mainloop()
    res=result.get_nowait()
    if isinstance(res,Exception):
        raise res
    # Imports such as pythoncom must happen in the main thread.
    if str(res) in sys.path:
        sys.path.remove(str(res))
    boot.attach(res,True)


def main():
    if sys.platform!="win32" or sys.version_info<(3,10):
        raise boot.SetupError("Windows용 Python 3.10 이상이 필요합니다.")
    need=boot.prepare()
    if need:
        setup(need)
    boot.verify()
    import app
    app.main()


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        error=boot.safe_line(f"{type(exc).__name__} | {exc}")
        try:
            boot.log(error)
            info=f"\n\n설치 기록\n{boot.LOG}"
        except OSError:
            info=""
        print(error,file=sys.stderr) if sys.stderr else None
        messagebox.showerror("QA 2.2 실행 준비 오류",error+info)
        sys.exit(1)
