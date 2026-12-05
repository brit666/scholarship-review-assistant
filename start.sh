#!/bin/sh
# Optional shortcut for Linux/Mac. The plain command does the same job:  docker compose up -d --build
# Checks Docker and .env, checks ports 80/443, starts the backend, waits until it is healthy, prints what to do next.
cd "$(dirname "$0")" || exit 1

fail() { echo "ERROR: $1"; exit 1; }

docker info >/dev/null 2>&1 || fail "Docker is not running. Start Docker (Docker Desktop on Mac) and try again."
[ -f .env ] || fail "No .env file. Run:  cp .env.example .env   then fill in the REQUIRED values (see README)."

getv() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//; s/^[[:space:]]*//; s/[[:space:]]*$//'; }

missing=""
for v in API_DOMAIN FRONTEND_ORIGINS ADMIN_EMAIL ADMIN_PASSWORD; do
  [ -n "$(getv $v)" ] || missing="$missing $v"
done
provider=$(getv AI_PROVIDER); [ -n "$provider" ] || provider=gemini
case "$provider" in
  gemini)     [ -n "$(getv GEMINI_API_KEY)" ] || missing="$missing GEMINI_API_KEY" ;;
  openrouter) for v in OPENROUTER_API_KEY OPENROUTER_MODEL; do [ -n "$(getv $v)" ] || missing="$missing $v"; done ;;
esac
# the admin credentials are only needed until the first admin exists, but are always accepted here
[ -z "$missing" ] || fail "Please fill in these values in .env:$missing"

# Ports 80 and 443 must be free (unless they are held by this very stack).
if [ -z "$(docker compose ps -q caddy 2>/dev/null)" ]; then
  for port in 80 443; do
    if (command -v ss >/dev/null 2>&1 && ss -ltn 2>/dev/null | grep -q ":$port ") ||
       (command -v lsof >/dev/null 2>&1 && lsof -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1); then
      fail "Port $port is already in use by another program. Stop it (for example a web server) and try again."
    fi
  done
fi

echo "Starting the backend (the first start downloads/builds images and can take several minutes)..."
if ! docker compose up -d --build; then
  echo; echo "Start-up failed. The setup step said:"; docker compose logs --no-color --tail 30 init
  fail "Fix the problem above (usually a value in .env), then run this again."
fi

echo "Waiting for the API to become healthy..."
i=0
until [ "$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q api)" 2>/dev/null)" = "healthy" ]; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { docker compose logs --no-color --tail 30 api; fail "The API did not become healthy. See the log above."; }
  sleep 5
done

domain=$(getv API_DOMAIN)
echo
echo "The backend is running."
echo "  API address:      https://$domain   (check https://$domain/healthz)"
echo "  Put this line in frontend/config.js:   API_BASE_URL: \"https://$domain\""
echo "If the address does not load yet, the HTTPS certificate may still be being issued: see README, Troubleshooting."
