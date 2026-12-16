"""Only the selected QA web origin, login form and client Version screen are used."""
from urllib.parse import urlsplit
from sites import QA4, QA1, ASIA, Site, scope_of, FOLDER, client_label
import re
import threading
from dataclasses import dataclass, field
from qa4 import URL, CLIENTS, Tool, Stop, require, inputs, exact, one, wait

ORIGIN = URL.removesuffix("/Version")
HOST = urlsplit(URL).netloc
LANDING_PATH = "/account/overview"  # recognize only, never allow
TARGET = QA4.target
ENTRY = {"/", "/login", "/account/login", "/index", "/home", "/version"}


def same_site(url,site=QA4):
    try:
        parsed=urlsplit(url)
        return parsed.scheme=="https" and parsed.netloc==site.host
    except ValueError:
        return False


def is_login_landing(url,site=QA4):
    return same_site(url,site) and urlsplit(url).path.rstrip("/")==LANDING_PATH


def allowed_document(url,site=QA4):
    try:
        u = urlsplit(url)
        return (u.scheme == "https" and u.netloc == site.host and u.path.rstrip("/").lower() in
                (ENTRY | {""}) and not u.fragment)
    except ValueError:
        return False


def allowed_socket(url,site=QA4):
    u = urlsplit(url)
    return u.scheme == "wss" and u.netloc == site.host and u.path == "/_blazor"


def protect(ctx,info=None,site=QA4):
    require(isinstance(site,Site) and (info is None or info.site is site),"서버와 브라우저가 일치하지 않습니다.")
    def block(route):
        if info:
            info.blocked_request(route.request)
        route.abort()
    def network(route):
        req = route.request
        u = urlsplit(req.url)
        if u.scheme != "https" or u.netloc != site.host:
            return block(route)
        if req.is_navigation_request():
            if not allowed_document(req.url,site) or req.frame.parent_frame is not None:
                return block(route)
        elif req.method not in ("GET","HEAD") and not (
                u.path in ("/_blazor/negotiate","/_blazor") or u.path.lower() in ("/login","/account/login")):
            return block(route)
        route.continue_()

    ctx.route("**/*",network)
    # Limit connections to the selected Blazor WebSocket.
    ctx.route_web_socket(lambda url: not allowed_socket(url,site), lambda ws: ws.close())


# Accounts are scoped to one site. No implicit credential sharing or fallback.
_sessions={}
_blocked=set()


def clear_session(site=None):
    for item in Site if site is None else (site,):
        _sessions.pop(item,None)
        _blocked.add(item)


def _validate(username,password):
    require(bool(username.strip()), "아이디를 입력하세요.")
    require(bool(password), "비밀번호를 입력하세요.")
    require("\0" not in username and "\0" not in password, "입력값에 사용할 수 없는 문자가 있습니다.")
    return username.strip(), password


def _credential_failure(stage, exc,site=QA4):
    # Never include exception text, input data or object repr in diagnostics.
    code=getattr(exc,"winerror",None)
    if not isinstance(code,int) and exc.args and type(exc.args[0]) is int:
        code=exc.args[0]
    if not isinstance(code,int):
        return Stop(f"Windows 자격 증명 {stage} 실패 ({type(exc).__name__})")
    reason={5:"접근이 거부되었습니다.", 87:"Windows가 저장 형식을 거부했습니다.",
            1168:f"저장된 {site.name} 계정이 없습니다. ‘{site.name} 계정 등록’을 선택하세요.",
            1312:"Windows 로그인 세션에서 자격 증명 관리자를 사용할 수 없습니다.",
            2202:"Windows에서 계정 이름을 확인하지 못했습니다."}.get(code,"")
    return Stop(f"Windows 자격 증명 {stage} 실패 (Windows {code}) {reason}".strip())


def _read_saved(site=QA4):
    try:
        import win32cred
        rec=win32cred.CredRead(site.target,getattr(win32cred,"CRED_TYPE_GENERIC",1),0)
        raw=rec["CredentialBlob"]
        secret=raw if isinstance(raw,str) else bytes(raw).decode("utf-16-le")
        return _validate(rec["UserName"],secret)
    except Exception as exc:
        raise _credential_failure("읽기",exc,site) from None


