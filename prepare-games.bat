@echo off
rem RenPy-Vita: prepare your Ren'Py games on this PC before playing them on
rem the Vita (Windows; on Linux and macOS use prepare-games.sh).
rem
rem   Double-click it and drag game folders into the window, or drag game
rem   folders (or the folder holding them) onto this file.
rem
rem Converts the games' movies for the Vita's video chip and does the slow
rem first-start work of Ren'Py 7 games, into RenPy-Vita-cache\ (copy what is
rem inside it into ux0:data/RenPy-Vita/cache/ on the Vita). The games' own
rem files are only read. Python 3 is used from this PC, or downloaded once
rem from python.org into .renpy-vita-tools\ when there is none; the rest is
rem downloaded by tools\prepare_games.py (see there).

setlocal EnableExtensions
title RenPy-Vita - game preparation
set "HERE=%~dp0"
set "TOOLS=%HERE%.renpy-vita-tools"
if defined RENPY_VITA_TOOLS_DIR set "TOOLS=%RENPY_VITA_TOOLS_DIR%"

rem python.org's embeddable Python 3.12.10 for 64-bit Windows.
set "PY_URL=https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
set "PY_SHA256=4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
set "PY_CHECK=import sys, ssl, zlib, tarfile, ctypes; sys.exit(0 if sys.version_info >= (3, 8) else 1)"

set "PY="
if exist "%TOOLS%\python\python.exe" (
    "%TOOLS%\python\python.exe" -c "%PY_CHECK%" >nul 2>&1 && set PY="%TOOLS%\python\python.exe"
)
if not defined PY (
    py -3 -c "%PY_CHECK%" >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
    rem Not the Microsoft Store's "python" shortcut: it fails this check.
    python -c "%PY_CHECK%" >nul 2>&1 && set "PY=python"
)
if not defined PY call :get_python
if not defined PY goto :failed

%PY% "%HERE%tools\prepare_games.py" %*
exit /b %errorlevel%


:get_python
echo.
echo   Python 3 is needed: downloading a private copy from python.org (11 MB)...
if not exist "%TOOLS%\downloads" mkdir "%TOOLS%\downloads" || exit /b 1
set "ZIP=%TOOLS%\downloads\python-3.12.10-embed-amd64.zip"
set "PYDIR=%TOOLS%\python"
if exist "%ZIP%" del /q "%ZIP%"
curl.exe -fL --progress-bar -o "%ZIP%" "%PY_URL%" 2>nul
if not exist "%ZIP%" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri $env:PY_URL -OutFile $env:ZIP"
)
if not exist "%ZIP%" (
    echo   Could not download Python. Check the internet connection and try again.
    exit /b 1
)
set "HASH="
for /f "skip=1 delims=" %%H in ('certutil -hashfile "%ZIP%" SHA256') do if not defined HASH set "HASH=%%H"
set "HASH=%HASH: =%"
if /i not "%HASH%"=="%PY_SHA256%" (
    del /q "%ZIP%"
    echo   The Python download is not the expected file; it was deleted. Try again later.
    exit /b 1
)
if exist "%PYDIR%" rmdir /s /q "%PYDIR%"
mkdir "%PYDIR%"
tar.exe -xf "%ZIP%" -C "%PYDIR%" 2>nul
if not exist "%PYDIR%\python.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:ZIP -DestinationPath $env:PYDIR -Force"
)
del /q "%ZIP%"
"%PYDIR%\python.exe" -c "%PY_CHECK%" >nul 2>&1 || (
    echo   The downloaded Python does not run on this PC.
    exit /b 1
)
set PY="%PYDIR%\python.exe"
echo   Python ready.
exit /b 0


:failed
echo.
echo   Python 3 could not be set up, so nothing was prepared.
echo   You can install Python from https://www.python.org/downloads/ and run this again.
echo.
pause
exit /b 1
