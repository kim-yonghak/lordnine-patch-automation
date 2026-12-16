# Patch Desk · QA 패치 자동화

패치 메일에 첨부된 PDF를 읽고, QA 환경별 클라이언트 버전을 비교해 변경 결과를 Slack 메시지로 정리하는 Python 프로젝트입니다.

한 번의 패치에서도 플랫폼마다 할 일이 다릅니다. 아래 예시는 같은 패치 노트 한 장을 받아 **기존 설정 수정, 새 버전 추가, 변경 생략**을 각각 결정한 결과입니다.

```text
[QA4] 조회 전용 · 저장 없음 | 1.10.2_5

AOS  수정  1.10.2  patchVersion 4 → 5
iOS  신규  1.10.2  patchVersion 5      추가
PC   동일  1.10.2  patchVersion 5
```

**공개 범위**  이 저장소는 v2.2를 바탕으로 만든 포트폴리오입니다. 운영 주소와 프로젝트, 메일 폴더, 클라이언트 식별자를 가상 값으로 교체했습니다. 공개 설정에서는 운영툴 연결을 시작하기 전에 중단합니다.

## 1분 데모

Python 3.10 이상이 설치된 환경에서 저장소 루트로 이동해 실행하세요. 가상 환경 사용을 권장합니다.

```bash
python -m pip install pdfplumber==0.11.9
python demo.py
```

[예제 PDF](tests/fixture.pdf)의 표에서 버전을 읽고, 메모리에 준비한 세 행과 비교한 뒤 Slack에 보낼 내용을 터미널에 출력합니다. 데모 실행에는 계정이나 브라우저가 필요 없으며 메일 조회, 서버 저장, 메시지 전송을 하지 않습니다.

| 확인할 내용 | 실행 명령 |
| --- | --- |
| 패치 내역과 변경 사항을 포함한 전체 요약 | `python demo.py` |
| 운영툴 설정만 선택한 결과 | `python demo.py --settings-only` |
| Slack Block Kit 요청 본문 | `python demo.py --json` |

## 처리 흐름

```mermaid
flowchart TD
    A[Classic Outlook 폴더 감시] --> B[메일 제목과 PDF 첫 페이지 검증]
    B --> C{적용할 버전이 하나인가?}
    C -->|분석 실패 또는 충돌| D[변경 보류]
    C -->|버전 없음| E[설정 생략]
    C -->|예| F[대상 환경별 변경 계획]
    M[직접 입력 · 서버 한 곳] --> N[변경 미리보기 및 재확인]
    N --> O[저장 후 화면에 결과 표시]
    F --> G{실행 모드}
    G -->|조회 전용| H[변경 예상 결과]
    G -->|적용| I[저장 전 대조 및 저장 후 재조회]
    D --> J[로컬 기록과 선택한 Slack 알림]
    E --> J
    H --> J
    I --> J
```

### 버전 판단 기준

| 상황 | 처리 |
| --- | --- |
| 패치 버전이 `1.10.3` 또는 `1.10.3_0` | 첫 빌드로 해석해 패치 번호를 0으로 설정 |
| 버전 항목이 비어 있음 | 번호를 추측하지 않고 설정 생략 |
| 같은 클라이언트 버전에서 패치 번호가 증가 | JSON의 `patchVersion`만 변경하고 기존 자료형 유지 |
| 패치 번호가 동일하거나 더 낮음 | 동일하면 저장 생략, 더 낮으면 변경 보류 |
| 신규 버전 | 해당 환경과 클라이언트에서 대상보다 낮은 버전 중 가장 큰 값을 찾아 복사하고 버전 세 칸과 패치 번호 갱신 |
| 기존 행의 JSON이 비어 있음 | 다시 읽은 뒤 버전 세 칸과 리소스 주소가 복사 계획에 부합할 때만 복구 |
| 첨부 분석 실패 또는 여러 PDF의 버전 충돌 | 해당 메일에 대한 저장 중단 |

플랫폼별 저장은 순차적으로 이루어집니다. 중간에 실패하면 이미 저장을 확인한 플랫폼과 재확인이 필요한 상태를 구분해 기록합니다. 여러 플랫폼을 한꺼번에 되돌리는 기능은 없습니다.

### 환경과 알림 분리

- 메일 감시에서는 QA1, QA4, ASIA QA1을 조합할 수 있습니다. `PatchInbox`는 QA1·QA4로, `RegionalPatchInbox`는 ASIA QA1로만 연결됩니다. 직접 입력은 한 번에 서버 한 곳만 선택합니다.
- Slack은 기본적으로 꺼져 있습니다. Webhook은 한 건으로 통합하고, 봇 모드는 메일 제목 아래 상세 내용을 스레드로 전송합니다.
- 패치 내역, 게임서버·클라이언트 변경 사항, 운영툴 설정을 개별 선택합니다. 선택을 모두 해제해도 로컬 기록은 남습니다.

## 코드 구성

| 파일 | 역할 |
| --- | --- |
| [demo.py](demo.py) | 가상 행과 메모리 전송 대상을 주입하는 오프라인 실행 예제 |
| [watcher.py](watcher.py) | Outlook 감시, SQLite 처리 이력, 첨부 검증과 알림 대기열 |
| [patchnote.py](patchnote.py) · [asia_note.py](asia_note.py) | 일반 및 지역별 PDF 양식 해석 |
| [sites.py](sites.py) · [portal.py](portal.py) | 대상 환경과 허용 경로, 로그인 및 재시도 |
| [qa4.py](qa4.py) | 환경 공통 변경 계획, 화면 대조, 저장 결과 검증 |
| [slack_messages.py](slack_messages.py) | 메시지 필터, 고정폭 표, Webhook 및 스레드 구성 |
| [app.py](app.py) · [manual.py](manual.py) | Windows 데스크톱 UI와 직접 입력 |

## 테스트

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

전체 테스트에는 Tkinter와 Chrome이 필요합니다. 별도 Chromium을 쓰는 경우 `QA_TEST_BROWSER` 환경 변수에 실행 파일의 전체 경로를 지정하세요. Playwright는 [모의 운영 화면](tests/mock.html)을 사용합니다. PDF 형식 차이, 중복 처리, 경로 제한, 신규 행 생성, 빈 JSON 복구, 저장 검증 및 알림 필터를 확인합니다.

데모만 검증하려면 첫 단계의 PDF 라이브러리를 설치하고 다음 명령을 실행하세요.

```bash
python -m unittest discover -s tests -p "test_demo.py" -v
```

## Windows UI

Windows에서 [Run.cmd](Run.cmd)를 실행하면 필요한 패키지를 확인한 뒤 데스크톱 UI를 엽니다. 설치가 필요하면 패키지를 내려받습니다. 공개본에서는 전용 브라우저의 로컬 IP 표시 옵션도 기본으로 꺼져 있습니다.

> Outlook과 Slack 연동 코드는 포함되어 있습니다. 직접 설정하면 실제 메일을 읽거나 메시지를 보낼 수 있습니다. 기능을 살펴볼 때는 실제 계정이나 업무 문서를 입력하지 말고 `demo.py`와 예제 PDF를 사용하세요.

초기 실험부터 v2.2까지의 변경 내역은 [CHANGELOG.md](CHANGELOG.md)에 정리했습니다.