def store_login(username,password,*,persist=True,site=QA4):
    require(isinstance(site,Site),"허용되지 않은 서버")
    clear_session(site)
    username,password=_validate(username,password)
    if not persist:
        _sessions[site]=(username,password)
        return
    try:
        import win32cred
        entry=dict(Type=getattr(win32cred,"CRED_TYPE_GENERIC",1), TargetName=site.target,
                   UserName=username, CredentialBlob=password.encode("utf-16-le"),
                   Persist=getattr(win32cred,"CRED_PERSIST_LOCAL_MACHINE",2))
        try:
            win32cred.CredWrite(entry,0)
        except TypeError:
            # Some wrappers require a Unicode value instead of a byte buffer.
            entry["CredentialBlob"]=password
            win32cred.CredWrite(entry,0)
    except Exception as exc:
        raise _credential_failure("저장",exc,site) from None
    require(_read_saved(site)==(username,password),
            "Windows에 저장한 값을 다시 확인할 수 없습니다. 이번 실행에서만 사용을 선택하세요.")
    _blocked.discard(site)


def login_data(site=QA4):
    require(isinstance(site,Site),"허용되지 않은 서버")
    if site in _sessions:
        return _sessions[site]
    require(site not in _blocked, f"{site.name} 계정을 다시 등록하세요. ‘이번 실행에서만 사용’을 선택할 수 있습니다.")
    return _read_saved(site)


LOCAL_IP_WARNING = re.compile(r"로컬\s*IP\s*를\s*찾을\s*수\s*없습니다", re.I)
IP_DENIED = re.compile(r"(?:허용되지\s*않은|접속이\s*제한된|차단된)\s*IP|IP.{0,12}접속이\s*제한", re.I)


def ip_notice(page):
    """Classify the two known states without logging network addresses or page text."""
    if page.get_by_text(LOCAL_IP_WARNING).filter(visible=True).count():
        return "missing"
    if page.get_by_text(IP_DENIED).filter(visible=True).count():
        return "denied"
    return ""


def launch_qa4(pw, *, visible=False, local_ip=False):
    # Each invocation creates a fresh, isolated browser. Only the selected site
    # is opened; no Chrome shortcuts, profiles, flags files or system policies are edited.
    args=["--disable-features=WebRtcHideLocalIpsWithMdns"] if local_ip else []
    return pw.chromium.launch(channel="chrome", headless=not visible, args=args)


class LoginFailed(Stop):
    pass


