@echo off
setlocal
title qa-ai - check my test results
cd /d "%~dp0"
rem Drag a JUnit XML test-results file onto this file (or run: check-my-results.bat path\to\results.xml)
if "%~1"=="" (
  echo Drag your test results file ^(a .xml JUnit report^) onto check-my-results.bat
  echo Ask your developers for it: most test tools can write one, e.g. "pytest --junitxml=results.xml".
  pause
  exit /b 2
)
where qa-ai >nul 2>nul
if errorlevel 1 (
  echo Installing qa-ai first...
  python -m pip install --quiet --disable-pip-version-check --no-warn-script-location -e ".[docx,pdf]"
)
python -m qa_ai triage "%~1" --out output\my-results
if errorlevel 2 (
  echo Could not read that file - is it a JUnit XML test report?
  if not "%QA_DEMO_NOPAUSE%"=="1" pause
  exit /b 2
)
if not "%QA_DEMO_NOOPEN%"=="1" start "" "output\my-results\triage_report.html"
if not "%QA_DEMO_NOPAUSE%"=="1" pause
