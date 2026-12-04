#!/usr/bin/env bash
# 서강 기사 편집실을 한 번에 실행한다 (macOS·Linux). Windows는 run.ps1을 쓴다. 자세한 안내는 docs/run.md.
#   bash run.sh             .env 설정대로 실행 (API_MODE=live면 실제 수집·번역·게시)
#   bash run.sh sample      샘플 모드 (API 키 없이 화면 확인)
#   bash run.sh --desktop   플로팅 창(Electron)도 함께 실행 (sample과 같이 쓸 수 있음)
#   bash run.sh --no-open   브라우저를 자동으로 열지 않음
#   bash run.sh --stop-wp   Ctrl+C로 끌 때 WordPress도 함께 끔 (데이터·게시용 비밀번호는 유지)
# Ctrl+C 한 번으로 API 서버·웹앱·플로팅 창을 모두 끈다. --stop-wp가 없으면 WordPress는 켜 둔다.
set -euo pipefail
cd "$(dirname "$0")"

MODE=""
DESKTOP=0
OPEN_BROWSER=1
STOP_WP=0
for arg in "$@"; do
  case "$arg" in
    sample|live) MODE="$arg" ;;
    --desktop) DESKTOP=1 ;;
    --no-open) OPEN_BROWSER=0 ;;
    --stop-wp) STOP_WP=1 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "알 수 없는 옵션: $arg  (사용법: bash run.sh --help)" >&2; exit 2 ;;
  esac
done

# .env에서 비밀이 아닌 설정값 하나만 읽는다 (환경변수가 있으면 그것이 우선)
env_value() {
  local v="${!1:-}"
  if [ -z "$v" ] && [ -f .env ]; then
    v="$(grep -E "^$1=" .env | tail -1 | cut -d= -f2- | sed -e 's/[[:space:]]*#.*$//' -e 's/^["'\'']//' -e 's/["'\'']$//' || true)"
  fi
  echo "$v"
}
fail() { echo "[run] $*" >&2; exit 1; }
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }  # 접속되면 이미 누가 쓰는 중
wait_url() {  # wait_url <주소> <최대 초> <확인할 PID>
  local i=0
  until curl -s -o /dev/null --max-time 2 "$1"; do
    kill -0 "$3" 2>/dev/null || return 1
    i=$((i + 1)); [ "$i" -ge "$2" ] && return 1
    sleep 1
  done
}

# ── 준비 확인 ─────────────────────────────────────────
[ -x .venv/bin/python ] || fail "가상환경(.venv)이 없습니다. docs/run.md의 '처음 한 번 준비'를 먼저 진행하세요."
command -v node >/dev/null 2>&1 || fail "Node.js를 찾을 수 없습니다. Node.js 22.12 이상을 설치하세요."
[ -f .env ] || echo "[run] .env가 없습니다. 샘플 모드가 아니면 cp .env.example .env 후 값을 채우세요."

[ -n "$MODE" ] && export API_MODE="$MODE"
MODE="$(env_value API_MODE | tr '[:upper:]' '[:lower:]')"
MODE="${MODE:-live}"
API_PORT="$(env_value API_PORT)"; API_PORT="${API_PORT:-8000}"
WEB_PORT=5173
export API_PORT
API_URL="http://127.0.0.1:$API_PORT"
WEB_URL="http://127.0.0.1:$WEB_PORT"

port_busy "$API_PORT" && fail "포트 ${API_PORT}를 이미 사용 중입니다. 다른 터미널의 API 서버를 끄거나 lsof -iTCP:${API_PORT} 로 확인하세요."
port_busy "$WEB_PORT" && fail "포트 ${WEB_PORT}를 이미 사용 중입니다. 다른 터미널의 웹앱을 끄거나 lsof -iTCP:${WEB_PORT} 로 확인하세요."

for app in webapp electron; do
  [ "$app" = electron ] && [ "$DESKTOP" = 0 ] && continue
  if [ ! -d "$app/node_modules" ]; then
    echo "[run] $app 패키지를 설치합니다 (처음 한 번)"
    npm --prefix "$app" ci
  fi
done