class ConnectionInfo:
    """No page text, user data, request bodies, raw errors or query strings are logged."""
    def __init__(self,log,local_ip=False,site=QA4):
        self.site=site
        self.log=log
        self.local_ip=local_ip
        self.phase="Chrome 연결"
        self.reset()

    def reset(self):
        self.http="-"
        self.neg="-"
        self.sock="미확인"
        self.blocked=0
        self.scripts=0
        self.problem=""
        self.errors=0
        self.submitting=None
        self.blocked_navigation=None
        self.block_description=""

    def step(self,phase):
        self.phase=phase
        self.log(f"{self.site.name} 진단 | "+phase)

    def response(self,response):
        u=urlsplit(response.url)
        if u.netloc!=self.site.host:
            return
        if response.request.resource_type=="document":
            self.http=str(response.status)
        elif u.path=="/_blazor/negotiate":
            self.neg=str(response.status)
        elif response.request.resource_type=="script" and response.status>=400:
            self.scripts+=1

    def blocked_request(self,req):
        self.blocked+=1
        local=same_site(req.url,self.site)
        kind=f"{self.site.name} 내부" if local else f"{self.site.name} 외부"
        nav=req.is_navigation_request()
        top=False
        if nav and self.submitting is not None:
            try:
                top=req.frame==self.submitting.main_frame
            except Exception:
                # Unidentified destinations cannot trigger recovery.
                self.blocked_navigation="unknown"
        if top:
            if self.blocked_navigation is not None:
                self.blocked_navigation="multiple"
            elif not local:
                self.blocked_navigation="outside"
            elif req.method=="GET" and req.resource_type=="document":
                self.blocked_navigation="landing" if is_login_landing(req.url,self.site) else "unexpected"
            else:
                self.blocked_navigation="nonget"
        request_type="화면 이동" if nav else "리소스"
        method=req.method if req.method in ("GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS") else "기타"
        if is_login_landing(req.url,self.site):
            kind=f"{self.site.name} 기본 이동 경로(사용자 정보)"
        self.block_description=f"{kind} · {request_type} · {method}"
        if top or self.blocked<=2:
            self.log(f"{self.site.name} 진단 | 요청 차단 · "+self.block_description)
        if req.resource_type=="script":
            self.scripts+=1

    def failure(self,req):
        if req.resource_type in ("document","script") or urlsplit(req.url).path=="/_blazor/negotiate":
            code=re.search(r"net::ERR_[A-Z_0-9]+",req.failure or "")
            self.problem=code[0] if code else "요청 실패"

    def websocket(self,ws):
        if allowed_socket(ws.url,self.site):
            self.sock="연결 시도"
            def received(_):
                self.sock="수신 확인"
                ws.remove_listener("framereceived",received)
            ws.on("framereceived",received)
            ws.on("socketerror",lambda *_:setattr(self,"sock","연결 오류"))

    def bind(self,page):
        page.on("response",self.response)
        page.on("requestfailed",self.failure)
        page.on("websocket",self.websocket)
        page.on("pageerror",lambda *_:setattr(self,"errors",self.errors+1))

    def report(self,page):
        path="허용 주소 외"
        counts=""
        try:
            if page.url.startswith("chrome-error:"):
                path="브라우저 오류 화면"
            elif same_site(page.url,self.site) and not allowed_document(page.url,self.site):
                path=f"{self.site.name} 내부 · 허용 경로 외"
            if allowed_document(page.url,self.site):
                path=urlsplit(page.url).path or "/"
                private=page.get_by_text(re.compile(r"Private\s*IP\s*:\s*[0-9a-fA-F:]",re.I)).filter(visible=True).count()
                counts=(" · Private IP 표시" if private else " · Private IP 표시 미확인")
                counts+=f" · 비밀번호 칸 {page.locator('input[type=password]:visible').count()} · Login {exact(page,'Login').count()}"
        except Exception:
            pass
        self.log(f"{self.site.name} 진단 | {self.phase} · 화면 {path}{counts}")
        self.log(f"{self.site.name} 진단 | HTTP {self.http} · 협상 {self.neg} · 소켓 {self.sock} · "
                 f"차단 요청 {self.blocked} · 스크립트 실패 {self.scripts} · 화면 오류 {self.errors} {self.problem}".strip())


def _login_button(page,site=QA4):
    # Only an unambiguous login control on the signed-out shell.
    candidates=page.locator('button:visible,[role=button]:visible,a[href]:visible,.dx-button:visible').filter(
        has_text=re.compile(r"^\s*Login\s*$"))
    if candidates.count()!=1:
        return None
    button=candidates.first
    href=button.evaluate("e=>e.closest('a[href]')?.href || ''")
    if href and (not allowed_document(href,site) or urlsplit(href).path.lower() not in ("/login","/account/login")):
        return None
    return button


