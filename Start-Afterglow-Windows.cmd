@echo off
setlocal
title Afterglow Host
cd /d "%~dp0"

rem One-click developer/fallback launcher: uses bundled python-runtime\ if present,
rem otherwise verifies Python 3.10+, bootstraps .venv and Playwright Chromium,
rem resolves bundled bin\ffmpeg.exe without global PATH edits, and opens Host Console.

if exist "bin\ffmpeg.exe" set "AFTERGLOW_FFMPEG=%CD%\bin\ffmpeg.exe"

set "PYEXE="
if exist "python-runtime\python.exe" set "PYEXE=%CD%\python-runtime\python.exe"
if "%PYEXE%"=="" (
    where py >nul 2>nul && (
        py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PYEXE=py -3"
    )
)
if "%PYEXE%"=="" (
    where python >nul 2>nul && (
        python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul && set "PYEXE=python"
    )
)
if "%PYEXE%"=="" (
    echo Afterglow needs Python 3.10 or newer.
    echo Use the Afterglow-Setup-x64.exe installer, or install Python 3.10+ from python.org with "Add python.exe to PATH".
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo First run: creating Afterglow's private Python environment...
    %PYEXE% -m venv .venv
    if errorlevel 1 goto :fail
)

.venv\Scripts\python.exe -c "import av,numpy,keyring,playwright" >nul 2>nul
if errorlevel 1 (
    echo First run: installing Afterglow dependencies (this takes a few minutes)...
    .venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :fail
)

.venv\Scripts\python.exe -c "import sys;from pathlib import Path;from playwright.sync_api import sync_playwright;p=sync_playwright().start();ok=Path(p.chromium.executable_path).is_file();p.stop();sys.exit(0 if ok else 1)" >nul 2>nul
if errorlevel 1 (
    echo First run: downloading the private Chromium browser...
    .venv\Scripts\python.exe -m playwright install chromium
    if errorlevel 1 goto :fail
)

if exist "extensions\" (
    for /d %%D in ("extensions\*") do if exist "%%~fD\manifest.json" call :append_ext "%%~fD"
)

.venv\Scripts\python.exe -m C.companion window %*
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
echo Afterglow Host could not start. Run ".venv\Scripts\python.exe -m C.companion preflight" for details.
pause
exit /b 1