# live 모드면 시험용 WordPress가 켜져 있는지 보고, 설치된 적이 있으면 다시 켠다 (비밀번호는 바뀌지 않음)
if [ "$MODE" = live ]; then
  WP_URL="$(env_value WP_BASE_URL)"
  if [ -z "$WP_URL" ]; then
    echo "[run] 주의: .env에 WP_BASE_URL이 없어 게시 기능을 쓸 수 없습니다."
  elif ! curl -s -o /dev/null --max-time 3 "$WP_URL"; then
    if [ -f wordpress/.env.local ] && docker info >/dev/null 2>&1; then
      echo "[run] WordPress가 꺼져 있어 다시 켭니다"
      bash wordpress/wp.sh start || echo "[run] 주의: WordPress를 켜지 못했습니다. 게시는 실패합니다."
    else
      echo "[run] 주의: WordPress($WP_URL)에 연결되지 않습니다. 게시하려면 Docker를 켜고 bash wordpress/wp.sh start"
    fi
  fi
fi

# ── 실행 ──────────────────────────────────────────────
PIDS=()
kill_tree() {
  local child
  for child in $(pgrep -P "$1" 2>/dev/null); do kill_tree "$child"; done
  kill "$1" 2>/dev/null || true
}
cleanup() {
  trap - EXIT INT TERM
  echo
  echo "[run] 종료합니다"
  for pid in "${PIDS[@]:-}"; do [ -n "$pid" ] && kill_tree "$pid"; done
  wait 2>/dev/null || true
  # --stop-wp: WordPress도 끈다. 한 번도 설치하지 않았으면(.env.local 없음) 건드리지 않는다
  if [ "$STOP_WP" = 1 ] && [ -f wordpress/.env.local ]; then
    if docker info >/dev/null 2>&1; then
      echo "[run] WordPress를 끕니다 (데이터·비밀번호 유지, 잠시 기다리세요)"
      bash wordpress/wp.sh down || echo "[run] 주의: WordPress를 끄지 못했습니다. bash wordpress/wp.sh down 을 직접 실행하세요."
    else
      echo "[run] Docker가 꺼져 있어 WordPress도 이미 꺼져 있습니다."
    fi
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

echo "[run] API 서버 시작 ($MODE 모드) → $API_URL"
.venv/bin/python -m api &
API_PID=$!
PIDS+=("$API_PID")
wait_url "$API_URL/health" 60 "$API_PID" || fail "API 서버가 시작되지 않았습니다. 위 오류 메시지를 확인하세요."

echo "[run] 웹앱 시작 → $WEB_URL"
VITE_API_URL="$API_URL" npm --prefix webapp run dev &
WEB_PID=$!
PIDS+=("$WEB_PID")
wait_url "$WEB_URL" 60 "$WEB_PID" || fail "웹앱이 시작되지 않았습니다. 위 오류 메시지를 확인하세요."

if [ "$DESKTOP" = 1 ]; then
  echo "[run] 플로팅 창 시작"
  EDITORIAL_API_URL="$API_URL" EDITORIAL_WEB_URL="$WEB_URL" npm --prefix electron start &
  PIDS+=("$!")
fi

if [ "$OPEN_BROWSER" = 1 ]; then
  if command -v open >/dev/null 2>&1; then open "$WEB_URL"
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$WEB_URL" >/dev/null 2>&1 || true
  fi
fi

echo
echo "=================================================="
echo " 서강 기사 편집실 실행 중 ($MODE 모드)"
echo "   웹앱      $WEB_URL"
echo "   API 서버  $API_URL  (상태: $API_URL/health)"
echo " 끄려면 이 터미널에서 Ctrl+C$( [ "$STOP_WP" = 1 ] && echo " (WordPress도 함께 끔)")"
echo "=================================================="

# API 서버나 웹앱 중 하나가 멈추면 나머지도 정리한다 (플로팅 창은 ×로 따로 닫아도 됨)
while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WEB_PID" 2>/dev/null; do
  sleep 2
done
fail "API 서버 또는 웹앱이 종료되어 나머지도 끕니다. 위 메시지를 확인하세요."