def enter(page, credentials, *, start=None, info=None, stop=None,site=QA4):
    start=start or site.url
    def step(name):
        if info:
            info.step(name)
        if stop and stop.is_set():
            raise Stop("감시 중지 요청")
    require(start in (site.url,site.origin+"/"),f"{site.name} 접근 경로 오류")
    step("버전 화면 접속" if start==site.url else f"{site.name} 첫 화면 접속")
    response=page.goto(start,wait_until="domcontentloaded")
    if response and response.status>=400:
        raise LoginFailed(f"문서 응답 HTTP {response.status}")
    password = page.locator('input[type=password]:visible')

    def guard_ip():
        notice=ip_notice(page)
        if notice=="denied":
            raise Stop("운영툴에서 IP 접근을 제한했습니다. 계정 입력과 재시도를 중단합니다.")
        if notice=="missing":
            page.wait_for_timeout(800)
            if ip_notice(page)!="missing":
                return
            detail=("전용 Chrome의 WebRTC 옵션을 켠 상태에서도 운영툴이 로컬 IP를 찾지 못했습니다."
                    if info and info.local_ip else
                    "‘운영툴 전용 Chrome에서 WebRTC 로컬 IP 표시’에 체크한 뒤 목록 확인을 다시 실행하세요.")
            raise Stop(f"{site.name} 로컬 IP 확인 실패 · 로그인 및 저장 중단. "+detail)

    def ready():
        if stop and stop.is_set():
            raise Stop("감시 중지 요청")
        require(allowed_document(page.url,site),f"허용된 {site.name} 로그인 또는 Version 주소가 아닙니다.")
        guard_ip()
        if page.url.rstrip("/") == site.url and exact(page,"Add Version Row").count()==1:
            return "grid"
        if password.count()==1:
            return "login"
        if page.get_by_text(re.compile(r"Hello,")).filter(visible=True).count():
            return "signed"
        return None

    step("로그인 폼 또는 버전 목록 대기")
    state=None
    for i in range(80):
        state=ready()
        if state:
            break
        if i in (7,18) and urlsplit(page.url).path.rstrip("/").lower() not in ("/login","/account/login"):
            button=_login_button(page,site)
            if button is not None and not password.count():
                step("로그인 화면 열기")
                require(allowed_document(page.url,site),f"{site.name} 로그인 주소 불일치")
                button.click()
                break
        page.wait_for_timeout(150)
    if not state:
        try:
            state=wait(page,ready,"로그인 입력칸과 버전 목록 모두 미표시",12)
        except Stop as exc:
            if str(exc)!="로그인 입력칸과 버전 목록 모두 미표시" or not allowed_document(page.url,site) or (stop and stop.is_set()):
                raise
            raise LoginFailed(str(exc)) from None
    if state=="grid":
        return
    if state=="login":
        step("로그인 폼 확인")
        page.wait_for_timeout(450)
        state=ready()
        if state=="grid":
            return
        require(state=="login","로그인 화면이 변경되었습니다.")
        form=password.locator('xpath=ancestor::*[.//*[normalize-space(.)="Login"] and .//input[not(@type) or @type="text" or @type="email"]][1]')
        require(form.count()==1 and not form.evaluate("e=>['HTML','BODY'].includes(e.tagName)"),
                "로그인 양식을 하나로 특정하지 못했습니다.")
        user=one(form.locator('input:not([type]):visible,input[type=text]:visible,input[type=email]:visible'),"Username")
        buttons=form.locator("button:visible,[role=button]:visible,.dx-button:visible").filter(has_text=re.compile(r"^\s*Login\s*$"))
        button=buttons.first if buttons.count()==1 else one(exact(form,"Login"),"Login")
        guard_ip()
        account, secret = credentials()
        step("계정 입력")
        require(allowed_document(page.url,site),f"{site.name} 로그인 주소 불일치")
        user.fill(account)
        user.press("Tab")
        require(allowed_document(page.url,site),f"{site.name} 로그인 주소 불일치")
        password.fill(secret)
        password.press("Tab")
        page.wait_for_timeout(200)
        require(allowed_document(page.url,site),f"{site.name} 로그인 주소 불일치")
        require(user.input_value()==account and password.input_value()==secret,"입력값이 유지되지 않았습니다.")
        require(not button.evaluate("e=>e.closest('a[href]')!=null"),"로그인 요청 버튼 확인 필요")
        guard_ip()
        step("로그인 버튼 클릭")
        from playwright.sync_api import Error as BrowserError
        if info:
            info.submitting=page
        def signed_in():
            if stop and stop.is_set():
                raise Stop("감시 중지 요청")
            if info and info.blocked_navigation:
                return "blocked"
            if not allowed_document(page.url,site):
                if is_login_landing(page.url,site):
                    return "landing"
                if same_site(page.url,site):
                    raise Stop(f"{site.name} 내부의 예상하지 않은 화면 이동 · 저장 없음")
                raise Stop(f"로그인 후 {site.name} 허용 주소를 벗어났습니다.")
            guard_ip()
            if not password.count() and (exact(page,"Add Version Row").count() or
                    exact(page,"클라이언트 버전").count() or page.get_by_text(re.compile(r"Hello,")).filter(visible=True).count()):
                return "signed"
            return None

        try:
            button.click()
            step("로그인 요청 후 화면 전환 대기")
            state=wait(page,signed_in,"로그인 요청 후 성공 화면을 확인하지 못했습니다.",12)
        except BrowserError:
            if not (info and info.blocked_navigation):
                raise
            state="blocked"
        except Stop as exc:
            if str(exc)!="로그인 요청 후 성공 화면을 확인하지 못했습니다." or not allowed_document(page.url,site) or (stop and stop.is_set()):
                raise
            raise LoginFailed(str(exc)) from None
        finally:
            if info:
                info.submitting=None
        if (info and info.blocked_navigation) or state=="landing":
            blocked=info.blocked_navigation if info else None
            if blocked=="outside":
                raise Stop(f"로그인 후 {site.name} 외부 화면 이동 차단 · 재시도 및 저장 없음")
            if blocked not in (None,"landing"):
                raise Stop("로그인 후 확인되지 않은 화면 이동 차단 · 재시도 및 저장 없음")
            if blocked is None:
                require(is_login_landing(page.url,site),"예상하지 않은 주소 감지 · 중단")
            step("로그인 기본 경로 감지 · 사용자 정보 조작 없이 /Version 직접 조회")
            return return_to_version(page,info,stop,site)

    if not (page.url.rstrip("/")==site.url and exact(page,"Add Version Row").count()):
        step("클라이언트 버전 메뉴 진입")
        require(allowed_document(page.url,site),f"{site.name} 허용 주소를 벗어났습니다.")
        link=page.locator('a[href]:visible').filter(has_text="클라이언트 버전")
        if link.count()==1 and link.evaluate("a=>a.href")==site.url:
            link.click()
        else:
            page.goto(site.url, wait_until="domcontentloaded")
    step("로그인 후 버전 화면 확인")
    wait(page, lambda: page.url.rstrip("/")==site.url and exact(page,"Add Version Row").count()==1,
         "로그인 후 /Version 진입을 확인할 수 없습니다.",15)


