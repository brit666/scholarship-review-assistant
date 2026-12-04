@echo off
REM Optional shortcut for Windows (plain cmd, no PowerShell). The plain command does the same job:
REM   docker compose up -d --build
setlocal EnableDelayedExpansion
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
  echo ERROR: Docker is not running. Start Docker Desktop and try again.
  exit /b 1
)
if not exist .env (
  echo ERROR: No .env file. Run:  copy .env.example .env   then fill in the REQUIRED values ^(see README^).
  exit /b 1
)

set "MISSING="
for %%V in (API_DOMAIN FRONTEND_ORIGINS ADMIN_EMAIL ADMIN_PASSWORD) do call :need %%V
set "PROVIDER=gemini"
call :getv AI_PROVIDER
if not "!VAL!"=="" set "PROVIDER=!VAL!"
if /i "!PROVIDER!"=="gemini" call :need GEMINI_API_KEY
if /i "!PROVIDER!"=="openrouter" ( call :need OPENROUTER_API_KEY & call :need OPENROUTER_MODEL )
if not "!MISSING!"=="" (
  echo ERROR: Please fill in these values in .env:!MISSING!
  exit /b 1
)

REM ports 80 and 443 must be free unless this stack already holds them
set "OURS="
for /f %%i in ('docker compose ps -q caddy 2^>nul') do set "OURS=%%i"
if "!OURS!"=="" (
  for %%P in (80 443) do (
    netstat -ano | findstr /R /C:":%%P .*LISTENING" >nul
    if not errorlevel 1 (
      echo ERROR: Port %%P is already in use by another program. Stop it ^(for example IIS or another web server^) and try again.
      exit /b 1
    )
  )
)

echo Starting the backend. The first start builds images and can take several minutes...
docker compose up -d --build
if errorlevel 1 (
  echo.
  echo Start-up failed. The setup step said:
  docker compose logs --no-color --tail 30 init
  echo ERROR: Fix the problem above ^(usually a value in .env^), then run this again.
  exit /b 1
)

echo Waiting for the API to become healthy...
set /a TRIES=0
:wait
set "API="
for /f %%i in ('docker compose ps -q api') do set "API=%%i"
set "HEALTH="
for /f %%h in ('docker inspect -f "{{.State.Health.Status}}" !API! 2^>nul') do set "HEALTH=%%h"
if "!HEALTH!"=="healthy" goto ready
set /a TRIES+=1
if !TRIES! GEQ 60 (
  docker compose logs --no-color --tail 30 api
  echo ERROR: The API did not become healthy. See the log above.
  exit /b 1
)
timeout /t 5 /nobreak >nul
goto wait

:ready
call :getv API_DOMAIN
echo.
echo The backend is running.
echo   API address:     https://!VAL!   ^(check https://!VAL!/healthz^)
echo   Put this line in frontend\config.js:   API_BASE_URL: "https://!VAL!"
echo If the address does not load yet, the HTTPS certificate may still be issuing: see README, Troubleshooting.
exit /b 0

:getv
set "VAL="
for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b /c:"%~1=" .env`) do set "VAL=%%b"
REM drop a trailing comment and surrounding spaces
if defined VAL for /f "tokens=1 delims=#" %%c in ("!VAL!") do set "VAL=%%c"
if defined VAL for /f "tokens=* delims= " %%d in ("!VAL!") do set "VAL=%%d"
if defined VAL call :trim
exit /b 0

:trim
if "!VAL:~-1!"==" " ( set "VAL=!VAL:~0,-1!" & goto trim )
exit /b 0

:need
call :getv %~1
if "!VAL!"=="" set "MISSING=!MISSING! %~1"
exit /b 0
