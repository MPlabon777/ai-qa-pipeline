@echo off
setlocal
title qa-ai demo
cd /d "%~dp0"
echo ============================================================
echo   qa-ai demo: tests 3 practice websites, then explains every
echo   failure and gives a release verdict. Takes about 5 minutes.
echo ============================================================
echo.

where python >nul 2>nul
if errorlevel 1 goto :nopython
python -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 goto :oldpython

echo [1/4] Installing qa-ai and the test browser (first time only, a few minutes)...
python -m pip install --quiet --disable-pip-version-check --no-warn-script-location -e ".[all]"
if errorlevel 1 goto :failed
python -m playwright install chromium
if errorlevel 1 goto :failed

echo.
echo [2/4] Running 45 tests. A browser window opens - watch it click through the sites.
echo       Some tests FAIL on purpose: these sites were built with bugs for practice.
set HEADED=1
set SLOWMO=200
if "%QA_DEMO_HEADLESS%"=="1" set HEADED=0
if "%QA_DEMO_HEADLESS%"=="1" set SLOWMO=0
python -m pytest --ignore=tests/unit -v --tb=no -p no:warnings --junitxml=output\junit.xml

echo.
echo [3/4] Explaining the failures and deciding the release verdict...
python -m qa_ai triage output\junit.xml
if errorlevel 2 goto :failed

echo.
echo [4/4] Opening the report: output\triage\triage_report.html
if not "%QA_DEMO_NOOPEN%"=="1" start "" "output\triage\triage_report.html"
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
echo Something went wrong - see the messages above. Check your internet connection and try again.

:end
echo.
if not "%QA_DEMO_NOPAUSE%"=="1" pause
