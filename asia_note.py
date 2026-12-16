"""First-sheet reader for the separate Example ASIA export."""
import io
import re
from datetime import datetime
import pdfplumber
from patchnote import NoteError, compact, none_value, one, DATE, MAIL_DATE, REV, KIND, CLIENT_VALUE

ASIA_TAG = re.compile(r"(?<![A-Za-z])ASIA(?![A-Za-z])",re.I)


def first_table(data):
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        table = pdf.pages[0].extract_table() if pdf.pages else None
    if not table:
        raise NoteError("ASIA PDF 첫 장에서 표를 찾지 못했습니다.")
    return split_table(table)


def split_table(table):
    # DEV exports can put an empty header cell before 내용. Its column
    # still contains the body values, including the complete version cell.
    for n,row in enumerate(table):
        cols=[compact(cell) for cell in row]
        for i in range(len(cols)-3):
            if cols[i] not in ("구분","작업구분") or cols[i+1:i+3]!=["작성여부","항목"]:
                continue
            if [v for v in cols[i+3:] if v]==["내용"]:
                header="\n".join(" ".join(v or "" for v in r) for r in table[:n])
                return header,[r[i:] for r in table[n+1:]]
    raise NoteError("패치 내역 표의 머리글을 확인하세요.")


def is_asia(data):
    header,_=first_table(data)
    return bool(ASIA_TAG.search(header))


def dates(header,subject):
    if not ASIA_TAG.search(header):
        raise NoteError("ASIA 전용 PDF가 아닙니다.")
    header=re.sub(r"(?<=\d)\s*\.\s*(?=\d)",".",header)
    target=one(r"\bTarget(?:\s+Update)?\s+(\d{4}\.\d{2}\.\d{2})",header,"ASIA Target",re.I)
    patch,revision=one(DATE+REV+rf"\s*(?:\[?Hotfix\]?\s*)?{KIND}\s*패치\s*내역",header,"ASIA 패치 날짜",re.I)
    try:
        when=datetime.strptime(patch,"%Y.%m.%d")
        target_date=datetime.strptime(target,"%Y.%m.%d")
    except ValueError:
        raise NoteError("ASIA 문서 날짜를 확인하세요.") from None
    if re.search(r"\[\s*DEMO\s*\]",subject,re.I) and not ASIA_TAG.search(subject):
        raise NoteError("메일 제목과 ASIA 문서가 일치하지 않습니다.")
    # The target release date of a hotfix can be earlier than its patch date.
    for d,rev in re.findall(MAIL_DATE+REV+r"\s*(?:\[?Hotfix\]?\s*)?(?:Dev|QA[14]?)\b",subject,re.I):
        if d not in (patch,when.strftime("%y.%m.%d")) or (rev and revision and rev!=revision):
            raise NoteError("ASIA 메일과 PDF의 패치 날짜 또는 수정 번호가 다릅니다.")
    if re.search("Hotfix",subject,re.I) and not re.search("Hotfix",header,re.I):
        raise NoteError("ASIA Hotfix 메일과 문서 구분이 다릅니다.")
    return target_date,patch,revision


def sections(rows):
    result={}
    section=""
    key=""
    for row in rows:
        if len(row)<4:
            continue
        if compact(row[0]):
            section=compact(row[0])
            key=""
        if compact(row[2]):
            key=compact(row[2])
            # A missing glyph mapping affects the S3 *label* in some exports.
            # Never substitute characters inside paths or version values.
            key=key.replace("S(cid:22539)경로","S3경로")
            if key in ("작업내용","작업내용설명","패치내용"):
                key="패치내용설명"
            if (section,key) in result:
                raise NoteError(f"ASIA {section} / {key} 중복")
            result[section,key]=[]
        if key:
            result[section,key].append([(v or "").strip() for v in row[3:]])
    return result


