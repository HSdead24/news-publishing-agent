#!/usr/bin/env bash
# 시험용 WordPress 관리 (macOS / Linux / WSL 안). Windows PowerShell에서는 wp.ps1을 쓴다.
#
#   ./wordpress/wp.sh up       # 시작하고 최초 설정까지 (처음 한 번이면 충분)
#   ./wordpress/wp.sh start    # 이미 설정된 WordPress를 다시 시작
#   ./wordpress/wp.sh setup    # 설정만 다시 실행 (게시 비밀번호를 새로 발급)
#   ./wordpress/wp.sh status | logs | down | reset(데이터까지 삭제)
#
# 비밀번호는 wordpress/.env.local에 자동으로 만들어진다(git에 올라가지 않음).
set -euo pipefail
cd "$(dirname "$0")"
ENV_FILE=.env.local
ACTION="${1:-up}"

command -v docker >/dev/null 2>&1 || { echo "Docker를 찾을 수 없습니다. Docker를 설치하고 실행하세요. (Docker 없이 쓰려면 wordpress/README.md의 '다른 WordPress에 연결하기')" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker가 실행 중이 아닙니다. Docker를 먼저 시작하세요." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "'docker compose' 명령이 없습니다. Docker Compose v2가 필요합니다." >&2; exit 1; }

secret() { ( set +o pipefail; LC_ALL=C tr -dc 'A-Za-z0-9' < /dev/urandom | head -c 24 ); }
get() { grep "^$1=" "$ENV_FILE" 2>/dev/null | head -1 | cut -d= -f2- || true; }
set_kv() {  # 같은 키가 있으면 바꾸고 없으면 추가 (sed -i는 macOS/Linux가 달라 쓰지 않는다)
  local tmp; tmp="$(mktemp)"
  { grep -v "^$1=" "$ENV_FILE" 2>/dev/null || true; echo "$1=$2"; } > "$tmp"
  mv "$tmp" "$ENV_FILE"
}
ensure_env() {
  touch "$ENV_FILE"
  for k in WP_DB_PASSWORD WP_DB_ROOT_PASSWORD WP_ADMIN_PASSWORD WP_PUBLISHER_PASSWORD; do
    [ -n "$(get $k)" ] || set_kv "$k" "$(secret)"
  done
  [ -n "$(get WP_PORT)" ] || set_kv WP_PORT 8080
  [ -n "$(get WP_URL)" ] || set_kv WP_URL http://localhost:8080
  [ -n "$(get WP_ADMIN_USER)" ] || set_kv WP_ADMIN_USER admin
  [ -n "$(get WP_PUBLISHER_USER)" ] || set_kv WP_PUBLISHER_USER news-agent
}
dc() { docker compose --env-file "$ENV_FILE" "$@"; }

wait_site() {
  local url; url="$(get WP_URL)"
  echo "WordPress 응답을 기다리는 중: $url"
  for _ in $(seq 1 60); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url" || true)"
    [ -n "$code" ] && [ "$code" != "000" ] && return 0
    sleep 3
  done
  echo "WordPress가 시간 안에 시작되지 않았습니다. './wordpress/wp.sh logs'로 확인하세요." >&2
  return 1
}

run_setup() {
  dc up -d
  wait_site
  local out; out="$(dc run --rm -T wpcli)"
  echo "$out" | grep -v '^WP_APP_PASSWORD=' || true
  local pw; pw="$(echo "$out" | grep '^WP_APP_PASSWORD=' | tail -1 | cut -d= -f2-)"
  [ -n "$pw" ] || { echo "설정 스크립트가 게시용 비밀번호를 만들지 못했습니다. 위 출력을 확인하세요." >&2; exit 1; }
  set_kv WP_APP_PASSWORD "$pw"
  echo
  echo "== 프로젝트 .env에 아래 세 줄을 넣어 주세요 (비밀번호는 wordpress/.env.local에도 저장됨) =="
  echo "WP_BASE_URL=$(get WP_URL)"
  echo "WP_USER=$(get WP_PUBLISHER_USER)"
  echo "WP_APP_PASSWORD=$(get WP_APP_PASSWORD)"
  echo "관리자 화면: $(get WP_URL)/wp-admin  (계정 $(get WP_ADMIN_USER) / 비밀번호는 wordpress/.env.local의 WP_ADMIN_PASSWORD)"
}

ensure_env
case "$ACTION" in
  up|setup) run_setup ;;
  start)    dc up -d; wait_site; echo "WordPress가 실행 중입니다: $(get WP_URL)" ;;
  status)   dc ps ;;
  logs)     dc logs --tail 80 ;;
  down)     dc down ;;
  reset)    dc down -v; echo "데이터를 삭제했습니다. 다시 시작하려면 ./wordpress/wp.sh up" ;;
  *) echo "사용법: $0 up|start|setup|status|logs|down|reset" >&2; exit 2 ;;
esac