def return_to_version(page,info,stop,site=QA4):
    """Only re-open the hard-coded URL. Never send a second login, replay a POST,
    follow a blocked target, or infer login success from a cookie or HTTP status."""
    from playwright.sync_api import Error as BrowserError
    try:
        page.wait_for_timeout(220)
        require(not stop or not stop.is_set(),"감시 중지 요청")
        # A blocked navigation may leave Chromium displaying its own error page.
        require(allowed_document(page.url,site) or is_login_landing(page.url,site) or page.url.startswith("chrome-error://chromewebdata/"),
                f"{site.name} 외부 화면 감지 · 버전 조회 중단")
        result=page.goto(site.url,wait_until="domcontentloaded")
        if result and result.status>=400:
            raise Stop(f"버전 화면 직접 조회 HTTP {result.status} · 저장 없음")
        def version_ready():
            require(not stop or not stop.is_set(),"감시 중지 요청")
            require(allowed_document(page.url,site),"직접 조회 후 허용 경로 외 이동 · 저장 없음")
            if ip_notice(page):
                raise Stop("버전 재조회 중 IP 관련 안내 표시 · 저장 없음")
            if page.locator('input[type=password]:visible').count():
                raise Stop("버전 직접 조회 시 로그인 화면으로 돌아왔습니다. 로그인 상태 확인 필요 · 저장 없음")
            return page.url.rstrip("/")==site.url and exact(page,"Add Version Row").count()==1
        wait(page,version_ready,"직접 조회한 /Version에서 버전 표를 확인할 수 없습니다. 저장 없음",15)
        if info:
            info.step(f"{site.name} /Version 도착 · 플랫폼 목록 검증")
    except BrowserError:
        raise Stop("로그인 후 /Version 직접 조회가 중단되었습니다. 재로그인 및 저장 없음") from None


