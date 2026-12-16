"""QA client version editor. Only the confirmed plan can reach the reason dialog."""
import json
import re
import time
import threading
from dataclasses import dataclass
from decimal import Decimal

from sites import QA4, ASIA, Site, project_for, client_label

URL, CLIENTS = QA4.url, QA4.clients
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"
EDIT = "Json View&Edit"
VIEW = "Json View"


class Stop(Exception):
    pass


def require(ok, message):
    if not ok:
        raise Stop(message)


def inputs(value, base):
    match = re.fullmatch(rf"({VERSION})_([0-9]+)", value.strip())
    require(match, "패치 버전을 1.10.3_5 형식으로 입력하세요.")
    version, patch = match.groups()
    base = base.strip()
    if base:
        require(re.fullmatch(VERSION, base), "기준 버전은 1.10.2 형식으로 입력하세요.")
        require(base != version, "기준 버전과 대상 버전이 같습니다.")
    return version, patch, base


def unique(pairs):
    obj = {}
    for key, val in pairs:
        require(key not in obj, "JSON에 중복된 키가 있습니다.")
        obj[key] = val
    return obj


def invalid(_):
    raise Stop("JSON에 잘못된 숫자가 있습니다.")


def decode(raw):
    try:
        return json.loads(raw, object_pairs_hook=unique, parse_float=Decimal, parse_constant=invalid)
    except (ValueError, TypeError):
        raise Stop("JSON 전체를 읽을 수 없습니다. 편집기 또는 Config 표시 방식을 확인하세요.") from None


def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(i, j) for i, j in zip(a, b))
    return a == b


def change(raw, patch):
    obj = decode(raw)
    require(isinstance(obj, dict), "Config가 JSON 객체가 아닙니다.")
    old = obj.get("patchVersion")
    require(type(old) in (str, int) and re.fullmatch("[0-9]+", str(old)), "patchVersion 형식을 확인하세요.")
    require(re.fullmatch("[0-9]+", patch), "패치 번호가 잘못되었습니다.")
    new = patch if type(old) is str else int(patch)
    # Replace a single scalar so all other text, including numeric precision, survives.
    changed, count = re.subn(r'("patchVersion"\s*:\s*)(?:"[0-9]+"|[0-9]+)(?=\s*[,}])',
                             lambda m: m[1] + json.dumps(new), raw)
    obj["patchVersion"] = new
    require(count == 1 and same(decode(changed), obj), "patchVersion 항목을 하나로 특정할 수 없습니다.")
    return str(old), changed


@dataclass(frozen=True)
class Entry:
    client: str
    version: str
    minimum: str
    receive: str
    asset: str
    config: str

    def matches(self, other):
        return (self.fields == other.fields and same(decode(self.config), decode(other.config)))

    @property
    def fields(self):
        return (project_for(self.client), self.client, self.version, self.minimum, self.receive, self.asset)


@dataclass(frozen=True)
class Plan:
    before: Entry
    after: Entry
    old: str
    patch: str
    repair: bool = False

    @property
    def create(self):
        return not self.repair and self.before.version != self.after.version

    @property
    def action(self):
        if self.repair:
            return "빈 JSON 복구"
        if self.create:
            return "신규"
        return "동일" if self.before.matches(self.after) else "수정"

    def label(self, *, restored=None):
        name = client_label(self.after.client)
        target = f"{self.after.version} patchVersion"
        # A new row has no previous patch number. Its source is only a template.
        if self.create:
            return f"{name} 신규 {target} {self.patch} 추가"
        if self.repair:
            if restored is False:  # The server populated it during the readback.
                return f"{name} 동일 {target} {self.patch}"
            return f"{name} 수정 {target} {self.patch} 빈 JSON 복구"
        if self.action=="동일":
            return f"{name} 동일 {target} {self.patch}"
        return f"{name} 수정 {target} {self.old} → {self.patch}"


