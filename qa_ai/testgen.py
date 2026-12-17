"""AI test generator: requirements document -> test cases (JSON/CSV/Markdown) + pytest automation."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from . import llm
from .schemas import GeneratedTestFile, TestCase, TestSuite

SYSTEM_CASES = """You are a senior SDET. Turn the requirements into a complete, de-duplicated manual test suite.
Cover every acceptance criterion with at least one positive case, then add negative, edge, boundary,
security and accessibility cases where they make sense. Steps must be concrete and executable by a
tester who has never seen the app. Use ids TC-001, TC-002, ... Put ambiguities in coverage_gaps."""

SYSTEM_CODE = """You are a senior SDET writing Python Playwright (sync API) + pytest tests.
Rules:
- Use ONLY the page objects and fixtures shown to you; do not invent selectors or methods that are not in them.
- Use the `page` and `base_url` fixtures from conftest.py. No pytest-playwright plugin.
- One test function per automatable test case, named test_<tc_id_lowercase>_<short_name>, with the
  TC id and title in its docstring. Mark them @pytest.mark.ai_generated.
- Skip (pytest.skip with a reason) any case the page objects cannot express, instead of guessing.
Return a complete, importable pytest module."""


# ---------------------------------------------------------------- input
def read_requirements(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".docx":
        import docx

        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs if p.text.strip())
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:  # pragma: no cover
            raise SystemExit("PDF input needs `pip install pypdf`") from e
        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8-sig")


def _feature_name(text: str, path: Path) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return (m.group(1) if m else path.stem).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40] or "feature"


# ---------------------------------------------------------------- offline fallback
def _offline_suite(text: str, feature: str) -> TestSuite:
    """Deterministic rule-based generator so the pipeline works without an API key."""
    bullet = r"^\s*(?:[-*]|\d+[.)])?\s*(?:AC\s?\d+\s*[:.)-])?\s*"
    criteria = [
        re.sub(bullet, "", line).strip()
        for line in text.splitlines()
        if re.match(r"^\s*(?:[-*]|\d+[.)]|AC\s?\d+\s*[:.)-])\s*\S", line)
    ]
    cases: list[TestCase] = []

    def add(kind, prio, ref, title, steps, expected):
        cases.append(
            TestCase(
                id=f"TC-{len(cases) + 1:03d}", title=title, type=kind, priority=prio,
                requirement_ref=ref, preconditions="User is on the application under test",
                steps=steps, expected_result=expected, automatable=True,
            )
        )

    for i, crit in enumerate(criteria, 1):
        ref = f"AC-{i}"
        add("positive", "P1", ref, f"Verify: {crit[:70]}",
            [f"Set up the data/state needed for: {crit}", "Perform the action described", "Observe the result"],
            f"System behaves as specified: {crit}")
        add("negative", "P2", ref, f"Invalid input / unhappy path for: {crit[:55]}",
            ["Repeat the action with missing or invalid input", "Observe validation"],
            "A clear error is shown and no invalid data is saved")
        if re.search(r"\d|min|max|limit|at least|up to|length|price|quantity", crit, re.I):
            add("boundary", "P2", ref, f"Boundary values for: {crit[:60]}",
                ["Test the value just below, at, and just above each limit"],
                "Values inside the limit are accepted; values outside are rejected")
    return TestSuite(
        feature=feature,
        summary=f"[offline mode] {len(cases)} rule-based cases from {len(criteria)} criteria. "
                "Set ANTHROPIC_API_KEY for AI-generated cases.",
        test_cases=cases,
        coverage_gaps=["Offline mode cannot detect ambiguous requirements - run with Claude for gap analysis."],
    )


def _offline_code(suite: TestSuite) -> GeneratedTestFile:
    lines = [
        f'"""Test skeletons for "{suite.feature}" (offline mode - set ANTHROPIC_API_KEY for runnable tests)."""',
        "import pytest", "", "",
    ]
    for tc in suite.test_cases:
        name = f"test_{tc.id.lower().replace('-', '_')}_{_slug(tc.title)[:30]}"
        lines += [
            "@pytest.mark.ai_generated",
            f"def {name}(page, base_url):",
            f'    """{tc.id}: {tc.title.replace(chr(34), chr(39))}"""',
            *[f"    # Step {n}: {s}" for n, s in enumerate(tc.steps, 1)],
            f"    # Expected: {tc.expected_result}",
            '    pytest.skip("Skeleton generated in offline mode")',
            "", "",
        ]
    return GeneratedTestFile(filename=f"test_{_slug(suite.feature)}_generated.py",
                             code="\n".join(lines), notes="offline skeletons")


# ---------------------------------------------------------------- outputs
def _write_outputs(suite: TestSuite, out: Path) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    slug = _slug(suite.feature)
    paths = {
        "json": out / f"{slug}_cases.json",
        "csv": out / f"{slug}_jira_import.csv",
        "md": out / f"{slug}_cases.md",
    }
    paths["json"].write_text(suite.model_dump_json(indent=2), encoding="utf-8")

    with paths["csv"].open("w", newline="", encoding="utf-8") as f:  # Jira / Xray / Zephyr CSV import
        w = csv.writer(f)
        w.writerow(["Summary", "Issue Type", "Priority", "Labels", "Description"])
        prio = {"P1": "High", "P2": "Medium", "P3": "Low"}
        for tc in suite.test_cases:
            steps = "\n".join(f"# {s}" for s in tc.steps)
            desc = (f"*Requirement:* {tc.requirement_ref}\n*Preconditions:* {tc.preconditions}\n"
                    f"*Steps:*\n{steps}\n*Expected:* {tc.expected_result}")
            w.writerow([f"{tc.id} {tc.title}", "Test", prio[tc.priority], f"ai-generated {tc.type}", desc])

    md = [f"# {suite.feature}", "", suite.summary, "",
          "| ID | Type | Priority | Title | Requirement |", "|---|---|---|---|---|"]
    md += [f"| {t.id} | {t.type} | {t.priority} | {t.title} | {t.requirement_ref} |" for t in suite.test_cases]
    if suite.coverage_gaps:
        md += ["", "## Coverage gaps / questions for the PO", *[f"- {g}" for g in suite.coverage_gaps]]
    paths["md"].write_text("\n".join(md) + "\n", encoding="utf-8")
    return paths


def _page_object_context(pages_dir: Path) -> str:
    parts = []
    for f in sorted(pages_dir.glob("*.py")) + sorted(pages_dir.parent.glob("conftest.py")):
        if f.name != "__init__.py":
            parts.append(f"### {f.relative_to(pages_dir.parent.parent)}\n```python\n{f.read_text(encoding='utf-8')}\n```")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- entry
def generate(req_path: Path, out_dir: Path, code: bool, tests_dir: Path) -> dict[str, Path]:
    text = read_requirements(req_path)
    feature = _feature_name(text, req_path)
    print(f"[testgen] mode={llm.mode()}  feature='{feature}'")

    suite = llm.structured(
        SYSTEM_CASES,
        f"<requirements file=\"{req_path.name}\">\n{text}\n</requirements>",
        TestSuite,
        offline=lambda: _offline_suite(text, feature),
    )
    paths = _write_outputs(suite, out_dir)
    print(f"[testgen] {len(suite.test_cases)} test cases -> {paths['md']}")

    if code:
        pages = tests_dir / "pages"
        context = _page_object_context(pages) if pages.is_dir() else "(no page objects found)"
        gen = llm.structured(
            SYSTEM_CODE,
            f"<page_objects>\n{context}\n</page_objects>\n\n<test_cases>\n"
            f"{json.dumps([t.model_dump() for t in suite.test_cases if t.automatable], indent=1)}\n</test_cases>",
            GeneratedTestFile,
            offline=lambda: _offline_code(suite),
            effort="high",
        )
        gen_dir = tests_dir / "generated"
        gen_dir.mkdir(parents=True, exist_ok=True)
        (gen_dir / "__init__.py").touch()
        name = Path(gen.filename).name if gen.filename.startswith("test_") else f"test_{_slug(suite.feature)}_generated.py"
        paths["code"] = gen_dir / name
        paths["code"].write_text(gen.code, encoding="utf-8")
        print(f"[testgen] automation -> {paths['code']}  ({gen.notes})")
    return paths
