"""DEMO Excel-export PDF -> ticket rows. No network access."""
import io
import re
from datetime import datetime




class NoteError(ValueError):
    pass


def one(pattern, text, label, flags=0):
    values = set(re.findall(pattern, text, flags))
    if len(values) != 1:
        raise NoteError(f"{label} 값이 없거나 여러 개입니다.")
    return values.pop()


def compact(text):
    return re.sub(r"\s+", "", text or "")


def table_cells(page):
    table = page.extract_table()
    if not table:
        raise NoteError("PDF 표를 읽을 수 없습니다.")
    start = next((i for i, r in enumerate(table)
                  if [compact(x) for x in r[-4:]] == ["구분", "작성여부", "항목", "내용"]), None)
    if start is None:
        raise NoteError("표 머리글이 다릅니다.")
    header = "\n".join(" ".join(x or "" for x in r) for r in table[:start])
    cells = {}
    section = ""
    for row in table[start + 1:]:
        category, _, field, value = row[-4:]
        section = compact(category) or section
        cells.setdefault(section, []).append((compact(field), (value or "").strip()))
    return header, cells


def field(cells, section, prefix):
    matches = [v for k, v in cells.get(section, []) if k.startswith(prefix)]
    if len(matches) != 1:
        raise NoteError(f"표 구조 확인 필요: {section} / {prefix}")
    return matches[0]


def none_value(text):
    return compact(text) in {"", "-", "없음", "해당없음"}


def zip_names(text):
    if none_value(text):
        return [], ""
    names = list(dict.fromkeys(re.findall(r"(?<![\w.-])(Build_[\w.-]+\.zip)\b", text, re.I)))
    if not names:
        return [], "확인 필요 · " + " ".join(text.split())[:180]
    return names, " / ".join(names)


def services(text, names):
    if none_value(text):
        return [""] * len(names)
    found = {}
    for line in text.splitlines():
        match = re.match(r"\s*(?:[\w.-]+/)*([\w.-]+)\s*:\s*(없음|[\w.-]+)(?=\s|:|$)", line)
        if not match or match[1] not in names or match[1] in found:
            raise NoteError("ECR 서비스/태그 형식을 확인하세요.")
        found[match[1]] = "" if match[2] == "없음" else f"{match[1]}:{match[2]}"
    return [found.get(name, "") for name in names]


def plan(text):
    if "DBPlan.db".casefold() not in text.casefold():
        return ""
    return one(r"(\d{8}/DBPlan\.db)\b", text, "DBPlan 경로", re.I)


def sql_list(text):
    return list(dict.fromkeys(re.findall(r"([\w.-]+\.sql)\b", text, re.I)))


# Source labels only. They never determine the portal, client type or project.
SOURCE = r"(?:QA[14]?|Dev)"
LABEL = rf"(?:\[\s*{SOURCE}\s*\]|\(\s*{SOURCE}\s*\)|{SOURCE})"
REV = r"(?:\s*[_-]\s*V\s*([0-9]+))?"
KIND = rf"{LABEL}(?:\s+{LABEL})?"
DATE = r"(?<![0-9])([0-9]{4}\.[0-9]{2}\.[0-9]{2})"
MAIL_DATE = r"(?<![0-9])([0-9]{2}(?:[0-9]{2})?\.[0-9]{2}\.[0-9]{2})"
CLIENT_VALUE = r"[0-9]+\.[0-9]+\.[0-9]+"
CDN_VALUE = CLIENT_VALUE + r"_[0-9]+"


def parse_dates(header, subject):
    target = one(r"Target\s+(\d{4}\.\d{2}\.\d{2})", header, "Target", re.I)
    patch, revision = one(DATE + REV + rf"\s*{KIND}\s*패치\s*내역", header, "패치 날짜", re.I)
    try:
        target_date = datetime.strptime(target, "%Y.%m.%d")
        patch_date = datetime.strptime(patch, "%Y.%m.%d")
    except ValueError:
        raise NoteError("PDF 날짜가 올바르지 않습니다.") from None
    for date, rev in re.findall(MAIL_DATE + REV + rf"\s*{KIND}(?![A-Za-z0-9])", subject, re.I):
        if date not in (patch, patch_date.strftime("%y.%m.%d")):
            raise NoteError("메일 날짜와 선택한 PDF 페이지의 패치 날짜가 다릅니다.")
        if rev and revision and rev != revision:
            raise NoteError("메일과 PDF의 문서 수정 번호가 다릅니다.")
    for month, day in re.findall(r"(\d{1,2})월\s*(\d{1,2})일\s*타겟", subject):
        if (int(month), int(day)) != (target_date.month, target_date.day):
            raise NoteError("메일과 PDF의 타겟 날짜가 다릅니다.")
    return target_date, patch, revision