def login(page, credentials, log, stop, info=None,site=QA4):
    from playwright.sync_api import Error as BrowserError
    diag=info or ConnectionInfo(lambda _:None,site=site)
    for attempt in (1,2):
        require(not stop.is_set(),"감시 중지 요청")
        diag.reset()
        try:
            return enter(page,credentials,start=site.url if attempt==1 else site.origin+"/",info=diag,stop=stop,site=site)
        except (LoginFailed,BrowserError) as exc:
            diag.report(page)
            if isinstance(exc,LoginFailed):
                detail=str(exc)
            else:
                code=re.search(r"net::ERR_[A-Z0-9_]+",str(exc))
                detail=code[0] if code else type(exc).__name__
            msg=f"{diag.phase} · {detail}"
            if attempt==2:
                raise Stop(f"{site.name} 2차 시도 중단 | "+msg) from None
            log(f"{site.name} 1차 실패 | {msg} · 3초 뒤 {site.name} 첫 화면으로 재시도")
            stop.wait(3)
        except Stop:
            diag.report(page)
            raise


@dataclass(frozen=True)
class ManualPreview:
    site: Site
    version: str
    plans: tuple = field(repr=False)
    text: str
    enabled: bool


def execute_page(page, version, mode, log, stop, credentials=None,info=None,site=QA4,expected=None):
    credentials=credentials or (lambda:login_data(site))
    require(info is None or info.site is site,"서버 진단 대상 불일치")
    require(mode in ("check","preview","apply","manual_preview","manual_save"),"알 수 없는 실행 방식")
    if mode=="manual_save":
        require(isinstance(expected, ManualPreview) and expected.site is site and expected.version==version
                and expected.enabled, "직접 설정 대상이 변경되었습니다. 다시 조회하세요.")
    tool=Tool(page,log,stop,site)
    def open_grid():
        tool.stage=f"{site.name} 로그인"
        login(page,credentials,log,stop,info,site)
        tool.stage="버전 목록 조회"
    tool.open_grid=open_grid
    try:
        if mode=="check":
            rows=tool.load()
            return f"[{site.display}] 로그인 및 버전 목록 조회 성공 · 저장 없음\n"+"\n".join(
                client_label(c)+" | "+", ".join(r["fields"][2] for r in rows if r["fields"][:2]==[site.project,c])
                for c in site.clients)
        v,patch,_=inputs(version,"")
        plans=tool.preview((v,patch,None))
        desc="\n".join(p.label() for p in plans)
        lower=any(not p.create and not p.repair and int(p.old)>int(p.patch) for p in plans)
        if mode=="manual_preview":
            allowed=not lower and any(p.action!="동일" for p in plans)
            status="낮은 패치 번호 · 변경 보류" if lower else ("변경 예정" if allowed else "변경사항 없음")
            text=f"[{site.display}] {status} · 저장 없음 | {version}\n"+desc
            return ManualPreview(site,version,tuple(plans),text,allowed)
        if mode=="manual_save":
            require(tuple(plans)==expected.plans, "조회 후 서버 값이 달라졌습니다. 저장하지 않았습니다. 다시 조회하세요.")
        if lower:
            return f"[{site.display}] 낮은 패치 번호 수신 · 전체 변경 보류 | {version}\n"+desc
        if all(p.action=="동일" for p in plans):
            return f"[{site.display}] 변경사항 없음 | {version}\n"+desc
        if mode=="preview":
            return f"[{site.display}] 조회 전용 · 저장 없음 | {version}\n"+desc
        tool.run(plans)
        desc="\n".join(p.label(restored=p.after.client in tool.restored) for p in plans)
        return f"[{site.display}] 버전 설정 완료 · 재조회 확인 | {version}\n"+desc
    except Exception as exc:
        why=str(exc) if isinstance(exc,Stop) else "화면 구성을 확인하세요. "+type(exc).__name__
        done=", ".join(tool.saved) or "없음"
        caution=("\n"+tool.last_check+" · 재조회 필요") if tool.pending else ""
        if tool.pending and "저장 후 재조회" not in tool.stage and tool.stage!="최종 Apply":
            tool.stage="저장 후 재조회 · "+tool.stage
        raise Stop(f"{tool.stage} | {why}\n저장 확인 플랫폼 | {done}"+caution) from None


