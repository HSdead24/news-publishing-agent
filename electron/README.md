# 서강 기사 편집실 플로팅 창

## 담당자용 데스크톱 앱 (서버 내장)

담당자는 압축 파일 하나만 풀어 실행한다. 앱이 API 서버를 직접 띄우고 메인 창(웹앱)과 플로팅 창을 함께 연다. 설치·사용 안내는 저장소 루트의 [서강_기사_편집실_담당자_매뉴얼.md](../서강_기사_편집실_담당자_매뉴얼.md)를 따른다.

| 대상 | 만드는 곳 | 명령 / 방법 | 결과 |
| --- | --- | --- | --- |
| macOS (Apple Silicon) | Mac | `npm --prefix electron run package-app` | `electron/dist/app/sogang-editorial-darwin-arm64.zip` |
| Windows (64비트) | GitHub Actions | `desktop-app` 브랜치 푸시, 또는 Actions에서 `desktop-windows` 실행 | 실행 기록의 Artifacts `sogang-editorial-win32-x64`. `v*` 태그는 Release에 첨부 |

- 서버 실행 파일(PyInstaller)은 빌드하는 OS용으로만 만들어지므로 Windows용은 Windows에서 만든다. Intel Mac용은 아직 만들지 않는다(필요하면 Intel용 Python으로 같은 명령을 실행하도록 추가).
- Mac 빌드 준비: `.venv/bin/python -m pip install -r requirements-desktop.txt`, `npm --prefix webapp ci`, `npm --prefix electron ci`
- 구성: `embedded.cjs`(설정 저장·서버 실행·웹앱 제공), `desktop-app.cjs`(창·메뉴), `settings.*`(설정 창), `startup.*`(시작 화면), `../desktop/server.py`·`server.spec`(서버 실행 파일)
- 설정은 `<사용자 폴더>/Sogang Editorial/settings.json`에 저장하고, API 키와 비밀번호는 Electron `safeStorage`(macOS 키체인, Windows DPAPI)로 암호화한다. 데이터·로그·용어표도 같은 폴더의 `data/`, `logs/`, `glossary/`에 둔다.
- 빌드 없이 확인: `npm --prefix webapp run build` 뒤 `EDITORIAL_DEV_SERVER=1 npm --prefix electron start` (저장소의 `.venv`와 `webapp/dist`를 쓴다)

아래는 브라우저 웹앱에 붙여 쓰는 **플로팅 창 전용 앱**(개발·기존 방식) 안내다.

macOS와 Windows에서 같은 소스로 실행한다. Node.js 22.12 이상이 필요하다. API와 웹앱, Electron을 각각 별도 터미널에서 실행한다.

## macOS 샘플 실행

저장소 루트에서 다음 명령을 사용한다. 백엔드 가상환경은 저장소 안내에 따라 준비한다.

```sh
API_MODE=sample .venv/bin/python -m api
```

```sh
npm --prefix webapp ci
npm --prefix webapp run dev
```

```sh
npm --prefix electron ci
npm --prefix electron start
```

## Windows 샘플 실행

Node.js와 Python 3.11이 설치된 PC의 PowerShell에서 저장소 루트로 이동한다. 처음 한 번 가상환경을 만들고 백엔드 의존성을 설치한다.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

아래 세 블록을 각각 다른 PowerShell 터미널에서 실행한다. 설치는 처음 실행하거나 의존성이 바뀌었을 때 수행한다.

```powershell
$env:API_MODE = 'sample'
.\.venv\Scripts\python.exe -m api
```

```powershell
npm.cmd --prefix webapp ci
npm.cmd --prefix webapp run dev
```

```powershell
npm.cmd --prefix electron ci
npm.cmd --prefix electron start
```

## 확인 항목

