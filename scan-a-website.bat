@echo off
setlocal
title qa-ai - scan a website
cd /d "%~dp0"
echo ============================================================
echo   qa-ai scan: checks a website for broken pages and links,
echo   missing images, phone layout, accessibility and search
echo   basics, then gives a verdict and a report. Read-only: it
echo   never fills in forms, logs in or buys anything.
echo ============================================================
echo.
echo Only scan websites you own or have permission to test.
echo.

where python >nul 2>nul
if errorlevel 1 goto :nopython
python -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 goto :oldpython

set "SITE=%~1"
if "%SITE%"=="" set /p "SITE=Website address (for example https://example.com): "
if "%SITE%"=="" goto :end

echo.
echo [1/3] Installing qa-ai and the test browser (first time only, a few minutes)...
python -m pip install --quiet --disable-pip-version-check --no-warn-script-location -e ".[scan]"
if errorlevel 1 goto :failed
python -m playwright install chromium
if errorlevel 1 goto :failed

echo.
echo [2/3] Scanning "%SITE%" (up to 20 pages, about 2 minutes)...
python -m qa_ai scan "%SITE%" --out output\scan
if errorlevel 2 goto :failed

echo.
echo [3/3] Opening the report: output\scan\triage_report.html
if not "%QA_DEMO_NOOPEN%"=="1" start "" "output\scan\triage_report.html"
echo Done.
goto :end

:nopython
echo Python is not installed (or not on PATH).
echo Install Python 3.11 or newer from https://www.python.org/downloads/
echo IMPORTANT: on the first installer screen tick "Add python.exe to PATH". Then run this file again.
if not "%QA_DEMO_NOOPEN%"=="1" start "" https://www.python.org/downloads/
goto :end

:oldpython
echo Your Python is older than 3.11. Install a newer one from https://www.python.org/downloads/
goto :end

:failed
echo.
echo Something went wrong - see the messages above. Check the address and your internet connection.

:end
echo.
if not "%QA_DEMO_NOPAUSE%"=="1" pause
