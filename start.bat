@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title TubeKarigar
set "PYTHONUTF8=1"
set "UV_CACHE_DIR=%~dp0.cache\uv"
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" (
  "%PY%" -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
  if not errorlevel 1 goto packages
  echo   The old setup does not work on this computer any more. Making a new one...
  rmdir /s /q .venv
)
echo.
echo   Setting up TubeKarigar for the first time. This takes a few minutes.
echo.
where uv >nul 2>nul
if not errorlevel 1 (
  uv venv --python 3.12 .venv
  if exist "%PY%" goto packages
)
for %%P in ("py -3.13" "py -3.12" "py -3.14" "py -3" "python") do (
  %%~P -c "import sys; sys.exit(not (3, 12) <= sys.version_info < (3, 15))" >nul 2>nul
  if not errorlevel 1 (
    %%~P -m venv .venv
    if exist "%PY%" goto packages
  )
)
echo   TubeKarigar needs Python 3.12, 3.13 or 3.14, and it was not found.
echo.
echo   1. Get it from https://www.python.org/downloads/windows/
echo   2. Tick "Add python.exe to PATH" while installing.
echo   3. Open start.bat again.
echo.
pause
exit /b 1

:packages
fc /b requirements.txt .venv\installed.txt >nul 2>nul
if not errorlevel 1 goto run
echo   Installing what TubeKarigar needs...
where uv >nul 2>nul
if not errorlevel 1 (
  uv pip install --python "%PY%" -r requirements.txt
) else (
  "%PY%" -m pip install --disable-pip-version-check -r requirements.txt
)
if errorlevel 1 (
  echo.
  echo   The installation did not finish. The lines above say why.
  echo   Most often the internet connection was interrupted: open start.bat again.
  echo.
  pause
  exit /b 1
)
copy /y requirements.txt .venv\installed.txt >nul

:run
"%PY%" -m tubekarigar %*
if errorlevel 1 pause