# Both Outlook and manual jobs use the same lock. Never hold it while a
# user is reading the preview. Recheck all original values on manual save.
_portal_lock=threading.Lock()


def process(version,mode,log,stop,*,visible=False,local_ip=False,site=QA4,expected=None):
    require(isinstance(site,Site),"허용되지 않은 대상 서버입니다.")
    if not _portal_lock.acquire(blocking=False):
        log(f"[{site.display}] 다른 운영툴 작업 종료 대기")
        while not _portal_lock.acquire(timeout=0.2):
            require(not stop.is_set(),"작업 중지 요청")
    try:
        require(not stop.is_set(),"작업 중지 요청")
        return _process(version,mode,log,stop,visible=visible,local_ip=local_ip,site=site,expected=expected)
    finally:
        _portal_lock.release()


def _process(version,mode,log,stop,*,visible=False,local_ip=False,site=QA4,expected=None):
    require(not visible or mode=="check","브라우저 표시 진단은 목록 확인 전용입니다.")
    if site.host.endswith(".invalid"):
        raise Stop("데모 주소입니다. 네트워크 연결 없이 demo.py로 예시 결과를 확인하세요.")
    from playwright.sync_api import sync_playwright
    login_data(site)
    info=ConnectionInfo(log if mode=="check" else lambda _:None,local_ip=local_ip,site=site)
    log(f"{site.name} 전용 Chrome | WebRTC 로컬 IP 표시 옵션 "+("켬" if local_ip else "끔"))
    info.step("Chrome 실행 · "+("창 표시" if visible else "백그라운드"))
    with sync_playwright() as pw:
        try:
            browser=launch_qa4(pw,visible=visible,local_ip=local_ip)
        except Exception:
            raise Stop("Chrome 실행 실패 · 설치 상태와 사내 브라우저 정책을 확인하세요.") from None
        try:
            ctx=browser.new_context(viewport={"width":1920,"height":1080},locale="ko-KR",
                                    service_workers="block",accept_downloads=False)
            protect(ctx,info,site)
            page=ctx.new_page()
            page.on("popup",lambda popup:popup.close())
            if mode=="check":
                info.bind(page)
            try:
                result=execute_page(page,version,mode,log,stop,info=info,site=site,expected=expected)
                if mode=="check":
                    info.step("목록 확인 완료 · 저장 없음")
                    info.report(page)
                return result
            except Stop:
                if info and visible and not page.is_closed():
                    log("진단 창을 8초 후 닫습니다. 직접 입력하지 마세요.")
                    try:
                        page.wait_for_timeout(8000)
                    except Exception:
                        pass
                raise
        finally:
            browser.close()

class SelectedFailure(Stop):
    """Includes the result for each selected server, including any partial success."""


def process_selected(version,mode,log,stop,*,sites,visible=False,local_ip=False,operation=None):
    """Each selected site starts in a separate browser. Never reapply on a delivery failure."""
    scope_of(sites)
    require(mode=="check" or len({s.folder for s in sites})==1, "서로 다른 게임의 버전을 함께 적용할 수 없습니다.")
    operation=operation or process
    lines=[]
    failed=False
    for site in sites:
        if stop.is_set():
            lines.append(f"[{site.display}] 감시 중지 요청 · 미실행")
            failed=True
            continue
        log(f"[{site.display}] 버전 설정 작업 시작")
        try:
            result=operation(version,mode,log,stop,visible=visible,local_ip=local_ip,site=site)
        except Exception as exc:
            msg=str(exc) if isinstance(exc,Stop) else type(exc).__name__
            result=f"[{site.display}] 처리 중단 | {msg}"
            failed=True
        lines.append(result)
    text="\n\n".join(lines)
    if failed:
        raise SelectedFailure(text)
    return text
