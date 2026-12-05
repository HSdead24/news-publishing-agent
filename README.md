# 서강 기사 편집실

서강대학교 국문 기사를 영문으로 번역·교정하고, 담당자가 검토·승인한 기사를 사진과 캡션을 포함해 WordPress에 게시합니다.

## 제출 버전 실행

[공모전 제출 Release `v0.3.0-beta.4`](https://github.com/HSdead24/news-publishing-agent/releases/tag/v0.3.0-beta.4) · [같은 버전의 소스](https://github.com/HSdead24/news-publishing-agent/tree/v0.3.0-beta.4)

1. Windows 10·11 x64에서는 [Windows ZIP](https://github.com/HSdead24/news-publishing-agent/releases/download/v0.3.0-beta.4/sogang-editorial-win32-x64.zip)을 받습니다. ZIP을 폴더째 풀고 그 안의 **`Sogang Editorial.exe`**를 실행합니다.
2. Apple Silicon Mac에서는 [Mac ZIP](https://github.com/HSdead24/news-publishing-agent/releases/download/v0.3.0-beta.4/sogang-editorial-darwin-arm64.zip)을 받아 압축을 풀고 **Sogang Editorial** 앱을 엽니다.
3. 첫 화면의 설정 창에서 **실제 모드**를 그대로 두고 **저장하고 시작**을 누릅니다. 준비 안내가 표시되며, 첫 실행은 약 1분 정도 걸릴 수 있습니다.
   - **Windows 판**에는 평가 전용 API 키(OpenAI·Anthropic, 2027년 1월 3일까지)가 들어 있어 키를 입력하지 않아도 실제 기사를 번역할 수 있습니다. 한도를 넘었거나 실제 업무에 쓸 때는 설정에서 본인 키로 교체합니다.
   - **Mac 판**에는 평가용 키가 없습니다. 본인 API 키를 입력하거나, 키 없이 화면만 볼 때는 **샘플 모드로 둘러보기**를 선택합니다.
   - 게시는 앱 안의 시험용 WordPress로 되므로 WordPress 정보는 입력하지 않습니다.

메인 창의 **×**를 누르면 창이 숨겨지고 플로팅 창은 계속 작동합니다. 플로팅 창에서 항목을 누르면 메인 창이 다시 열립니다. 앱을 완전히 끝내려면 Windows는 **파일 → 종료**, Mac은 **서강 기사 편집실 → 종료**를 선택합니다.

[담당자 운영 매뉴얼](docs/operator-manual.md)에서 설치, 초기 설정, 기사 처리, 장애 대응과 인수인계 방법을 확인할 수 있습니다.

### 실제 모드와 비용

실제 기사를 번역해 게시하려면 설정 창에서 **실제 모드**를 선택합니다. 인터넷 연결과 선택한 번역·교정 서비스의 API 키·모델 사용 권한이 필요합니다(Windows 평가판은 평가용 키 포함). 기본 서비스는 번역에 OpenAI, 교정에 Anthropic을 사용합니다.

게시할 WordPress는 기본으로 **앱 안의 시험용 WordPress**를 씁니다. 앱이 이 PC 안에서 WordPress를 함께 켜고 게시 계정까지 연결하므로 WordPress 주소·계정·비밀번호를 입력하지 않아도 되고, 게시한 글은 **게시된 기사 보기**로 브라우저에서 확인합니다. 운영 중인 다른 WordPress에 게시할 때만 **다른 WordPress 사이트**를 골라 URL·게시 계정·애플리케이션 비밀번호를 입력하고 **연결 확인**을 누릅니다.

기본 모델로 기사 1건을 처리한 사용량을 기준으로 번역·교정 비용은 기사당 약 **US$0.055**, 월 23건 기준 약 **US$1.26**으로 추정합니다. 월 23건은 2025년 서강 뉴스·서강 피플·연구 성과 총 274건의 월평균을 반올림한 값입니다. 실제 비용은 모델·기사 길이·재시도 횟수에 따라 달라집니다.

## 공모전 제출용 AI 서비스 소개자료

서강 기사 편집실의 기사 수집부터 영문 게시까지의 흐름, 공모전 필수 기능 대응, 사용 도구와 예상 운영비를 정리했습니다. 담당자용 운영 매뉴얼도 포함합니다.

[AI 서비스 소개자료 PDF](docs/소개자료.pdf)

## 소스에서 샘플 실행

Python 3.11과 Node.js 22.12 이상이 필요합니다. 저장소 루트에서 아래 명령을 실행합니다.

**macOS · Linux**

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
bash run.sh sample
```

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\run.ps1 sample
```

웹앱은 기본 `http://127.0.0.1:5173`, API 상태는 `http://127.0.0.1:8000/health`에서 확인합니다. 실행 스크립트는 필요한 웹앱 패키지를 처음 실행할 때 설치합니다.

테스트, 시험 사이트, 데스크톱 빌드와 새 버전 배포는 [개발 문서](docs/development.md)를 참고하세요.

## 소스 구성

| 경로 | 역할 |
| --- | --- |
| `webapp/`, `electron/`, `desktop/` | 담당자 화면, 데스크톱 앱, 내장 서버 패키징 |
| `api/`, `common/` | HTTP API, 설정, SQLite 저장소 |
| `collector/`, `translation/`, `glossary/`, `publisher/` | 기사 수집·번역·명칭 처리·WordPress 게시 |
| `contracts/`, `tests/` | 샘플 모드 응답, 테스트 |
| `wordpress/`, `.github/workflows/desktop-windows.yml` | 시험 사이트 구성, Windows 빌드 절차 |