def make_plan(entry, version, patch, *, repair=False):
    old, raw = change(entry.config, patch)
    create = version != entry.version
    after = Entry(entry.client, version, version if create else entry.minimum,
                  version if create else entry.receive, entry.asset, raw)
    require(not repair or create, "복구에는 직전 버전이 필요합니다.")
    return Plan(entry, after, old, patch, repair)


def vacant(raw):
    # Only an empty field or an explicit empty object can be an unfinished insert.
    # Malformed JSON, missing keys on a populated object and other values are never empty.
    return not raw.strip() or (raw.strip().startswith("{") and decode(raw)=={})


def one(loc, name):
    require(loc.count() == 1, f"{name} 항목을 하나로 특정하지 못했습니다.")
    return loc.first


def exact(root, text):
    return root.get_by_text(text, exact=True).filter(visible=True)


def boxes(cell):
    return cell.locator('input:visible:not([type="checkbox"]):not([type="hidden"])')


def cell_value(cell):
    box = boxes(cell)
    if box.count():
        return one(box, "입력칸").input_value().strip()
    return (cell.text_content() or "").strip()


def cells(row):
    return row.locator(":scope > td:visible")


def wait(page, fn, error, timeout=8):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        value = fn()
        if value:
            return value
        page.wait_for_timeout(120)
    raise Stop(error)


# Identify by the CONFIG column, not by row number. Read plain text and input values.
GRID = r"""(rows, asia) => rows.flatMap((row, n) => {
 const c = [...row.cells].filter(x => x.getClientRects().length);
 const t = x => (x.innerText || '').trim().replace(/\s+/g,' ');
 const i = c.findIndex(x => ['Json View','Json View&Edit'].includes(t(x)));
 if(i < 0) return [];
 // Relative to CONFIG, Asia has three additional, read-only-for-us columns.
 const pos=(asia ? [-9,-8,-7,-6,-5,-3] : [-6,-5,-4,-3,-2,-1]).map(k=>i+k);
 if(pos[0]<0) return [{n,i,fields:[]}];
 const value = x => {
   const input = x.querySelector('input:not([type=checkbox])');
   return input ? input.value.trim() : t(x);
 };
 const fields=pos.map(k=>value(c[k]));
 const extra=asia ? [i-4,i-2,i-1].map(k=>value(c[k])) : [];
 return [{n,i,pos,fields,extra,editing:t(c[i])==='Json View&Edit'}];
})"""


