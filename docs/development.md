# 서강 기사 편집실 개발·인수인계 안내

## 제출 버전

제출 실행본은 GitHub Release [v0.3.0-beta.4](https://github.com/HSdead24/news-publishing-agent/releases/tag/v0.3.0-beta.4)의 Windows x64·Apple Silicon Mac ZIP입니다. Windows ZIP에 평가용 API 키가 포함됩니다. 제출 당시 코드를 확인하려면 같은 태그의 소스를 사용합니다. 이 버전에는 첫 설정 저장 직후의 준비 안내와 **1차 번역 중**, **2차 교정 중** 단계 표시가 반영되어 있습니다.

[v0.3.0-beta.3](https://github.com/HSdead24/news-publishing-agent/releases/tag/v0.3.0-beta.3)(커밋 `9b6a4e0`)부터 메인 창의 **×**는 창만 숨기고, 메뉴의 **종료**가 플로팅 창과 내장 서비스를 함께 닫습니다. [v0.3.0-beta.2](https://github.com/HSdead24/news-publishing-agent/releases/tag/v0.3.0-beta.2)(커밋 `6b07cf3`)에서 Windows 평가용 API 키를 추가했고, [v0.3.0-beta.1](https://github.com/HSdead24/news-publishing-agent/releases/tag/v0.3.0-beta.1)(커밋 `364e8ae`)에서 앱 안의 시험용 WordPress를 처음 포함했습니다.

## 코드 위치

| 경로 | 유지보수 작업 |
| --- | --- |
| `webapp/src/` | 기사 검색, 초안 편집·명칭 확인·게시·진행상황 화면 |
| `electron/`, `desktop/` | 설정 창, 메인·플로팅 창, 내장 API 서버와 앱 안 시험용 WordPress 시작, 패키징 |
| `api/main.py`, `api/backend.py`, `common/store.py` | HTTP 경로, 샘플·실제 동작, SQLite 저장 |
| `collector/`, `translation/` | 기사 수집·감시, 모델 연결과 번역·교정 지시문 |
| `glossary/`, `publisher/` | 용어표·인명·확인된 명칭, WordPress 미디어·글 등록 및 재시도 |
| `contracts/`, `tests/` | 샘플 모드 응답, 수집·번역·게시·API 회귀 테스트 |

## 개발 환경

저장소 루트에서 Python 3.11 가상환경과 Node.js 22.12 이상을 사용합니다. 기본 의존성은 `requirements.txt`, 패키징까지 할 때는 `requirements-desktop.txt`를 설치합니다.

| 작업 | macOS · Linux | Windows PowerShell |
| --- | --- | --- |
| 가상환경 생성 | `python3.11 -m venv .venv` | `py -3.11 -m venv .venv` |
| 파이썬 의존성 설치 | `.venv/bin/python -m pip install -r requirements.txt` | `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` |
| 샘플 실행 | `bash run.sh sample` | `.\run.ps1 sample` |
| 플로팅 창 포함 | `bash run.sh sample --desktop` | `.\run.ps1 sample -Desktop` |
| 백엔드 회귀 | `.venv/bin/python -m pytest -q` | `.\.venv\Scripts\python.exe -m pytest -q` |

스크립트는 필요한 npm 의존성을 처음 실행할 때 설치합니다. 웹앱 기본 주소는 `http://127.0.0.1:5173`, API는 `http://127.0.0.1:8000`입니다. `/health`의 `mode`가 `sample`인지 확인하고, API 명세는 `/docs`에서 봅니다. 종료는 실행 터미널에서 `Ctrl+C`를 사용합니다. 웹앱 빌드만 확인할 때는 `npm --prefix webapp ci` 후 `npm --prefix webapp run build`를 실행합니다.

## 시험용 WordPress와 실제 모드

`.env.example`을 `.env`로 복사해 필요한 항목을 로컬에서 채웁니다. 실제 수집·번역·게시에는 인터넷, 단계별 AI API 키·모델 권한, WordPress 게시 권한이 필요합니다. 로컬 시험 사이트를 쓸 경우 Docker Compose v2를 준비하고 macOS·Linux에서는 `bash wordpress/wp.sh up`, Windows에서는 `.\wordpress\wp.ps1 up`을 실행합니다. 생성된 `WP_BASE_URL`, `WP_USER`, `WP_APP_PASSWORD` 값을 로컬 설정에 넣습니다. 개발 서버·CLI는 `python -m publisher check`로 연결을 확인할 수 있습니다.

### 데스크톱 앱 안의 시험용 WordPress

데스크톱 앱은 설정의 **게시할 WordPress**가 기본값 **앱 안의 시험용 WordPress**이고 실제 모드이면, [WordPress Playground](https://github.com/WordPress/wordpress-playground)로 이 PC 안에 WordPress를 띄워 게시 대상으로 씁니다. Docker·PHP 설치가 필요 없고, 평가자는 WordPress 값을 입력하지 않습니다. **다른 WordPress 사이트**를 고르면 주소·계정·애플리케이션 비밀번호를 입력하고 **연결 확인**을 사용합니다.

| 항목 | 내용 |
| --- | --- |
| 코드 | `electron/wordpress.cjs`(켜기·끄기), `electron/builtin-wp/`(실행기 `runner.mjs`, 시작 설정 `blueprint.json`, 점검 `smoke.cjs`, 본체 내려받기 `fetch-core.mjs`) |
| 실행 | 앱의 Electron을 `ELECTRON_RUN_AS_NODE=1`로 실행해 Playground CLI를 띄웁니다. PHP 8.3, WordPress 본체는 앱에 넣은 고정 버전(`fetch-core.mjs`의 `WORDPRESS_VERSION`)을 씁니다. |
| 접속 | `127.0.0.1`에서만 받습니다(`runner.mjs`). 포트는 처음 정한 값(기본 18640)을 `wordpress/state.json`에 두고 계속 씁니다. 게시한 사진 주소에 포트가 들어가기 때문입니다. |
| 계정 | 시작할 때마다 `blueprint.json`이 편집자 권한 `news-agent` 계정을 확인하고, 이전 애플리케이션 비밀번호를 폐기한 뒤 새로 발급합니다. 앱은 그 값을 메모리에만 두고 서버의 `WP_*` 환경변수로 넘깁니다. 관리자 비밀번호는 시작할 때마다 무작위로 바뀝니다. |
| 데이터 | 사용자 데이터 폴더의 `wordpress/site`(WordPress 파일·SQLite·업로드). 로그는 `logs/wordpress-console.log`. |
| 점검 | 개발 중: `node electron/builtin-wp/fetch-core.mjs` 후 `ELECTRON_RUN_AS_NODE=1 electron/node_modules/.bin/electron electron/builtin-wp/smoke.cjs <작업 폴더>`. 만든 앱: 같은 명령에 앱의 Electron 실행 파일과 세 번째 인자 `<앱의 resources/wordpress>`. |

회귀 확인에는 사진·캡션이 있는 기사로 검색 → 검토·편집 → 명칭 확정 → 게시 성공·실패·결과 불명과 같은 승인본 재시도를 포함합니다. 외부 서비스가 필요한 확인은 지정된 시험 사이트와 승인된 계정을 사용합니다. 설정과 로그·SQLite·이미지는 Git에 포함하지 않습니다.

## 기본 용어표 갱신

앱의 기본 용어표는 `glossary/glossary.json`입니다. 학교에서 받은 원본 직제기구표는 로컬에 보관합니다. 새 파일을 받으면 프로젝트 루트에서 `python -m glossary.build "직제기구표의 실제 경로.xlsx" --dry-run`으로 변경 내역을 확인하고, 적용할 때 같은 명령에서 `--dry-run`을 뺍니다. 회귀 테스트는 기본 용어표로 검증용 Excel을 생성합니다.

## 데스크톱 패키징과 향후 배포

1. 대상 OS에서 Python 가상환경에 `requirements-desktop.txt`를 설치한 뒤 `npm --prefix webapp ci`와 `npm --prefix electron ci`를 실행합니다.
2. `npm --prefix electron run package-app`으로 웹앱·PyInstaller 서버·시험용 WordPress(Playground와 PHP 8.3, WordPress 본체)·Electron 앱을 묶습니다. WordPress 본체는 처음 한 번 wordpress.org에서 받아 공개 확인값으로 검사한 뒤 `electron/dist/wordpress-core`에 보관합니다. Windows x64는 Windows에서, Apple Silicon Mac은 Apple Silicon에서 빌드합니다. 결과는 `electron/dist/app/sogang-editorial-<platform>-<arch>.zip`입니다.
3. Windows 자동 빌드는 [desktop-windows 워크플로](../.github/workflows/desktop-windows.yml)의 수동 실행을 사용할 수 있습니다. 내장 서버(샘플 모드)와 시험용 WordPress가 Windows에서 켜지는지 점검하며, `v*` 태그의 빌드 결과를 그 태그의 Release에 첨부합니다.
   - 시험용 WordPress가 들어가 ZIP 크기가 늘었습니다(Mac 기준 145MB → 241MB, 설치 후 293MB → 616MB). WordPress Playground(GPL-2.0-or-later)와 WordPress 본체(GPL-2.0-or-later)의 고지는 앱의 `resources/wordpress/NOTICE.txt`에 넣습니다.
4. **평가용 API 키(Windows 평가판):** `package-app`은 환경변수 `EDITORIAL_EVAL_OPENAI_KEY`, `EDITORIAL_EVAL_ANTHROPIC_KEY`(선택 `EDITORIAL_EVAL_EXPIRES`)가 있으면 앱의 `resources/evaluation.json`에 넣습니다. Windows 워크플로는 **버전 태그 빌드에만** 저장소 Secrets의 같은 이름 값을 넘깁니다(수동 실행·브랜치 빌드에는 넣지 않음). 앱은 담당자가 본인 키를 넣지 않은 단계에만 평가용 키를 쓰고, 그때 서버에 `EDITORIAL_EVAL_KEYS`(서비스 이름)를 넘겨 한도 초과·키 오류 문구에 '본인 키로 교체' 안내를 붙입니다. 파일의 base64는 숨김일 뿐 암호화가 아니므로, ZIP을 가진 사람은 키를 꺼낼 수 있습니다. 평가용으로 한도·기간을 건 키만 넣고, 평가가 끝나면 폐기합니다. Mac 빌드는 이 환경변수 없이 만듭니다.
5. 다음 배포 때는 검증한 커밋을 새 버전 태그로 지정하고, 해당 태그에서 만든 ZIP을 Release에 연결합니다. Windows와 Mac에서 ZIP을 풀어 앱을 실행하고, 샘플 모드로 메인 창의 **×**, 플로팅 창의 **신규 기사**·**승인 대기** 이동, 메뉴의 **종료**를 차례로 점검합니다.

현행 사용자 흐름은 [담당자 운영 매뉴얼](operator-manual.md)에 정리했습니다.
