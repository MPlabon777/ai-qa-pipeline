"""CLI:  python -m qa_ai generate <requirements> [--code]   |   python -m qa_ai triage <junit.xml>"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import testgen, triage


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="qa_ai", description="AI-assisted QA pipeline (Claude)")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="requirements doc -> test cases (+ pytest code)")
    g.add_argument("requirements", type=Path, help=".md / .txt / .docx / .pdf")
    g.add_argument("--out", type=Path, default=Path("output/testgen"))
    g.add_argument("--code", action="store_true", help="also write a pytest module to tests/generated/")
    g.add_argument("--tests-dir", type=Path, default=Path("tests"))

    t = sub.add_parser("triage", help="JUnit XML -> AI failure triage, Jira drafts/tickets, report")
    t.add_argument("junit", type=Path)
    t.add_argument("--out", type=Path, default=Path("output/triage"))
    t.add_argument("--create-jira", action="store_true", help="really create Jira issues (needs JIRA_* env)")
    t.add_argument("--notify", action="store_true", help="post summary to Slack/Teams webhook")
    t.add_argument("--fail-on-product-bug", action="store_true", help="exit 1 if any product bug is found (CI gate)")

    a = p.parse_args(argv)
    if a.cmd == "generate":
        testgen.generate(a.requirements, a.out, a.code, a.tests_dir)
        return 0
    if not a.junit.exists():
        print(f"[triage] {a.junit} not found - did the test step run?")
        return 2
    result, _ = triage.triage(a.junit, a.out, a.create_jira, a.notify)
    if a.fail_on_product_bug and any(x.category == "product_bug" for x in result.triages):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
