#!/bin/sh
# 시험용 WordPress 최초 설정. 여러 번 실행해도 안전하다(이미 있는 것은 건너뜀).
# 단, 게시용 애플리케이션 비밀번호는 실행할 때마다 새로 만들어 이전 것은 폐기한다.
set -eu
cd /var/www/html

echo "[setup] WordPress 파일과 DB 준비를 기다리는 중..."
i=0
until [ -f wp-config.php ] && wp db query "SELECT 1" >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -gt 90 ] && { echo "[setup] 준비 시간 초과"; exit 1; }
  sleep 2
done

if ! wp core is-installed >/dev/null 2>&1; then
  echo "[setup] WordPress 설치"
  wp core install --url="$WP_URL" --title="Sogang University English News (Test)" \
    --admin_user="$WP_ADMIN_USER" --admin_password="$WP_ADMIN_PASSWORD" \
    --admin_email="$WP_ADMIN_EMAIL" --skip-email
fi

wp option update timezone_string "Asia/Seoul" >/dev/null
wp option update blogdescription "시험용 영문 기사 게시 사이트 (공모전 데모)" >/dev/null
wp rewrite structure '/%postname%/' >/dev/null
wp rewrite flush --hard >/dev/null 2>&1 || true

# 기사 게시판별 카테고리
ensure_cat() {
  slug="$1"; name="$2"
  if ! wp term get category "$slug" --by=slug >/dev/null 2>&1; then
    wp term create category "$name" --slug="$slug" >/dev/null
    echo "[setup] 카테고리 생성: $name"
  fi
}
ensure_cat news "Sogang News"
ensure_cat people "Sogang People"
ensure_cat research "Research"

# 게시 전용 계정 (글·미디어 작성 권한만)
if ! wp user get "$WP_PUBLISHER_USER" >/dev/null 2>&1; then
  wp user create "$WP_PUBLISHER_USER" "$WP_PUBLISHER_USER@example.local" --role=editor \
    --user_pass="$WP_PUBLISHER_PASSWORD" >/dev/null
  echo "[setup] 게시 계정 생성: $WP_PUBLISHER_USER"
fi

# 이전에 만든 같은 이름의 애플리케이션 비밀번호는 폐기하고 새로 만든다
for uuid in $(wp user application-password list "$WP_PUBLISHER_USER" --fields=uuid,name --format=csv | grep ',news-agent$' | cut -d, -f1); do
  wp user application-password delete "$WP_PUBLISHER_USER" "$uuid" >/dev/null
done
APP_PW=$(wp user application-password create "$WP_PUBLISHER_USER" news-agent --porcelain)

echo "[setup] 완료"
echo "WP_BASE_URL=$WP_URL"
echo "WP_USER=$WP_PUBLISHER_USER"
echo "WP_APP_PASSWORD=$APP_PW"