def cdn_version(version):
    if none_value(version):
        return ""
    marks = list(re.finditer(r"Patch\s*Version", version, re.I))
    if not marks:
        return ""
    if len(marks) != 1:
        raise NoteError("CDN Patch Version이 여러 개입니다.")
    mark = marks[0]
    prefix = version[:mark.start()].split("\n")[-1].strip()
    # A separate Client Version line is normally above the Patch Version line.
    if prefix and not re.fullmatch(rf"(?:{LABEL}\s*[-:：]?\s*)?(?:CDN)?", prefix, re.I):
        if not re.fullmatch(r"Client\s*Version\s*[:：]\s*[0-9]+\.[0-9]+\.[0-9]+", prefix, re.I):
            raise NoteError("CDN Patch Version 앞의 구분을 확인하세요.")
    tail = version[mark.end():].strip()
    parts = re.fullmatch(rf"(?:{LABEL}\s*)?[:：]\s*(.*)", tail, re.I | re.S)
    if not parts:
        raise NoteError("CDN Patch Version 형식을 확인하세요.")
    value = parts[1].strip()
    if none_value(value):
        return ""
    # A complete, explicitly supplied Patch Version without a suffix is the base build.
    bare = re.fullmatch(rf"(?:{LABEL}\s*[:：]?\s*)?({CLIENT_VALUE})(?:\s*{LABEL})?", value, re.I)
    if bare:
        preceding = version[:mark.start()]
        listed = re.findall(rf"Client\s*Version\s*[:：]\s*({CLIENT_VALUE})(?![0-9._])", preceding, re.I)
        if re.search(CDN_VALUE, preceding) or (re.search(r"Client\s*Version", preceding, re.I) and listed != [bare[1]]):
            raise NoteError("첫 빌드의 Client Version과 Patch Version을 확인하세요.")
        return bare[1] + "_0"
    match = re.fullmatch(rf"(?:{LABEL}\s*[:：]?\s*)?({CDN_VALUE})(?:\s*{LABEL})?", value, re.I)
    if not match or len(re.findall(CDN_VALUE, version)) != 1:
        raise NoteError("CDN Patch Version 형식 또는 중복 확인 필요")
    return match[1]


def parse_pdf(data, subject, page_number=1):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if not 1 <= page_number <= len(pdf.pages):
            raise NoteError("페이지 범위 밖입니다.")
        header, cells = table_cells(pdf.pages[page_number - 1])

    if re.search(r"(?<![A-Za-z])ASIA(?![A-Za-z])", header, re.I) or re.search(r"\[ASIA_DEMO\]",subject,re.I):
        raise NoteError("ASIA 패치 문서는 RegionalPatchInbox에서만 처리할 수 있습니다.")
    target_date, patch, revision = parse_dates(header, subject)

    binaries, binary = zip_names(field(cells, "게임서버", "빌드업로드"))
    data_names, data_zip = zip_names(field(cells, "게임서버", "데이터업로드"))
    rounds = set()
    for name in binaries + data_names:
        build = re.match(r"Build_(\d{6})_(\d+)_", name, re.I)
        if not build:
            continue
        if build[1] != target_date.strftime("%y%m%d"):
            raise NoteError("서버 파일과 Target 날짜가 다릅니다.")
        rounds.add(int(build[2]))
    mail_rounds = {int(n) for n in re.findall(r"(\d+)\s*차", subject)}
    details = ["문서 수정본 V" + revision] if revision else []
    extra = bool(re.search(r"추가\s*패치", subject))
    label = "추가 패치" if extra else "차수 확인 필요"
    if len(mail_rounds) == 1:
        number = next(iter(mail_rounds))
        label = f"{number}차" + (" 추가 패치" if extra else "")
        if rounds and rounds != {number}:
            labels = ", ".join(str(v) for v in sorted(rounds))
            details.append(f"메일 제목 {number}차 · 서버 ZIP 파일명 번호 {labels}")
    elif not revision and not extra and not mail_rounds and len(rounds) == 1:
        label = f"{next(iter(rounds))}차"
        details.append("차수는 서버 ZIP 파일명에서 추출")
    target_label = f"{target_date:%y.%m.%d} 타겟 " + label
    path = field(cells, "DB", "SQLScript")
    db_version = "" if none_value(path) else one(r"_(v\d+)(?=[/\s]|$)", path, "DB 버전", re.I)
    update_files = sql_list(field(cells, "DB", "패치내용설명"))
    requested = sql_list(field(cells, "DB", "요청사항"))
    sql_lines = (["[업데이트]", *update_files] if update_files else [])
    if requested:
        sql_lines.extend(["[요청사항]", *requested])
    api = services(field(cells, "API서버", "배포가필요한"), ["auth-api", "noti-api", "events-api"])
    op = services(field(cells, "운영툴", "배포가필요한"), ["console-api", "console-web"])
    versions = [v for k,v in cells.get("클라이언트",[]) if k.startswith("버전정보")]
    if len(versions)>1:
        raise NoteError("클라이언트 버전 정보가 여러 개입니다.")
    version_text = versions[0] if versions else ""
    cdn = cdn_version(version_text)
    display_cdn = cdn
    if cdn.endswith("_0") and not re.search(CDN_VALUE, version_text):
        display_cdn = cdn[:-2]
        details.append(f"첫 빌드 · {display_cdn} · 운영툴 patchVersion 0")
    rows = [
        ["Target / Target Number", target_label, ""],
        ["Patch Mail", subject, ""],
        ["Category", "Patch Version", ""],
        ["DB", db_version, "\n".join(sql_lines)],
        ["서버", "Server Binary\nServer Data", "\n".join([binary, data_zip])],
        ["API", "auth\nnoti\nlog", "\n".join(api)],
        ["DBPlan", plan(field(cells, "API서버", "요청사항")), ""],
        ["Operation", "api\nfront", "\n".join(op)],
        ["DBPlan", plan(field(cells, "운영툴", "요청사항")), ""],
        ["CDN", "Patch Version", display_cdn],
    ]
    server_changes = field(cells, "게임서버", "패치내용설명")
    client_changes=next((v for k,v in cells.get("클라이언트",[]) if k.startswith("패치내용설명")),"")
    return {"client_changes":client_changes, "cdn": cdn, "server_changes": server_changes, "details": details, "target": target_label, "patch_date": patch, "subject": subject, "rows": rows}
