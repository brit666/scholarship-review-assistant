#!/bin/sh
# Optional wrapper: checks Docker + .env, then runs compose. The plain command also works:
#   docker compose up -d --build
set -e
docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker and try again."; exit 1; }
[ -f .env ] || { echo "No .env file. Copy .env.example to .env and fill in the REQUIRED values."; exit 1; }
missing=""
for v in API_DOMAIN FRONTEND_ORIGINS ADMIN_EMAIL ADMIN_PASSWORD; do
  val=$(grep -E "^$v=" .env | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//')
  [ -n "$val" ] || missing="$missing $v"
done
[ -z "$missing" ] || { echo "Missing required values in .env:$missing"; exit 1; }
docker compose up -d --build
domain=$(grep -E "^API_DOMAIN=" .env | head -1 | cut -d= -f2- | sed 's/[[:space:]]*#.*$//')
echo "API URL: https://$domain"
echo "Put this line in frontend/config.js:  API_BASE_URL: \"https://$domain\""
