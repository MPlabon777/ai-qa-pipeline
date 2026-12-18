#!/usr/bin/env bash
# qa-ai demo for macOS / Linux: tests 3 practice websites, then explains every failure.
# Run:  bash run-demo.sh      (headless:  QA_DEMO_HEADLESS=1 bash run-demo.sh)
set -u
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python) || { echo "Install Python 3.11+ from https://www.python.org/downloads/"; exit 1; }
"$PY" -c "import sys; sys.exit(sys.version_info < (3, 11))" || { echo "Python 3.11 or newer is needed."; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
. .venv/bin/activate
echo "[1/4] Installing qa-ai and the test browser (first time only)..."
pip install --quiet --disable-pip-version-check -e ".[all]" && python -m playwright install chromium || exit 1
echo "[2/4] Running 45 tests (some fail on purpose - these sites have planted bugs)..."
if [ "${QA_DEMO_HEADLESS:-0}" = "1" ]; then export HEADED=0; else export HEADED=1 SLOWMO=200; fi
python -m pytest --ignore=tests/unit -v --tb=no -p no:warnings --junitxml=output/junit.xml
echo "[3/4] Explaining the failures and deciding the release verdict..."
python -m qa_ai triage output/junit.xml
echo "[4/4] Report: output/triage/triage_report.html"
{ command -v open >/dev/null && open output/triage/triage_report.html; } || { command -v xdg-open >/dev/null && xdg-open output/triage/triage_report.html; } || true