- [ ] 앱을 열면 다른 창 위에 표시된다. 제목 영역을 끌어 옮기고, 가장자리나 모서리에서 창 크기를 바꿀 수 있다. 최소화한 창은 작업 표시줄이나 Dock에서 다시 열 수 있다.
- [ ] ×를 누르면 Electron이 종료된다. FastAPI의 기사 감시와 브라우저의 웹앱은 계속 동작한다.
- [ ] 제목 영역 맨 왼쪽에 **S**가 있다. 샘플 모드가 표시되고 신규 기사 오른쪽에 **NEW** 배지와 번역 중·승인 대기·게시 완료·실패·확인 필요 건수가 보인다. 마지막 갱신은 한국 시각이다.
- [ ] **S**는 기사 검색을 연다. **신규 기사**는 오늘 새로 발견한 기사만 보여 주는 화면을, 나머지 네 줄은 현재 진행상황의 해당 단계(`#/progress?stage=translating·review·published·problem`)를 기본 브라우저에서 연다.
- [ ] 신규 기사 화면을 열면 몇 초 뒤 **NEW** 배지가 사라지고 `—`로 바뀐다. 그 뒤 감시가 새 기사를 발견하면 다시 **NEW**가 표시된다.
- [ ] 네 단계의 건수가 웹앱 현재 진행상황의 단계별 숫자와 같다. 홈페이지에서 지운 게시 글은 두 화면 모두 실패·확인 필요로 센다(서버가 1분마다 WordPress를 다시 확인). 창은 30초마다 갱신된다.
- [ ] API를 중지하면 다음 갱신 때 연결 끊김이 표시된다. 마지막 숫자와 시각이 남고, 서버를 다시 시작하면 집계가 갱신된다.

API 주소 기본값은 `http://127.0.0.1:8000`, 웹앱 주소 기본값은 `http://127.0.0.1:5173`이다. 다른 주소를 사용하는 경우 Electron을 실행하는 터미널에서 각각 `EDITORIAL_API_URL`, `EDITORIAL_WEB_URL`을 설정한다.

신규 기사는 KST 기준 오늘 발견한 목록 API(`/watch/new`의 `has_unseen`)로 확인하고, 웹앱이 신규 기사 화면을 열 때 `POST /watch/seen`으로 본 시각을 남긴다. 단계별 건수는 웹앱 현재 진행상황과 같은 `/progress` 결과를 같은 기준(`main.cjs`의 `STAGES`)으로 세며, 날짜 제한이 없다.

## 웹앱에서 최초 설치 및 연결

macOS에서 저장소 루트에서 빌드한다. 이 명령은 Windows 64비트와 macOS Apple Silicon·Intel 패키지를 만들며, 웹앱의 초기 설정 메뉴가 사용하는 파일을 `webapp/public/desktop/`에 배치한다. 필요하면 명령 뒤에 `-- darwin-arm64`, `-- darwin-x64` 또는 `-- win32-x64`를 붙여 해당 파일만 갱신한다. 배포용 웹앱을 빌드하기 전에 이 단계를 실행한다.

```sh
npm --prefix electron ci
npm --prefix electron run package-desktop
npm --prefix webapp run build
```

1. **사용 설명서 → 화면별 기능 → 플로팅 창 → 초기 설정**에서 해당 운영체제용 배포 파일을 받는다.
2. 압축을 풀고 앱을 한 번 실행한다. macOS는 `Sogang Editorial.app`을 응용 프로그램 폴더로 옮길 수 있다. Windows는 압축을 푼 폴더에서 `Sogang Editorial.exe`를 실행하고 폴더를 보존한다. 이 시제품에는 배포 인증서 서명과 Apple 공증이 적용되어 있지 않으므로 기관의 앱 설치 정책을 확인한다.
3. 웹앱 상단의 **플로팅 창** 토글을 누르고, 브라우저가 앱 열기를 묻는 경우 승인한 뒤 Electron의 **연결**을 선택한다. 창 열림이 확인되면 초기 설정 항목이 숨겨진다.
4. 같은 토글이나 창의 **×**로 종료하고, 토글로 다시 연다. 창이 열리지 않으면 **플로팅 창 설정 안내**에서 설치 상태를 확인하거나 **다시 연결**을 선택한다.

기본 웹앱 주소는 `http://127.0.0.1:5173`이다. Electron은 이 웹앱 출처와 승인된 브라우저에서만 로컬 제어 요청을 받는다. 브라우저가 로컬 네트워크 접근을 묻는 경우 연결 확인에서 허용 여부를 선택한다. Electron을 종료하면 이 로컬 연결도 닫힌다. Windows 팀원은 첫 실행 시 앱 등록, 재실행, × 동작까지 확인한다.
