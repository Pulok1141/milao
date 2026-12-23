@echo off
rem Starts the Milao demo on Windows.
cd /d "%~dp0backend"
if exist .venv\Scripts\milao.exe goto start

echo Setting up. This happens once and takes a minute or two.
where uv >nul 2>nul
if not errorlevel 1 (
  uv sync --locked
  if errorlevel 1 goto failed
  goto start
)
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>nul
if errorlevel 1 (
  echo.
  echo Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add Python to PATH", then run this file again.
  pause
  exit /b 1
)
%PY% -m venv .venv
.venv\Scripts\python -m pip install --quiet --disable-pip-version-check -e .
if errorlevel 1 goto failed

:start
echo Your browser will open by itself. Close this window to stop Milao.
.venv\Scripts\milao serve --demo --open
pause
exit /b

:failed
echo The setup did not finish. Check your internet connection and run this file again.
pause
exit /b 1
