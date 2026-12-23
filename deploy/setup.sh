#!/usr/bin/env bash
# Kisan Mitra for real use (demo mode off) on your own Linux server with Docker. Guide: docs/DEPLOY.md, section B.
#
#   bash deploy/setup.sh app.example.com    first run: writes .env with new secrets, builds, starts and checks
#   bash deploy/setup.sh up                 later (after git pull): rebuilds and restarts with the same .env
#   bash deploy/setup.sh sms                asks for your MSG91 key (not shown) and template id, then restarts
#   bash deploy/setup.sh key NAME           asks for DATA_GOV_IN_API_KEY or ANTHROPIC_API_KEY (not shown), then restarts
#   bash deploy/setup.sh env DOMAIN         only writes .env
# KM_TLS=0 leaves out the HTTPS container, for a server that already has its own proxy.
set -euo pipefail
cd "$(dirname "$0")/.."

say() { printf '%s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
secret() { head -c 96 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | cut -c1-48; }
value() { sed -n "s/^$1=//p" .env | tail -n 1; }

write_env() {
  local domain=${1:-}
  [[ $domain =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || die "give the domain name of this server, for example: bash deploy/setup.sh app.example.com"
  if [ -e .env ]; then
    say ".env is already here (domain: $(value DOMAIN)). It was left as it is."
    return
  fi
  (
    umask 077
    cat > .env <<EOF
# Written by deploy/setup.sh. Keep this file on the server only: it holds the passwords. All settings: .env.example
KM_DEMO_MODE=0
KM_REQUIRE_CONSENT=1
DOMAIN=$domain
# Only the HTTPS proxy on this machine can reach the app, and it says who is calling.
KM_BIND=127.0.0.1
KM_TRUST_PROXY=1
KM_COOKIE_SECURE=1
POSTGRES_PASSWORD=$(secret)
REDIS_PASSWORD=$(secret)
KM_SECRET=$(secret)
# Encrypts PAN, GSTIN and authenticator keys in the database. Keep a copy away from the database backups.
KM_DATA_KEYS=$(secret)
# Phone codes. Nobody can sign up until this is filled in: bash deploy/setup.sh sms
KM_SMS_PROVIDER=
MSG91_AUTH_KEY=
MSG91_TEMPLATE_ID=
# Live mandi prices, and the AI assistant (optional): bash deploy/setup.sh key NAME
DATA_GOV_IN_API_KEY=
ANTHROPIC_API_KEY=
EOF
  )
  say "Wrote .env with new passwords. Copy it somewhere safe: without it the database cannot be opened again."
}

check_env() {
  [ -f .env ] || die "there is no .env yet: run bash deploy/setup.sh your.domain"
  [ "$(value KM_DEMO_MODE)" = 0 ] || die "this .env has demo mode on or unset, which is a development setting. Move it away and run the setup with your domain."
  if [ -z "$(value KM_DATA_KEYS)" ]; then      # an .env from before these values were encrypted
    set_value KM_DATA_KEYS "$(secret)"
    say "Added KM_DATA_KEYS to .env: it encrypts PAN, GSTIN and authenticator keys. Copy it somewhere safe, away from the database backups."
  fi
  case "$(value KM_DEV_SMS)" in
    ''|0) ;;
    *) die "KM_DEV_SMS is on, which is a development setting: phone codes would not be sent to people. Remove that line from .env." ;;
  esac
}

compose() {
  if [ "${KM_TLS:-1}" = 0 ]; then docker compose "$@"; else docker compose --profile tls "$@"; fi
}

start() {
  check_env
  docker compose version >/dev/null 2>&1 || die "Docker with the Compose plugin is needed: https://docs.docker.com/engine/install/"
  compose up -d --build
  say "Waiting for the server..."
  local ready=0
  for _ in $(seq 1 60); do
    if compose exec -T kisan-mitra python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8800/readyz', timeout=3)" >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 2
  done
  if [ "$ready" != 1 ]; then
    compose logs --tail 40 kisan-mitra
    die "the server did not become ready; the lines above say why"
  fi
  compose exec -T kisan-mitra python -m server.settings_check
  say ""
  say "Running. Open https://$(value DOMAIN) (its DNS must point here, and ports 80 and 443 must be open)."
  [ -n "$(value KM_SMS_PROVIDER)" ] || say "Nobody can sign up yet: add your MSG91 account with  bash deploy/setup.sh sms"
  [ -n "$(value DATA_GOV_IN_API_KEY)" ] || say "No live prices yet: add your data.gov.in key with  bash deploy/setup.sh key DATA_GOV_IN_API_KEY"
  say "Daily backups: add to crontab -e    15 2 * * * cd $(pwd) && bash deploy/backup.sh >> backup.log 2>&1"
  say "Make yourself admin after signing up: docker compose exec kisan-mitra python scripts/make_admin.py <your phone>"
}

set_value() {
  local tmp
  tmp=$(umask 077 && mktemp .env.XXXXXX)
  grep -v "^$1=" .env > "$tmp" || true
  printf '%s=%s\n' "$1" "$2" >> "$tmp"
  mv "$tmp" .env
}

ask_hidden() {
  local answer
  read -rsp "$1 (not shown): " answer
  echo >&2
  [ -n "$answer" ] || die "nothing typed; nothing changed"
  printf '%s' "$answer"
}

case "${1:-}" in
  env) write_env "${2:-}" ;;
  up) start ;;
  sms)
    check_env
    key=$(ask_hidden 'MSG91 auth key')
    read -rp 'MSG91 OTP template id: ' template
    [ -n "$template" ] || die "no template id; nothing changed"
    set_value MSG91_AUTH_KEY "$key"
    set_value MSG91_TEMPLATE_ID "$template"
    set_value KM_SMS_PROVIDER msg91
    start ;;
  key)
    case "${2:-}" in
      DATA_GOV_IN_API_KEY|ANTHROPIC_API_KEY) ;;
      *) die "which key? DATA_GOV_IN_API_KEY or ANTHROPIC_API_KEY" ;;
    esac
    check_env
    key=$(ask_hidden "$2")
    set_value "$2" "$key"
    start ;;
  '') die "give the domain name of this server, for example: bash deploy/setup.sh app.example.com" ;;
  *) write_env "$1"; start ;;
esac
