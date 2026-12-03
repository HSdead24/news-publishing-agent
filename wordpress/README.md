# 시험용 WordPress

발전홍보팀이 시험 환경을 제공하지 않으므로 Docker로 시험용 WordPress를 직접 띄운다. 기사 게시(`publisher/`)는 이 WordPress의 REST API로 글과 사진을 올린다.

## 필요한 것
Docker 중 하나. (Docker가 없으면 아래 [다른 WordPress에 연결하기](#다른-wordpress에-연결하기-docker-없이) 참고)

| 환경 | 준비 | 사용할 스크립트 |
| --- | --- | --- |
| Windows + Docker Desktop | Docker Desktop 설치·실행 | `wp.ps1` (자동 감지) |
| Windows + WSL 안의 Docker | WSL에서 `docker info`가 동작 | `wp.ps1` (자동 감지) |
| macOS / Linux | Docker 설치·실행 | `wp.sh` |

`wp.ps1`은 Windows에서 `docker`가 동작하면 그것을, 아니면 WSL의 Docker를 자동으로 고른다. 틀리게 골랐다면 `$env:WP_DOCKER = 'native'`(또는 `'wsl'`)로 지정한다.

## 시작하기

**Windows (PowerShell)**
```powershell
.\wordpress\wp.ps1 up
```
**macOS / Linux / WSL 안**
```bash
./wordpress/wp.sh up
```
- 처음에는 이미지를 내려받느라 몇 분 걸린다.
- 끝나면 아래와 같은 세 줄이 출력된다. **프로젝트 루트의 `.env`에 넣는다.**
  ```
  WP_BASE_URL=http://localhost:8080
  WP_USER=news-agent
  WP_APP_PASSWORD=xxxx xxxx xxxx xxxx xxxx xxxx
  ```
- 관리자 화면: http://localhost:8080/wp-admin (계정 `admin`, 비밀번호는 `wordpress/.env.local`의 `WP_ADMIN_PASSWORD`)
- 연결 확인: `python -m publisher check`

## 다시 시작하기 / 끄기
```powershell
.\wordpress\wp.ps1 start    # PC를 다시 켠 뒤. 이미 설정된 WordPress를 다시 시작
.\wordpress\wp.ps1 status
.\wordpress\wp.ps1 logs
.\wordpress\wp.ps1 down     # 중지(데이터 유지)
.\wordpress\wp.ps1 reset    # 중지 + 데이터 삭제(처음부터 다시)
.\wordpress\wp.ps1 setup    # 게시용 비밀번호를 새로 발급(이전 것은 폐기됨)
```
`wp.sh`도 같은 이름의 명령(`up`, `start`, `setup`, `status`, `logs`, `down`, `reset`)을 쓴다.

## WSL의 Docker를 쓸 때 주의
WSL은 열려 있는 창이 없으면 잠시 뒤 꺼지고, 그러면 WordPress 컨테이너도 같이 멈춘다(`연결하지 못했습니다` 오류).
`wp.ps1 up/start`가 보이지 않는 대기 프로세스(`wsl sleep infinity`)로 WSL을 켜 두고, `down/reset`이 이를 종료한다.
PC를 다시 켰다면 `wp.ps1 start`를 한 번 실행한다. (Docker Desktop을 쓰면 해당 없음)

## 다른 WordPress에 연결하기 (Docker 없이)
우리 게시 기능은 `.env`의 `WP_BASE_URL`, `WP_USER`, `WP_APP_PASSWORD` 세 값만 본다. 아래 조건을 만족하는 WordPress라면 어디든(XAMPP, LocalWP, 호스팅된 시험 사이트 등) 연결할 수 있다.

1. WordPress 5.6 이상, REST API가 열려 있음 (`<주소>/wp-json/` 이 JSON을 돌려주면 됨)
2. **고유주소를 '글 이름'(`/%postname%/`)으로** 설정 (설정 → 고유주소)
3. 게시용 계정: 역할이 **편집자(Editor) 이상** (글 작성·게시, 사진 업로드, 카테고리 만들기 권한 필요)
4. 그 계정의 **애플리케이션 비밀번호** 발급: 사용자 → 프로필 → 맨 아래 '애플리케이션 비밀번호'에 이름을 쓰고 추가 → 나온 비밀번호를 `WP_APP_PASSWORD`에 (로그인 비밀번호가 아님)
5. 주소가 `http://`이면 애플리케이션 비밀번호가 기본적으로 막혀 있다. HTTPS를 쓰거나, 시험용 사이트라면 `wp-config.php`에 `define('WP_ENVIRONMENT_TYPE', 'local');`를 추가한다.
6. 보안 플러그인이 REST API나 기본 인증을 막고 있으면 `python -m publisher check`에서 오류가 난다. 메시지를 보고 해당 설정을 푼다.

`.env`에 세 줄을 넣고 `python -m publisher check`가 "연결 성공"이면 된다. 카테고리(`Sogang News`, `Sogang People`, `Research`)는 없으면 게시할 때 자동으로 만든다.

## 구성
- `docker-compose.yml`: WordPress 6(Apache) + MariaDB 11, 포트 8080, 사진 업로드 크기 64MB(`uploads.ini`)
- `setup.sh`: 사이트 설치, 고유주소(`/%postname%/`), 게시판별 카테고리(Sogang News / Sogang People / Research), 게시 전용 계정(편집자 권한)과 애플리케이션 비밀번호
- `mu-plugins/hide-duplicate-featured-image.php`: 게시할 때 첫 사진을 대표 이미지로 지정하는데, 기본 테마가 이를 본문 위에 한 번 더 보여 준다. 글 화면에서만, 본문에 같은 사진이 있을 때 숨긴다(대표 이미지 설정은 유지). 이미 띄운 WordPress에는 `start`를 한 번 실행하면 적용된다. 다른 WordPress에 연결할 때는 이 파일을 `wp-content/mu-plugins/`에 복사한다.
- `wp.ps1`(Windows) / `wp.sh`(macOS·Linux): 위 명령들을 모은 스크립트
- 비밀번호 파일 `.env.local`은 자동 생성되며 git에 올라가지 않는다.
