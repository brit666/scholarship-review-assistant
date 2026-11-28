@echo off
REM Optional wrapper: checks Docker + .env, then runs compose. The plain command also works:
REM   docker compose up -d --build
docker info >nul 2>&1
if errorlevel 1 (
  echo Docker is not running. Start Docker Desktop and try again.
  exit /b 1
)
if not exist .env (
  echo No .env file. Copy .env.example to .env and fill in the REQUIRED values.
  exit /b 1
)
docker compose up -d --build
echo Done. Your API URL is https://YOUR_API_DOMAIN  (the API_DOMAIN value in .env)
echo Put this in frontend\config.js:  API_BASE_URL: "https://YOUR_API_DOMAIN"