def versions(rows):
    if not rows:
        return "",""
    # Split value cells, a shared multiline cell and inline labels all occur
    # in this export. Never infer a missing patch from the client or S3 path.
    label=rows[0][0]
    if all(none_value(v) for row in rows for v in row):
        return "",""
    joined="\n".join(v for row in rows for v in row if v)
    cl=r"Client\s*Version"
    pt=r"Patch\s*Version"
    if not re.search(pt,joined,re.I):
        if re.fullmatch(cl+r"\s*[:：]?\s*(?:"+CLIENT_VALUE+r"|없음)?",joined,re.I):
            return "",""
        raise NoteError("ASIA 버전 정보의 항목명을 확인하세요.")
    if len(re.findall(pt,joined,re.I))!=1:
        raise NoteError("ASIA Patch Version 항목이 여러 개입니다.")
    if re.fullmatch(cl+r"\s*[:：]?\s*"+pt+r"\s*[:：]?",label,re.I):
        values=[v.strip() for i,row in enumerate(rows) for cell in (row if i else row[1:]) for v in cell.splitlines() if v.strip()]
        if len(values)>2:
            raise NoteError("ASIA 버전 값이 여러 개입니다.")
        if len(values)==1 and re.fullmatch(CLIENT_VALUE+r"_[0-9]+",values[0]):
            raise NoteError("ASIA Client Version과 Patch Version의 셀 위치가 불분명합니다.")
        client,patch=(values+["",""])[:2]
    else:
        m=re.fullmatch(r"(?:"+cl+r"\s*[:：]?\s*(.*?)\s*)?"+pt+r"\s*[:：]?\s*(.*)",joined,re.I|re.S)
        if not m:
            raise NoteError("ASIA 클라이언트 버전 표를 확인하세요.")
        client,patch=(x.strip() if x else "" for x in m.groups())
    if none_value(patch):
        return client,""
    match=re.fullmatch(rf"({CLIENT_VALUE})(?:_([0-9]+))?",patch)
    if not match or (not none_value(client) and client!=match[1]):
        raise NoteError("ASIA Client Version과 Patch Version의 형식 또는 값이 다릅니다.")
    return client,patch


def parse_asia(data,subject):
    header,rows=first_table(data)
    target,patch,rev=dates(header,subject)
    cells=sections(rows)
    def value(section,prefix):
        found=[v for (s,k),v in cells.items() if s==section and k.startswith(prefix)]
        if len(found)>1:
            raise NoteError(f"ASIA {section} / {prefix} 중복")
        return "\n".join(" ".join(v for v in row if v) for row in found[0]).strip() if found else ""
    client,display=versions(cells.get(("클라이언트","버전정보"),[]))
    cdn=display+("_0" if display and "_" not in display else "")
    kind="Hotfix" if re.search("Hotfix",header,re.I) else "패치"
    details=[f"문서 수정본 V{rev}"] if rev else []
    if cdn and cdn!=display:
        details.append(f"첫 빌드 · {display} · 운영툴 patchVersion 0")
    def show(v):
        return "없음" if none_value(v) else v[:700]
    for title,section,key in [
        ("서버 빌드","빌드업로드","빌드업로드"),("서버 데이터","게임서버","데이터업로드"),
        ("서버 요청","게임서버","요청사항"),("DB","DB","S3경로"),("DB 변경","DB","패치내용"),
        ("DB 요청","DB","요청사항"),("API","API서버","배포가필요한"),
        ("API 요청","API서버","요청사항"),("Operation","운영툴","배포가필요한"),
        ("Operation 요청","운영툴","요청사항"),("로케일","로케일","적용데이터"),
        ("클라이언트 요청","클라이언트","요청사항")]:
        v=value(section,key)
        if title in ("서버 데이터","서버 요청","DB 변경","DB 요청","API 요청","Operation 요청","클라이언트 요청") and none_value(v):
            continue
        details.append(title+" | "+show(v))
    details.append("Client Version | "+show(client))
    return dict(target=f"ASIA {kind} · {target:%y.%m.%d} 타겟",patch_date=patch,details=details,
                subject=subject,cdn=cdn,rows=[[],[],[],["CDN","Patch Version",display]],
                server_changes=value("게임서버","패치내용설명"),client_changes=value("클라이언트","패치내용설명"))
