# 시험용 WordPress

발전홍보팀이 시험 환경을 제공하지 않으므로 Docker로 시험용 WordPress를 직접 띄운다. 기사 게시(`publisher/`)는 이 WordPress의 REST API로 글과 사진을 올린다.

## 필요한 것
- Docker (Windows에서는 Docker Desktop 또는 **WSL 안의 Docker**, macOS/Linux는 Docker)
- 이 폴더를 열 수 있는 PowerShell(Windows) 또는 셸

## 시작하기 (Windows + WSL의 Docker)
```powershell
.\wordpress\wp.ps1 up
```
- 처음에는 이미지를 내려받느라 몇 분 걸린다.
- 끝나면 아래와 같은 세 줄이 출력된다. **프로젝트 루트의 `.env`에 넣는다.**
  ```
  WP_BASE_URL=http://localhost:8080
  WP_USER=news-agent
  WP_APP_PASSWORD=xxxx xxxx xxxx xxxx xxxx xxxx
  ```
- 관리자 화면: http://localhost:8080/wp-admin (계정 `admin`, 비밀번호는 `wordpress\.env.local`의 `WP_ADMIN_PASSWORD`)
- 연결 확인: `python -m publisher check`

## 다시 시작하기
```powershell
.\wordpress\wp.ps1 start    # PC를 다시 켠 뒤. 이미 설정된 WordPress를 다시 시작
.\wordpress\wp.ps1 status
.\wordpress\wp.ps1 logs
.\wordpress\wp.ps1 down     # 중지(데이터 유지)
.\wordpress\wp.ps1 reset    # 중지 + 데이터 삭제(처음부터 다시)
.\wordpress\wp.ps1 setup    # 게시용 비밀번호를 새로 발급(이전 것은 폐기됨)
```

## Docker가 WSL 안에 있을 때 주의
WSL은 열려 있는 창이 없으면 잠시 뒤 꺼지고, 그러면 WordPress 컨테이너도 같이 멈춘다(`연결하지 못했습니다` 오류).
`wp.ps1 up/start`가 보이지 않는 대기 프로세스(`wsl sleep infinity`)로 WSL을 켜 두고, `down/reset`이 이를 종료한다.
PC를 다시 켰다면 `wp.ps1 start`를 한 번 실행한다.

## macOS / Linux
```bash
cd wordpress
# .env.local에 WP_DB_PASSWORD, WP_DB_ROOT_PASSWORD, WP_ADMIN_PASSWORD, WP_PUBLISHER_PASSWORD를 직접 만든다
docker compose --env-file .env.local up -d
docker compose --env-file .env.local run --rm -T wpcli   # 마지막 줄들에 WP_APP_PASSWORD가 출력된다
```

## 구성
- `docker-compose.yml`: WordPress 6(Apache) + MariaDB 11, 포트 8080, 사진 업로드 크기 64MB(`uploads.ini`)
- `setup.sh`: 사이트 설치, 고유주소(`/%postname%/`), 게시판별 카테고리(Sogang News / Sogang People / Research), 게시 전용 계정(편집자 권한)과 애플리케이션 비밀번호
- `wp.ps1`: 위 명령들을 모은 Windows용 스크립트
- 비밀번호 파일 `.env.local`은 자동 생성되며 git에 올라가지 않는다.
