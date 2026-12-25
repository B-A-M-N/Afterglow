@echo off
setlocal
title Afterglow Host
cd /d "%~dp0"

rem One-click developer/fallback launcher: uses bundled python-runtime\ if present,
rem otherwise verifies Python 3.10+, bootstraps .venv and Playwright Chromium,
rem resolves bundled bin\ffmpeg.exe without global PATH edits, and opens Host Console.

if exist "bin\ffmpeg.exe" set "AFTERGLOW_FFMPEG=%CD%\bin\ffmpeg.exe"

if defined AFTERGLOW_PYTHON goto :run_with_override

set "PYEXE="
set "PYARGS="
if exist "python-runtime\python.exe" set "PYEXE=%CD%\python-runtime\python.exe"
if not "%PYEXE%"=="" goto :have_py

where py >nul 2>nul
if errorlevel 1 goto :try_python
py -3 -c "import sys; sys.exit(0 if sys.version_info[0]*100+sys.version_info[1] >= 310 else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=py"
    set "PYARGS=-3"
)
if not "%PYEXE%"=="" goto :have_py

:try_python
where python >nul 2>nul
if errorlevel 1 goto :no_py
python -c "import sys; sys.exit(0 if sys.version_info[0]*100+sys.version_info[1] >= 310 else 1)" >nul 2>nul
if not errorlevel 1 (
    set "PYEXE=python"
    set "PYARGS="
)
if not "%PYEXE%"=="" goto :have_py

:no_py
echo Afterglow needs Python 3.10 or newer.
echo Use the Afterglow-Setup-x64.exe installer, or install Python 3.10+ from python.org with "Add python.exe to PATH".
pause
exit /b 1

:have_py
if not exist ".venv\Scripts\python.exe" (
    echo First run: creating Afterglow's private Python environment...
    "%PYEXE%" %PYARGS% -m venv .venv
    if errorlevel 1 goto :fail
)

.venv\Scripts\python.exe -c "import av,numpy,keyring,playwright" >nul 2>nul
if errorlevel 1 (
    echo First run: installing Afterglow dependencies - this takes a few minutes...
    .venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :fail
)

.venv\Scripts\python.exe -c "import sys;from pathlib import Path;from playwright.sync_api import sync_playwright;p=sync_playwright().start();ok=Path(p.chromium.executable_path).is_file();p.stop();sys.exit(0 if ok else 1)" >nul 2>nul
if errorlevel 1 (
    echo First run: downloading the private Chromium browser...
    .venv\Scripts\python.exe -m playwright install chromium
    if errorlevel 1 goto :fail
)

set "RUNPY=.venv\Scripts\python.exe"
goto :load_ext

:run_with_override
set "RUNPY=%AFTERGLOW_PYTHON%"

:load_ext
if exist "extensions\" (
    for /d %%D in ("extensions\*") do if exist "%%~fD\manifest.json" call :append_ext "%%~fD"
)

call "%RUNPY%" -m C.companion window %*
if errorlevel 1 goto :fail
exit /b 0

:append_ext
if "%AFTERGLOW_EXTENSIONS%"=="" (
    set "AFTERGLOW_EXTENSIONS=%~1"
) else (
    set "AFTERGLOW_EXTENSIONS=%AFTERGLOW_EXTENSIONS%;%~1"
)
exit /b 0

:fail
echo.
if defined RUNPY (
    echo Afterglow Host could not start. Run "%RUNPY%" -m C.companion preflight for details.
) else (
    echo Afterglow Host could not start. Run ".venv\Scripts\python.exe -m C.companion preflight" for details.
)
pause
exit /b 1
