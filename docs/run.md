# 실행 방법

서강 기사 편집실은 세 프로그램으로 이루어져 있습니다. 실행 스크립트 하나로 함께 켜고 끕니다.

| 프로그램 | 역할 | 주소 |
| --- | --- | --- |
| API 서버 (Python) | 기사 수집·번역·교정·WordPress 게시 | http://127.0.0.1:8000 |
| 웹앱 (Vite) | 담당자가 기사를 검색·검토·승인하는 화면 | http://127.0.0.1:5173 |
| 플로팅 창 (Electron, 선택) | 신규 기사 유무와 진행 단계별 건수를 다른 창 위에 표시 | — |

| 운영체제 | 실행 스크립트 | 실행할 곳 |
| --- | --- | --- |
| macOS · Linux | `run.sh` | 터미널 |
| Windows | `run.ps1` | PowerShell |

게시 기능을 쓰려면 시험용 WordPress(Docker)도 켜져 있어야 합니다. WordPress는 위 세 프로그램과 따로 켜고 끕니다.

## 처음 한 번 준비

필요한 것: Python 3.11 이상, Node.js 22.12 이상. 게시까지 하려면 Docker도 필요합니다.

명령은 모두 저장소 루트(이 파일이 있는 `docs/`의 상위 폴더)에서 실행합니다.

**1. 백엔드 가상환경**

macOS · Linux
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```
Windows (PowerShell)
```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. 설정 파일**

`.env.example`을 복사해 `.env`를 만듭니다. macOS·Linux는 `cp .env.example .env`, Windows는 `copy .env.example .env`입니다. `.env`를 열어 사용할 기능의 값을 채우며, 각 항목의 설명은 주석에 있습니다. 화면만 확인할 때(샘플 모드)는 비워 두어도 됩니다. `.env`는 git에 올리지 않습니다.

**3. 시험용 WordPress (게시할 때만)**

Docker Desktop을 켠 뒤 실행합니다. 처음에는 몇 분 걸립니다.

| macOS · Linux | Windows |
| --- | --- |
| `bash wordpress/wp.sh up` | `.\wordpress\wp.ps1 up` |

끝에 출력되는 세 줄(`WP_BASE_URL`, `WP_USER`, `WP_APP_PASSWORD`)을 `.env`의 같은 이름 줄에 넣고 연결을 확인합니다. "연결 성공"이 나오면 준비가 끝난 것입니다.

| macOS · Linux | Windows |
| --- | --- |
| `.venv/bin/python -m publisher check` | `.\.venv\Scripts\python.exe -m publisher check` |

`WP_APP_PASSWORD`는 WordPress 로그인 비밀번호가 아니라 스크립트가 발급한 애플리케이션 비밀번호입니다. 출력을 놓쳤다면 `wordpress/.env.local`의 `WP_APP_PASSWORD`를 씁니다. 자세한 내용은 [wordpress/README.md](../wordpress/README.md)를 참고하세요.

웹앱·플로팅 창 패키지(`npm ci`)는 실행 스크립트가 처음 실행할 때 설치합니다.

## 실행

| 하는 일 | macOS · Linux | Windows |
| --- | --- | --- |
| `.env` 설정대로 실행 | `bash run.sh` | `.\run.ps1` |
| 샘플 모드로 실행 | `bash run.sh sample` | `.\run.ps1 sample` |
| 플로팅 창도 함께 실행 | `bash run.sh --desktop` | `.\run.ps1 -Desktop` |
| 브라우저 자동 열기 끄기 | `bash run.sh --no-open` | `.\run.ps1 -NoOpen` |

옵션은 함께 쓸 수 있습니다. 예: `bash run.sh sample --desktop`, `.\run.ps1 sample -Desktop`.

API 서버가 준비되면 웹앱이 뜨고 브라우저가 열립니다. 아래 안내가 보이면 사용할 수 있습니다.
```
==================================================
 서강 기사 편집실 실행 중 (live 모드)
   웹앱      http://127.0.0.1:5173
   API 서버  http://127.0.0.1:8000  (상태: http://127.0.0.1:8000/health)
 끄려면 이 터미널에서 Ctrl+C
==================================================
```

### 실제 모드(live)와 샘플 모드(sample)

| | 실제 모드 (live) | 샘플 모드 (sample) |
| --- | --- | --- |
| 실행 | `bash run.sh` · `.\run.ps1` (`.env`가 `API_MODE=live`일 때) | `bash run.sh sample` · `.\run.ps1 sample` |
| 기사 | 서강대 홈페이지에서 실제로 수집하고 정기 감시 | 저장소의 예시 기사 |
| 번역·교정 | 번역 API를 실제로 호출 (`.env`의 키 필요, 비용 발생) | 호출하지 않음 |
| 게시 | 시험용 WordPress에 실제로 게시 | 게시하지 않음 |
| 용도 | 실제 업무, 전체 흐름 확인 | 키 없이 화면 개발·확인 |