class Tool:
    blank_wait = 3
    readback_delays = (650, 1500, 3000)

    def __init__(self, page, log=print, stop=None, site=QA4):
        require(isinstance(site,Site),"허용되지 않은 서버입니다.")
        self.site=site
        self.stop=stop or threading.Event()
        self.saved=[]
        self.restored=[]
        self.last_check = ""
        self.open_grid=lambda:self.page.goto(self.site.url, wait_until="domcontentloaded")
        self.page = page
        self.log = log
        self.stage = "연결"
        self.pending = False
        page.set_default_timeout(4500)
        page.set_default_navigation_timeout(25000)

    def check(self):
        require(self.page.url.rstrip("/") == self.site.url, f"{self.site.name} /Version 화면이 아닙니다. 전용 Chrome에서 로그인 후 다시 조회하세요.")

    def click(self, item):
        self.check()
        require(not self.stop.is_set(), "감시 중지 요청으로 중단했습니다.")
        require(not item.evaluate("""e=>!!e.closest('[class*=trash],[class*=delete],[title=Delete],[aria-label=Delete]') || !!e.closest('a[href]:not([href=""]):not([href="#"])')"""), "허용하지 않은 버튼입니다.")
        item.click()

    @property
    def rows(self):
        return self.page.locator("tr:visible")

    def grid(self):
        data = self.rows.evaluate_all(GRID, self.site is ASIA)
        require(all(r["i"] >= 6 and len(r["fields"]) == 6 for r in data), "버전 표의 열 순서를 확인하세요.")
        return data

    def load(self):
        self.stage = "버전 목록 조회"
        require(not self.stop.is_set(), "감시 중지 요청")
        self.open_grid()
        self.check()
        wait(self.page, lambda: exact(self.page, "Add Version Row").count() == 1 and self.grid(),
             "버전 목록이 없습니다. 로그인과 페이지 로딩을 확인하세요.", 15)
        self.page.wait_for_timeout(400)
        self.check()
        data = self.grid()
        require(not any(r["editing"] for r in data), "열려 있는 편집 행이 있습니다.")
        require(not self.page.locator('.dx-header-filter:not(.dx-header-filter-empty):visible, '
                                      '.dx-pager .dx-page:nth-child(2):visible, '
                                      '.dx-virtual-row:visible, .dx-loadpanel-content:visible').count(),
                "필터, 페이지 분할 또는 로딩 상태를 확인하세요. 전체 목록이 필요합니다.")
        require(all(any(r["fields"][:2] == [self.site.project, c] for r in data) for c in self.site.clients),
                f"{self.site.name} 대상 클라이언트를 모두 찾지 못했습니다. 목록 필터와 열 구성을 확인하세요.")
        return data

    @staticmethod
    def find(data, client, version):
        matches = [r for r in data if r["fields"][:3] == [project_for(client), client, version]]
        require(len(matches) <= 1, f"{client} {version} 행이 중복됩니다.")
        return matches[0] if matches else None

    def editing(self):
        def get():
            edited = [r for r in self.grid() if r["editing"]]
            require(len(edited) <= 1, "편집 중인 행이 여러 개입니다.")
            return edited[0] if edited else None
        return wait(self.page, get, "Json View&Edit 행을 찾지 못했습니다.")

    def locate(self, record):
        row = self.rows.nth(record["n"])
        c = cells(row)
        i = record["i"]
        require(c.count() > i+1, "편집 버튼 열을 찾지 못했습니다.")
        return c, i

    def command(self, record, save=False):
        c, i = self.locate(record)
        self.check()
        actual = next((r for r in self.grid() if r["n"]==record["n"]),None)
        require(actual == record and actual["editing"] == save and actual["fields"][0]==self.site.project
                and actual["fields"][1] in self.site.clients, "행이 변경되어 중단했습니다.")
        area = c.nth(i+1)
        btn = self.command_button(area,save)
        require(btn.is_enabled(),"편집 또는 저장 버튼이 비활성 상태입니다.")
        require(next((r for r in self.grid() if r["n"]==record["n"]),None)==record,
                "버튼 확인 도중 대상 행이 달라졌습니다.")
        self.click(btn)

    def command_button(self, area, save):
        """Only the action cell of an already verified QA row is in scope."""
        name = "디스켓" if save else "연필"
        legacy = (".oi-save,.bi-floppy,.bi-save,.dx-icon-floppy,.fa-save,.fa-floppy-o,.fa-floppy-disk,.dx-icon-save,.glyphicon-floppy-disk,"
                  ".dx-link-save,[title='Save'],[aria-label='Save'],[data-icon='floppy-disk']"
                  if save else ".oi-pencil,.bi-pencil,.bi-pencil-fill,.fa-pen,.fa-pen-to-square,.fa-pencil,.fa-pencil-alt,.fa-edit,.dx-icon-edit,.dx-link-edit,"
                  ".glyphicon-pencil,[title='Edit'],[aria-label='Edit'],[data-icon='pencil']")
        forbidden = area.locator('[class*=trash i],[class*=delete i],[title*=delete i],[aria-label*=delete i],'
                                 '[title*=삭제],[aria-label*=삭제],[data-icon*=trash i]')
        require(not forbidden.count(), "편집 열에 삭제 버튼이 있습니다.")
        # Radzen uses a shared .rzi class. Only the ligature identifies the action.
        icons = area.locator(".rzi:visible")
        if not icons.count():
            item = area.locator(legacy).filter(visible=True)
            if item.count()!=1:
                self.log(f"버전 편집 열 | {name} 후보 {item.count()}개 · 버튼 {area.locator('button:visible').count()}개")
            return one(item,name)
        allowed = (r"save|floppy_disk|\ue161" if save
                   else r"edit|edit_square|mode_edit|edit_note|border_color|pencil|\ue3c9")
        pattern = re.compile(r"^\s*(?:"+allowed+r")\s*$",re.I)
        symbol = self.page.locator(".rzi:visible").filter(has_text=pattern)
        candidates = area.locator("button.rz-button:visible").filter(has=symbol)
        # Do not fall back to position, color or a shared icon-only class.
        labels = icons.evaluate_all(r"""xs=>xs.slice(0,6).map(x=>{
           const s=x.textContent.trim().toLowerCase();
           return /^[a-z_]{1,28}$/.test(s) ? s :
             /^[\ue000-\uf8ff]$/.test(s) ? 'U+'+s.charCodeAt(0).toString(16) : 'unknown';
        })""")
        if (candidates.count()!=1 or len(labels)!=icons.count()
                or any(re.search(r"delete|trash|remove|test",x) for x in labels)):
            self.log(f"버전 편집 열 | {name} 후보 {candidates.count()}개 · rzi " + " / ".join(labels))
            raise Stop(f"{name} 버튼을 하나로 특정하지 못했습니다.")
        btn=candidates.first
        require(btn.locator(".rzi:visible").count()==1
                and btn.evaluate(r"""e=>{
                   const txt=[e.title,e.getAttribute('aria-label'),e.getAttribute('data-icon'),e.textContent].join(' ');
                   return !/delete|trash|remove|cancel|close|test|삭제|취소|테스트/i.test(txt)
                      && !e.closest('a[href]') && !(e.form && e.type==='submit');
                }"""), f"{name} 버튼의 동작을 확인할 수 없습니다.")
        return btn

    def editor(self, record):
        self.stage = "Json View&Edit 열기"
        c, i = self.locate(record)
        self.click(one(exact(c.nth(i), EDIT), EDIT))
        p = self.page
        wait(p, lambda: exact(p, "Json Editor").count() and p.locator("textarea:visible").count(),
             "Json Editor의 입력칸을 찾지 못했습니다.")
        return self.current_editor()

    def current_editor(self):
        text = one(self.page.locator("textarea:visible"), "JSON")
        modal = text.locator('xpath=ancestor::*[.//*[normalize-space(.)="Apply"]][1]')
        require(modal.count() == 1 and not modal.evaluate("e=>['BODY','HTML'].includes(e.tagName)") and
                not exact(modal, "Add Version Row").count(), "JSON 창의 Apply 범위를 확인할 수 없습니다.")
        return text, modal

    def read(self, record, *, allow_blank=False):
        self.stage = "기존 행 확인"
        expected = record["fields"]
        require(expected[0] == self.site.project and expected[1] in self.site.clients, f"{self.site.name} 대상이 아닙니다.")
        self.command(record)
        edit = self.editing()
        fields = edit["fields"]
        require(fields[:5] == expected[:5], "편집 대상 또는 기존 버전이 달라졌습니다.")
        require(fields[5].startswith(("https://", "http://")) and not fields[5].endswith(("…","...")),
                "AssetBundle URL 전체를 읽을 수 없습니다.")
        c, i = self.locate(edit)
        self.command_button(c.nth(i+1),True)
        self.log(f"{fields[1]} 연필 · 디스켓 버튼 확인")
        text, _ = self.editor(edit)
        self.stage = f"{fields[1]} {fields[2]} JSON 읽기"
        deadline = time.monotonic() + (self.blank_wait if allow_blank else 8)
        while True:
            self.check()
            require(not self.stop.is_set(),"감시 중지 요청")
            raw=text.input_value().strip()
            if not vacant(raw) or time.monotonic() >= deadline:
                break
            self.page.wait_for_timeout(180)
        if vacant(raw):
            require(allow_blank, f"{fields[1]} {fields[2]} 원본 JSON이 비어 있습니다.")
            self.log(f"{fields[1]} {fields[2]} 행 확인 · JSON 공란")
        else:
            self.log(f"{fields[1]} {fields[2]} JSON 읽기 완료")
        return Entry(*fields[1:], raw)

    def preview(self, args):
        version, patch, base = args
        self.pending = False
        data = self.load()
        missing = [c for c in self.site.clients if not self.find(data, c, version)]
        if missing and base is not None:
            require(base, "신규 행이 필요합니다. 복사할 기준 버전을 입력하세요.  " + ", ".join(missing))
            for client in missing:
                require(self.find(data, client, base), f"{client} 기준 버전 {base}이 없습니다.")
        result = []
        for client in self.site.clients:
            self.log(f"{client} 설정 조회 중")
            source = base if client in missing else version
            if source is None:
                source = self.previous(data,client,version)
            row = self.find(data, client, source)
            require(row and (client not in missing or not self.find(data, client, version)), "조회 중 목록이 변경됐습니다.")
            entry = self.read(row, allow_blank=source==version)
            if vacant(entry.config):
                # A new mail can resume an incomplete insert without creating a duplicate.
                self.log(f"{client} {version} 빈 JSON 재확인 · 저장 없음")
                again = self.find(self.load(), client, version)
                require(again, "재조회 중 대상 행이 사라졌습니다.")
                check = self.read(again, allow_blank=True)
                require(check.fields==entry.fields, "재조회 중 대상 행의 값이 변경됐습니다.")
                entry = check
            if vacant(entry.config):
                data = self.load()
                prior = self.previous(data, client, version)
                source_entry = self.read(self.find(data, client, prior))
                plan = make_plan(source_entry, version, patch, repair=True)
                require(entry.fields==plan.after.fields,
                        f"{client} {version} 빈 JSON · 버전 3개 또는 AssetBundle URL이 신규 행 계획과 다릅니다.")
                self.log(f"{client} {version} 행 있음 · {prior} 기준으로 빈 JSON만 복구 예정")
            else:
                plan = make_plan(entry, version, patch)
            result.append(plan)
            if client!=self.site.clients[-1]:
                data = self.load()  # discard the unmodified editor without Apply
        return result

    @staticmethod
    def previous(data,client,version):
        key = lambda v:tuple(int(x) for x in v.split("."))
        choices=[r["fields"][2] for r in data if r["fields"][:2]==[project_for(client),client]
                 and re.fullmatch(VERSION,r["fields"][2]) and key(r["fields"][2])<key(version)]
        require(choices, f"{client} 이전 버전이 없습니다.")
        best=max(choices,key=key)
        require(sum(key(x)==key(best) for x in choices)==1, "이전 버전이 중복됩니다.")
        return best

    def create(self, plan):
        self.stage = "신규 행 입력"
        self.click(one(exact(self.page, "Add Version Row"), "Add Version Row"))
        row = self.editing()
        require(row["fields"][0] == self.site.project and not row["fields"][1], "신규 행의 프로젝트 또는 초기값을 확인하세요.")
        require(not any(row["extra"]), "신규 행의 Login Server 또는 Temp Value가 비어 있지 않습니다.")
        for offset, value in enumerate(plan.after.fields[1:], start=1):
            current = self.editing()
            require(current["pos"]==row["pos"] and current["fields"][:offset]==list(plan.after.fields[:offset])
                    and not any(current["extra"]), "신규 행 열 또는 입력 대상이 변경됐습니다.")
            c, i = self.locate(current)
            box = one(boxes(c.nth(current["pos"][offset])), f"신규 행 {offset}번째 입력칸")
            self.check()
            box.fill(value)
            box.press("Tab")
        row = self.editing()
        require(tuple(row["fields"]) == plan.after.fields and not any(row["extra"]), "신규 행 입력값이 계획과 다릅니다.")
        return self.editor(row)

    def validate(self, text, modal, after):
        self.stage = "JSON 유효성 검사"
        self.check()
        text.fill(after.config)
        text.press("Tab")
        self.page.wait_for_timeout(200)
        require(same(decode(text.input_value()), decode(after.config)), "입력된 JSON이 계획과 다릅니다.")
        button = one(modal.get_by_text(re.compile(r"^유효성\s*체크$")).filter(visible=True), "유효성 체크")
        self.click(button)
        apply = one(exact(modal, "Apply"), "JSON Apply")
        wait(self.page, lambda: apply.is_enabled() and apply.evaluate(
             """e=>!e.closest('[disabled],.disabled,.dx-state-disabled,[aria-disabled=true]')"""),
             "유효성 검사 후 Apply가 활성화되지 않았습니다.")
        require(same(decode(text.input_value()), decode(after.config)), "검사 후 JSON이 바뀌었습니다.")
        self.click(apply)
        text.wait_for(state="hidden")
        edit = self.editing()
        require(tuple(edit["fields"]) == after.fields, "디스켓 저장 전 행의 값이 달라졌습니다.")
        self.stage = "디스켓 선택"
        self.command(edit, True)

    def verify_comparison(self, dialog, plan):
        # Read one coherent snapshot. The first columns may contain Radzen
        # expanders. Locate each label by name, never by the row's right edge.
        rows = dialog.locator("tr:visible").evaluate_all("""rows=>rows.flatMap(row=>{
          if(row.closest("thead,.dx-datagrid-headers") || row.matches(".dx-header-row,.dx-filter-row"))return [];
          const cells=[...row.cells].filter(c=>c.getClientRects().length && getComputedStyle(c).visibility!=="hidden");
          if(!cells.length || !cells.some(c=>c.tagName==="TD"))return [];
          return [cells.map(c=>{
            const inputs=[...c.querySelectorAll('input:not([type=checkbox]):not([type=hidden]),textarea')]
                           .filter(x=>x.getClientRects().length);
            if(inputs.length>1)return null;
            return (inputs.length ? inputs[0].value : c.textContent||'').trim();
          })];
        })""")
        names=("CProjectName","CClientType","CVersion","CMinVersion","CReceiveVersion","CAssetBundleUrl","Config")
        def matches(name, value, target):
            return same(decode(value),decode(target)) if name=="Config" else value==target

        counts=set()
        for i, name in enumerate(names):
            hits=[(row, pos) for row in rows for pos, value in enumerate(row) if value==name]
            require(len(hits)==1, f"{name} 비교 항목 {len(hits)}개 · 저장 중단")
            row, pos=hits[0]
            values=row[pos+1:]
            n=len(values)
            require((n==2 or (plan.create and n==1)) and None not in values,
                    f"{name} 비교 열 확인 실패 · 전체 {len(row)}열, 항목 뒤 {n}열")
            counts.add(n)
            expected = plan.after.config if name=="Config" else plan.after.fields[i]
            require(matches(name,values[-1],expected), f"{name} 변경값이 계획과 다릅니다.")
            if not plan.create:
                if plan.repair and name=="Config":
                    require(vacant(values[0]), "복구 직전 원본 Config가 비어 있지 않습니다.")
                else:
                    original = plan.after if plan.repair else plan.before
                    prior = original.config if name=="Config" else original.fields[i]
                    require(matches(name,values[0],prior), f"{name} 원본이 달라졌습니다.")
        if plan.create and self.site is ASIA:
            for name in ("CLoginServerUrl","CTempValue1","CTempValue2"):
                values=[row[pos+1:] for row in rows for pos,value in enumerate(row) if value==name]
                if values:
                    require(len(values)==1 and len(values[0]) in (1,2) and values[0][-1]=="",
                            f"{name} 신규값이 비어 있지 않아 중단했습니다.")
        if not plan.create:
            for name in ("CLoginServerUrl","CAuth","CMovie","CTempValue1","CTempValue2","CIdx"):
                hits=[row[pos+1:] for row in rows for pos,value in enumerate(row) if value==name]
                if hits:
                    require(len(hits)==1 and len(hits[0])==2 and hits[0][0]==hits[0][1]
                            and None not in hits[0], f"{name} 원본과 변경값 확인 실패")
            for row in rows:
                if len(row)>=3 and row[-3]!="Config":
                    require(None not in row[-2:] and row[-2]==row[-1],
                            "Config 이외의 열도 변경되어 저장하지 않았습니다.")
        return " / ".join("항목·신규값" if n==1 else "항목·기존값·변경값" for n in sorted(counts))

    def reason(self, plan):
        self.stage = "변경 비교 및 사유 확인"
        p = self.page
        label = wait(p, lambda: exact(p, "Edit Reason & Apply").first if exact(p, "Edit Reason & Apply").count() == 1 else None,
                     "Edit Reason & Apply 창을 찾지 못했습니다.")
        area = label.locator('xpath=ancestor::*[.//*[normalize-space(.)="Apply"] and .//input][1]')
        require(area.count() == 1 and not exact(area, "Add Version Row").count(), "사유 입력 영역을 구분하지 못했습니다.")
        dialog = area.locator('xpath=ancestor-or-self::*[.//tr/*[self::td or self::th][normalize-space(.)="CClientType"]][1]')
        wait(p, lambda: dialog.count()==1 and exact(dialog, "Config").count(),
             "변경 비교 표를 확인할 수 없습니다.")
        require(not exact(dialog, "Add Version Row").count(), "변경 비교 창의 범위를 확인할 수 없습니다.")
        layout = self.verify_comparison(dialog, plan)
        self.log(f"{plan.after.client} {plan.action} 비교 확인 · {layout} · 버전 3개 및 Config 일치")
        require(area.evaluate("""el=>[...el.querySelectorAll('input,select,[role=combobox],.dx-dropdowneditor,.rz-dropdown-label')]
          .some(x=>x.getClientRects().length && (x.selectedOptions?.[0]?.textContent ?? x.value ?? x.innerText ?? '').trim()==='TEST')
          || el.innerText.split(/\\n/).some(s=>s.trim()==='TEST')"""), "사유 분류가 TEST인지 확인하세요.")
        field = one(area.locator('input:visible:not([readonly]):not([disabled]):not([role=combobox])'
                                 ':not([aria-haspopup]):not([type=hidden]):not([type=button])'
                                 ':not(.dx-dropdowneditor input):not(.rz-dropdown input):not(.rz-select input)'), "사유")
        require(not field.input_value().strip(), "사유 입력칸이 비어 있지 않습니다.")
        self.check()
        field.fill("QA")
        field.press("Tab")
        require(field.input_value() == "QA", "QA 사유 확인 실패")
        self.check()
        require(self.verify_comparison(dialog, plan)==layout, "최종 확인 중 비교 표 변경 감지")
        self.stage = "최종 Apply"
        apply = one(exact(area, "Apply"), "사유 Apply")
        self.last_check = f"{plan.after.client} {plan.after.version} 최종 Apply 결과 미확인"
        self.pending = True
        self.click(apply)
        label.wait_for(state="hidden", timeout=12000)

    def verify_saved(self, plan):
        """Retry reads only. An absent row or nonempty mismatch never triggers another insert."""
        a=plan.after
        key=f"{a.client} {a.version}"
        for attempt, delay in enumerate(self.readback_delays,1):
            require(not self.stop.is_set(),"감시 중지 요청")
            self.page.wait_for_timeout(delay)
            row=self.find(self.load(),a.client,a.version)
            self.stage=f"{key} 저장 후 재조회"
            if not row:
                self.last_check=f"{key} 행 미표시"
            else:
                self.last_check=f"{key} 행 확인 · JSON 검증 대기"
                current=self.read(row,allow_blank=True)
                self.stage=f"{key} 저장 후 재조회"
                require(current.fields==a.fields,f"{key} 저장 결과의 버전 또는 URL이 계획과 다릅니다.")
                if not vacant(current.config):
                    require(current.matches(a), "저장 결과가 일치하지 않습니다. 직접 재조회하세요.")
                    return True
                self.last_check=f"{key} 행 확인 · JSON 공란"
            self.log(f"{self.last_check} · 재조회 {attempt}/{len(self.readback_delays)}")
            if attempt==len(self.readback_delays):
                require(row, f"{key} 저장 결과에 행이 없습니다. 중복 추가를 막기 위해 중단했습니다.")
                require(plan.create, f"{key} 저장 결과의 JSON이 비어 있습니다. 추가 저장 중단")
                return False

    def fill_empty(self, plan):
        """A single UPDATE of a confirmed blank row. Never repeat Add Version Row."""
        a=plan.after
        require(plan.repair and a.client in self.site.clients and plan.before.client==a.client,
                "빈 JSON 복구 대상 오류")
        self.stage=f"{a.client} {a.version} 빈 JSON 복구"
        self.log(self.stage+" · 직전 행 및 대상 재확인")
        data=self.load()
        require(self.previous(data,a.client,a.version)==plan.before.version, "직전 버전 변경으로 복구 중단")
        src=self.find(data,a.client,plan.before.version)
        require(src and self.read(src).matches(plan.before), "직전 버전 원본이 변경되어 복구 중단")
        data=self.load()
        require(self.previous(data,a.client,a.version)==plan.before.version, "복구 전 직전 버전 변경 감지")
        row=self.find(data,a.client,a.version)
        require(row, "복구 대상 행이 없어 중단했습니다.")
        current=self.read(row,allow_blank=True)
        require(current.fields==a.fields, "빈 JSON 복구 대상의 버전 또는 URL이 변경됐습니다.")
        if not vacant(current.config):
            require(current.matches(a), "비어 있지 않은 JSON이 확인되어 덮어쓰지 않습니다.")
            self.log(f"{a.client} JSON 지연 반영 확인 · 추가 저장 생략")
            return False
        text,modal=self.current_editor()
        require(vacant(text.input_value()), "복구 전 JSON에 값이 입력되어 중단했습니다.")
        self.validate(text,modal,a)
        self.reason(plan)
        return True

    def run(self, plans):
        require(tuple(x.after.client for x in plans) == self.site.clients, "대상 목록이 올바르지 않습니다.")
        require(len({(p.after.version,p.patch) for p in plans})==1,"플랫폼별 대상 버전이 다릅니다.")
        for item in plans:
            require(item.before.client==item.after.client and re.fullmatch(VERSION,item.after.version)
                    and make_plan(item.before,item.after.version,item.patch,repair=item.repair)==item,
                    "원본 변경 범위에 허용되지 않은 값이 있습니다.")
            require(item.create or item.repair or int(item.old)<=int(item.patch),"패치 번호 하향 차단")
        for item in plans:
            a = item.after
            if item.action == "동일":
                self.log(f"{a.client} 동일하여 건너뜀")
                continue
            self.log(f"{a.client} {item.action} 전 재확인")
            repaired = False
            if item.repair:
                submitted = self.fill_empty(item)
                repaired = submitted
            else:
                data = self.load()
                target = self.find(data, a.client, a.version)
                if item.create:
                    require(not target, "대상 버전이 이미 생겼습니다. 다시 조회하세요.")
                src = self.find(data, a.client, item.before.version)
                require(src and self.read(src).matches(item.before), "미리보기 이후 원본이 변경됐습니다.")
                if item.create:
                    data = self.load()
                    require(not self.find(data, a.client, a.version), "신규 대상이 이미 있습니다.")
                    require(self.previous(data,a.client,a.version)==item.before.version,
                            "복사할 직전 버전이 변경되었습니다.")
                    text, modal = self.create(item)
                else:
                    text, modal = self.current_editor()
                self.validate(text, modal, a)
                self.reason(item)
                submitted = True
            if submitted and not self.verify_saved(item):
                self.pending = False
                self.last_check = ""
                repair = make_plan(item.before, a.version, item.patch, repair=True)
                if self.fill_empty(repair):
                    self.verify_saved(repair)
                    repaired = True
            if repaired:
                self.restored.append(a.client)
                self.log(f"{a.client} {a.version} 빈 JSON 복구 및 재조회 완료")
            self.last_check = ""
            self.pending = False
            self.saved.append(a.client)
            self.log(f"{a.client} 저장 및 재조회 완료")
