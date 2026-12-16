"""Use existing packages, then install only missing dependencies into a per-user directory."""
import importlib
import importlib.util
import os
import re
import shutil
import site
import struct
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from importlib.metadata import version, PackageNotFoundError

BASE = Path(os.environ.get("LOCALAPPDATA") or Path.home())
HOME = BASE / "PatchDeskDemo"
LOG = HOME / "setup.log"
TAG = sys.implementation.cache_tag
OLD = BASE / "PatchDeskLegacy" / ("packages-" + TAG + "-classic1")
PACKAGES = HOME / f"packages-{TAG}-{struct.calcsize('P')*8}bit-02"
REQUIREMENTS = {
    "pywin32>=306,<400": ("pythoncom", "win32com", "pywintypes"),
    "pdfplumber==0.11.9": ("pdfplumber",),
    "playwright>=1.51,<2": ("playwright",),
}


class SetupError(RuntimeError):
    pass


def safe_line(value):
    text = re.sub(r"(?i)\b(?:https?|ftp|file)://\S+", "[URL]", str(value))
    text = re.sub(r"(?i)(?:password|token|authorization|proxy|api[_-]?key)\s*[:=]\s*\S+", "[hidden]", text)
    text = re.sub(r"(?i)([a-z]:\\users\\)[^\\\s]+", r"\1[user]", text)
    return text.strip()[:500]


def log(msg):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(datetime.now().strftime("%H:%M:%S") + " | " + safe_line(msg) + "\n")


def attach(folder, prefer=False):
    """Process pywin32.pth and DLL setup only for the matching Python build."""
    if not folder.is_dir() or str(folder) in sys.path:
        return
    existing = set(sys.path)
    site.addsitedir(str(folder))
    if prefer:
        extra = [x for x in sys.path if x not in existing]
        sys.path[:] = sys.path[:1] + extra + [x for x in sys.path[1:] if x in existing]
    importlib.invalidate_caches()


def missing():
    need=[]
    for spec, names in REQUIREMENTS.items():
        if any(importlib.util.find_spec(name) is None for name in names):
            need.append(spec)
        elif names == ("playwright",):
            try:
                parts = tuple(int(x) for x in version("playwright").split(".")[:2])
                if not (1,51) <= parts < (2,0):
                    need.append(spec)
            except (ValueError,PackageNotFoundError):
                need.append(spec)
    return need


def prepare():
    HOME.mkdir(parents=True,exist_ok=True)
    LOG.write_text("",encoding="utf-8")
    log(f"Windows QA 2.2 | Python {sys.version.split()[0]} | {struct.calcsize('P')*8}bit")
    attach(PACKAGES,True)
    if OLD.is_dir() and any(r.startswith(("pywin32","pdfplumber")) for r in missing()):
        log("기존 Outlook 감시 프로그램의 패키지 경로 사용")
        attach(OLD)
    return missing()


def python_exe():
    src=Path(sys.executable)
    if src.name.lower()=="pythonw.exe" and src.with_name("python.exe").is_file():
        return src.with_name("python.exe")
    return src


def pip_command():
    exe=str(python_exe())
    if importlib.util.find_spec("pip") is not None:
        return [exe,"-m","pip"]
    # Execute the pip wheel supplied by this Python installation without installing
    # pip globally or modifying the system Python.
    import sysconfig
    folder=Path(sysconfig.get_path("stdlib"))/"ensurepip"/"_bundled"
    wheels=sorted(folder.glob("pip-*.whl"))
    if not wheels:
        raise SetupError("이 Python에서 pip를 찾지 못했습니다. 실행한 Python의 pip 구성 요소를 확인하세요.")
    return [exe,"-c","import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('pip',run_name='__main__')",str(wheels[-1])]


def explain(output):
    lower=output.lower()
    for keys,msg in [
        (("no module named pip",),"현재 Python에 pip가 없습니다."),
        (("certificate_verify_failed","sslerror"),"패키지 저장소의 인증서 검증에 실패했습니다."),
        (("proxyerror","connectionerror","getaddrinfo failed","connection refused","timed out"),"패키지 저장소에 연결할 수 없습니다. 네트워크 또는 프록시 설정을 확인하세요."),
        (("permission denied","access is denied","winerror 5"),"패키지 폴더에 대한 접근이 거부됐습니다."),
        (("no matching distribution","could not find a version"),"현재 Python과 호환되는 패키지를 저장소에서 찾지 못했습니다."),
    ]:
        if any(k in lower for k in keys):
            return msg
    return "필요한 라이브러리를 설치하지 못했습니다."


def install(need):
    if not need:
        return None
    if any(spec not in REQUIREMENTS for spec in need):
        raise SetupError("설치할 라이브러리 목록이 잘못되었습니다.")
    log("설치 대상 | " + ", ".join(need))
    if PACKAGES.exists():
        # Do not delete or alter a prior installation. Build a complete replacement
        # in its own directory only if the previous set is incomplete.
        need=list(REQUIREMENTS)
    stage=Path(tempfile.mkdtemp(prefix="pending-",dir=HOME))
    try:
        env=os.environ.copy()
        env.update(PYTHONIOENCODING="utf-8", PIP_USER="0")
        args=pip_command()+["--disable-pip-version-check","--no-input","install",
                            "--target",str(stage),"--only-binary=:all:","--retries","2",*need]
        proc=subprocess.run(args, stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT,timeout=300,env=env,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if proc.returncode:
            out=proc.stdout.decode("utf-8","replace")
            log("pip 종료 코드 "+str(proc.returncode))
            for line in out.splitlines()[-15:]:
                log(line)
            raise SetupError(explain(out))
        old=None
        if PACKAGES.exists():
            old=HOME/("previous-"+stage.name)
            PACKAGES.rename(old)
        try:
            stage.rename(PACKAGES)
        except OSError:
            if old:
                old.rename(PACKAGES)
            raise
        log("전용 폴더에 패키지 설치 완료")
        return PACKAGES
    except subprocess.TimeoutExpired:
        raise SetupError("패키지 설치가 5분 내에 끝나지 않았습니다.") from None
    finally:
        if stage.exists():
            shutil.rmtree(stage,ignore_errors=True)


def verify():
    importlib.invalidate_caches()
    import pythoncom, win32com.client, pdfplumber
    from playwright.sync_api import sync_playwright
    if missing():
        raise SetupError("필수 패키지 버전 확인에 실패했습니다.")
    log("실행 준비 완료")