- 평소에는 `.env`의 `API_MODE` 값대로 실행됩니다. `sample`을 붙이면 `.env`를 바꾸지 않고 이번 실행만 샘플 모드로 돌립니다. 명령에서 지정한 값이 `.env`보다 우선하기 때문입니다.
- 현재 모드는 시작 안내 문구와 `http://127.0.0.1:8000/health`의 `mode`에서 확인할 수 있습니다.
- 서버를 켜기만 해서는 번역 비용이 들지 않습니다. 실제 모드에서 켜자마자 하는 일은 새 기사 감시뿐이고, 번역은 웹앱에서 기사를 골라 요청할 때 실행됩니다.

### 자동으로 해 주는 일

- **포트 확인**: 8000번이나 5173번 포트를 다른 프로그램이 쓰고 있으면 실행하지 않고 알려 줍니다.
- **패키지 설치**: `webapp`·`electron`의 패키지가 없으면 처음 한 번 설치합니다.
- **WordPress 다시 켜기**: 실제 모드에서 WordPress가 꺼져 있으면 `wp.sh start`·`wp.ps1 start`로 다시 켭니다. 비밀번호는 바뀌지 않습니다. 한 번도 `up`을 하지 않았거나 Docker가 꺼져 있으면 주의 문구만 보여 주고 계속 실행하며, 이때 게시는 실패합니다.
- **로그**: API 서버와 웹앱의 메시지가 같은 창에 함께 나옵니다. API 기록은 `logs/app.log`에도 남습니다.

## 종료

실행한 창에서 `Ctrl+C`를 한 번 누르면 API 서버·웹앱·플로팅 창이 모두 꺼집니다. API 서버나 웹앱 중 하나가 오류로 멈춰도 나머지를 함께 끕니다. 플로팅 창만 닫으려면 창의 ×를 누릅니다.

WordPress는 계속 켜져 있습니다. Windows는 `bash wordpress/wp.sh` 대신 `.\wordpress\wp.ps1`을 씁니다.

| 명령 | 하는 일 | 게시용 비밀번호 |
| --- | --- | --- |
| `bash wordpress/wp.sh start` | 다시 켜기 (PC 재시작 뒤 등) | 그대로 |
| `bash wordpress/wp.sh down` | 끄기 (데이터 유지) | 그대로 |
| `bash wordpress/wp.sh status` | 상태 확인 | 그대로 |
| `bash wordpress/wp.sh up` · `setup` | 처음 설치 · 설정 다시 실행 | **새로 발급** → `.env` 수정 필요 |
| `bash wordpress/wp.sh reset` | 끄고 데이터까지 삭제 | 다음 `up`에서 새로 발급 |

터미널 창을 닫아도 WordPress는 꺼지지 않습니다. Docker Desktop을 종료하거나 PC를 재시작하면 꺼집니다.

## 하나씩 따로 실행하기

스크립트 없이 하나만 다시 켜거나 따로 볼 때는 각각 다른 창에서 실행합니다.

| 프로그램 | macOS · Linux | Windows (PowerShell) |
| --- | --- | --- |
| API 서버 | `.venv/bin/python -m api` | `.\.venv\Scripts\python.exe -m api` |
| 웹앱 | `npm --prefix webapp run dev` | `npm.cmd --prefix webapp run dev` |
| 플로팅 창 | `npm --prefix electron start` | `npm.cmd --prefix electron start` |

샘플 모드로 API 서버를 켜려면 macOS·Linux는 명령 앞에 `API_MODE=sample `을 붙이고, Windows는 먼저 `$env:API_MODE = 'sample'`을 실행합니다.

## 문제가 생겼을 때

| 메시지 | 원인과 조치 |
| --- | --- |
| `포트 8000(또는 5173)를 이미 사용 중입니다` | 다른 창에서 API 서버나 웹앱이 이미 실행 중입니다. 그 창에서 `Ctrl+C`로 끕니다. 찾기 어려우면 macOS는 `lsof -iTCP:8000`, Windows는 `netstat -ano \| findstr :8000`으로 프로그램을 확인합니다. |
| `가상환경(.venv)이 없습니다` | 위 '처음 한 번 준비'의 1번을 진행합니다. |
| `API 서버가 시작되지 않았습니다` | 바로 위의 오류를 확인합니다. `설정 오류:`로 시작하면 `.env`의 해당 항목을 고칩니다. |
| `WordPress에 연결되지 않습니다` | Docker Desktop을 켜고 `wp.sh start`·`wp.ps1 start`를 실행합니다. 처음이라면 `up`. |
| 게시할 때 로그인 오류 | `up`·`setup`을 다시 실행해 비밀번호가 바뀌었을 수 있습니다. `wordpress/.env.local`의 `WP_APP_PASSWORD`를 `.env`에 다시 넣습니다. |
| (Windows) `이 시스템에서 스크립트를 실행할 수 없으므로…` | PowerShell의 스크립트 실행 정책 때문입니다. `powershell -ExecutionPolicy Bypass -File .\run.ps1`로 실행하거나, 한 번만 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`를 실행합니다. |

그 밖의 오류는 [troubleshooting.md](troubleshooting.md)를 참고하세요.
