@echo off
rem =============================================================================
rem Toolbox - one-command setup and start for Windows (Linux and macOS: start.sh)
rem
rem   start.bat           set up everything that is missing, build, start, wait until it answers
rem   start.bat stop      stop Toolbox (your data is kept)
rem   start.bat status    show the containers
rem   start.bat logs      follow the gateway log (Ctrl+C to leave)
rem   start.bat wheels    download the Python packages again, then start
rem
rem Needs only Docker Desktop. It never deletes your data and never replaces an existing .env.
rem =============================================================================
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"
set "PY_IMAGE=python:3.11-slim"
set "CMD=%~1"
if "%CMD%"=="" set "CMD=start"

rem --- 1. Docker ---------------------------------------------------------------
where docker >nul 2>nul
if errorlevel 1 (
  echo ERROR: Docker is not installed. Install Docker Desktop: https://docs.docker.com/desktop/setup/install/windows-install/
  exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo ERROR: Docker Desktop is not running. Start it, wait until it says "Engine running", then run start.bat again.
  exit /b 1
)
set "DC="
docker compose version >nul 2>nul
if not errorlevel 1 set "DC=docker compose"
if not defined DC (
  where docker-compose >nul 2>nul
  if not errorlevel 1 set "DC=docker-compose"
)
if not defined DC (
  echo ERROR: Docker Compose is missing. Update Docker Desktop.
  exit /b 1
)

if /i "%CMD%"=="stop" ( %DC% down & exit /b )
if /i "%CMD%"=="status" ( %DC% ps & exit /b )
if /i "%CMD%"=="logs" ( %DC% logs -f --tail 100 toolbox & exit /b )
if /i not "%CMD%"=="start" if /i not "%CMD%"=="wheels" (
  echo ERROR: Unknown command "%CMD%". Use: start.bat [start^|stop^|status^|logs^|wheels]
  exit /b 1
)

rem --- 2. .env: the Vault key and passwords (created ONCE, never replaced) -------
if exist ".env" (
  echo.
  echo ==^> Using the existing .env ^(never replaced^)
  goto env_done
)
echo.
echo ==^> Creating .env ^(Vault key + random passwords^)
set "SECRETS=%TEMP%\toolbox-secrets-%RANDOM%.txt"
docker run --rm %PY_IMAGE% python -c "import base64,os,secrets;print(base64.urlsafe_b64encode(os.urandom(32)).decode());print(secrets.token_urlsafe(24));print(secrets.token_urlsafe(24))" > "%SECRETS%"
if errorlevel 1 (
  echo ERROR: Could not run a small Python container to create the keys ^(no internet to pull %PY_IMAGE%?^).
  del "%SECRETS%" >nul 2>nul
  exit /b 1
)
set /a N=0
for /f "usebackq delims=" %%L in ("%SECRETS%") do (
  set /a N+=1
  set "S!N!=%%L"
)
del "%SECRETS%" >nul 2>nul
if not defined S3 (
  echo ERROR: Creating the keys failed. Run start.bat again.
  exit /b 1
)
> .env echo # Toolbox settings - created by start.bat. Git ignores this file. BACK IT UP.
>> .env echo # TOOLBOX_VAULT_KEY decrypts everything saved in the Vault: lose it and those secrets are gone; never change it later.
>> .env echo TOOLBOX_VAULT_KEY=!S1!
>> .env echo # Passwords of Toolbox's own Postgres and object storage ^(used inside Docker only^). Fixed once the data exists.
>> .env echo TOOLBOX_DB_PASSWORD=!S2!
>> .env echo TOOLBOX_S3_SECRET_KEY=!S3!
>> .env echo # Folder on this computer that Toolbox may read files from ^(Vault Data - Load files^). Mounted read-only.
>> .env echo TOOLBOX_DATA_DIR=./toolbox-data
>> .env echo # Web page port ^(http://localhost:8000^). Other settings: docs/runbook.md, "Settings you can change".
>> .env echo TOOLBOX_HOST_PORT=8000
echo     .env created. Keep a copy somewhere safe - it holds the Vault key.
:env_done
findstr /b /c:"TOOLBOX_DATA_DIR=" .env >nul 2>nul
if errorlevel 1 (
  >> .env echo.
  >> .env echo TOOLBOX_DATA_DIR=./toolbox-data
)

rem --- 3. Folders the containers mount -----------------------------------------
set "DATA_DIR=./toolbox-data"
for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"TOOLBOX_DATA_DIR=" .env') do set "DATA_DIR=%%B"
set "DATA_DIR=%DATA_DIR:/=\%"
if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"
for %%D in (models plugins certs sql-practice-content) do if not exist "%%D" mkdir "%%D"

rem --- 4. Python packages (wheelhouse\): the image build installs only from here --
set "NEED=0"
if /i "%CMD%"=="wheels" set "NEED=1"
if not exist "wheelhouse\*.whl" set "NEED=1"
if "%NEED%"=="0" if not exist "wheelhouse\.requirements.txt" (
  copy /y requirements.txt "wheelhouse\.requirements.txt" >nul
  echo     Keeping the existing wheelhouse\ ^(run start.bat wheels to download it again^).
)
if "%NEED%"=="0" (
  fc /b requirements.txt "wheelhouse\.requirements.txt" >nul 2>nul
  if errorlevel 1 set "NEED=1"
)
if "%NEED%"=="1" (
  echo.
  echo ==^> Downloading Python packages into wheelhouse\ ^(first time: a few minutes^)
  if exist wheelhouse.new rmdir /s /q wheelhouse.new
  docker run --rm -e PIP_DISABLE_PIP_VERSION_CHECK=1 -v "%CD%":/src -w /src %PY_IMAGE% pip wheel --prefer-binary --progress-bar off -r requirements.txt -w wheelhouse.new --timeout 120 --retries 15
  if errorlevel 1 (
    echo ERROR: Downloading the Python packages failed ^(internet connection?^). Run start.bat again - it starts over safely.
    exit /b 1
  )
  if exist wheelhouse rmdir /s /q wheelhouse
  move wheelhouse.new wheelhouse >nul
  copy /y requirements.txt "wheelhouse\.requirements.txt" >nul
  echo     Packages ready.
)

rem --- 5. Build and start -------------------------------------------------------
echo.
echo ==^> Building and starting Toolbox ^(first time: 10-30 minutes, later runs are quick^)
%DC% up -d --build
if errorlevel 1 (
  echo ERROR: Build or start failed - the messages above say why. Fix it and run start.bat again.
  exit /b 1
)

rem --- 6. Wait until the web page answers ----------------------------------------
set "PORT=8000"
for /f "tokens=1,* delims==" %%A in ('findstr /b /c:"TOOLBOX_HOST_PORT=" .env') do set "PORT=%%B"
echo.
echo ==^> Waiting for http://localhost:%PORT%
set /a TRIES=0
:wait
curl -fs -o nul http://127.0.0.1:%PORT%/healthz >nul 2>nul
if not errorlevel 1 goto ready
set /a TRIES+=1
if %TRIES% geq 100 (
  echo ERROR: Toolbox did not answer within 5 minutes. Look at: start.bat logs   and   start.bat status
  exit /b 1
)
ping -n 4 127.0.0.1 >nul
goto wait
:ready
echo.
echo ==^> Toolbox is running: http://localhost:%PORT%
echo     Stop: start.bat stop     Logs: start.bat logs     Update after git pull: start.bat
start "" http://localhost:%PORT%
exit /b 0
