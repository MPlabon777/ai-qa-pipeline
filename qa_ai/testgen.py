"""AI test generator: requirements document -> test cases (JSON/CSV/Markdown) + pytest automation."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from . import llm
from .config import Config
from .schemas import GeneratedTestFile, TestCase, TestSuite
from .scoring import testcase_priority

SYSTEM_CASES = """You are a senior SDET. Turn the requirements into a complete, de-duplicated manual test suite.
Cover every acceptance criterion with at least one positive case, then add negative, edge, boundary,
security and accessibility cases where they make sense. Steps must be concrete and executable by a
tester who has never seen the app. Use ids TC-001, TC-002, ... Put ambiguities in coverage_gaps.
Priority: P1 = must pass before any release (money, security, data loss, the main happy path),
P2 = important, P3 = normal, P4 = nice to have."""

SYSTEM_CODE = """You are a senior SDET writing Python Playwright (sync API) + pytest tests.
Rules:
- Use ONLY the page objects and fixtures shown to you; do not invent selectors or methods that are not in them.
- Use the `page` and `base_url` fixtures from conftest.py. No pytest-playwright plugin.
- One test function per automatable test case, named test_<tc_id_lowercase>_<short_name>, with the
  TC id and title in its docstring. Mark them @pytest.mark.ai_generated.
- Skip (pytest.skip with a reason) any case the page objects cannot express, instead of guessing.
Return a complete, importable pytest module."""


# ---------------------------------------------------------------- input
class InputError(Exception):
    """Bad or missing requirements file (exit code 2)."""


def read_requirements(path: Path) -> str:
    if not path.is_file():
        raise InputError(f"requirements file {path} not found")
    suffix = path.suffix.lower()
    if suffix == ".docx":
        try:
            import docx
        except ImportError:
            raise InputError("Word input needs python-docx: pip install \"qa-ai-triage[docx]\"") from None
        return "\n".join(p.text for p in docx.Document(str(path)).paragraphs if p.text.strip())
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:  # pragma: no cover
            raise InputError("PDF input needs pypdf: pip install \"qa-ai-triage[pdf]\"") from e
        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8-sig")


def _feature_name(text: str, path: Path) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return (m.group(1) if m else path.stem).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40] or "feature"


# ---------------------------------------------------------------- offline fallback
def _offline_suite(text: str, feature: str, cfg: Config) -> TestSuite:
    """Deterministic rule-based generator so the pipeline works without an API key."""
    bullet = r"^\s*(?:[-*]|\d+[.)])?\s*(?:AC\s?\d+\s*[:.)-])?\s*"
    criteria = [
        re.sub(bullet, "", line).strip()
        for line in text.splitlines()
        if re.match(r"^\s*(?:[-*]|\d+[.)]|AC\s?\d+\s*[:.)-])\s*\S", line)
    ]
    cases: list[TestCase] = []
    crit = ""

    def add(kind, _unused, ref, title, steps, expected):
        prio, _ = testcase_priority(f"{crit} {title} {expected}", kind, cfg)  # crit = current criterion (loop var)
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
        if re.search(r"password|login|log in|sign in|auth|token|permission|role|card|payment", crit, re.I):
            add("security", "P1", ref, f"Security check for: {crit[:60]}",
                ["Try the action without being signed in / with another user's data",
                 "Try script or SQL characters in each input field"],
                "Access is refused and input is treated as plain text; nothing is exposed")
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
def _write_outputs(suite: TestSuite, out: Path, basis: dict[str, str]) -> dict[str, Path]:
    out.mkdir(parents=True, exist_ok=True)
    suite.test_cases.sort(key=lambda t: (t.priority, t.id))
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
        prio = {"P1": "Highest", "P2": "High", "P3": "Medium", "P4": "Low"}
        for tc in suite.test_cases:
            steps = "\n".join(f"# {s}" for s in tc.steps)
            desc = (f"*Requirement:* {tc.requirement_ref}\n*Preconditions:* {tc.preconditions}\n"
                    f"*Steps:*\n{steps}\n*Expected:* {tc.expected_result}")
            w.writerow([f"{tc.id} {tc.title}", "Test", prio[tc.priority], f"ai-generated {tc.type}", desc])

    per = {p: sum(t.priority == p for t in suite.test_cases) for p in ("P1", "P2", "P3", "P4")}
    md = [f"# {suite.feature}", "", suite.summary, "",
          "**By priority:** " + " · ".join(f"{p}: {n}" for p, n in per.items()) +
          "  - run P1 on every build (smoke), P1+P2 before a release (regression), the rest when time allows.", "",
          "| ID | Priority | Type | Title | Requirement | Why this priority |", "|---|---|---|---|---|---|"]
    cell = lambda x: str(x).replace("|", "\\|")  # noqa: E731
    md += [f"| {t.id} | {t.priority} | {t.type} | {cell(t.title)} | {cell(t.requirement_ref)} | {cell(basis.get(t.id, 'AI judgement'))} |"
           for t in suite.test_cases]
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
def generate(req_path: Path, out_dir: Path, code: bool, cfg: Config, code_dir: Path | None = None) -> dict[str, Path]:
    text = read_requirements(req_path)
    feature = _feature_name(text, req_path)
    print(f"[testgen] {feature} · mode: {llm.mode()}")

    suite = llm.structured(
        SYSTEM_CASES,
        f"<requirements file=\"{req_path.name}\">\n{text}\n</requirements>",
        TestSuite,
        offline=lambda: _offline_suite(text, feature, cfg),
        label="testgen",
    )
    # With risk areas configured, priority follows the team's business rules - the same in every run.
    basis = {}
    for t in suite.test_cases:
        prio, why = testcase_priority(f"{t.title} {t.expected_result}", t.type, cfg)
        if cfg.areas or t.priority not in ("P1", "P2", "P3", "P4"):
            t.priority = prio
        basis[t.id] = why if (cfg.areas or llm.mode() != "claude") else "AI judgement"
    paths = _write_outputs(suite, out_dir, basis)
    print(f"[testgen] {len(suite.test_cases)} test cases -> {paths['md']}")

    if code:
        pages = Path(cfg.pages_dir)
        context = _page_object_context(pages) if pages.is_dir() else "(no page objects found)"
        gen = llm.structured(
            SYSTEM_CODE,
            f"<page_objects>\n{context}\n</page_objects>\n\n<test_cases>\n"
            f"{json.dumps([t.model_dump() for t in suite.test_cases if t.automatable], indent=1)}\n</test_cases>",
            GeneratedTestFile,
            offline=lambda: _offline_code(suite),
            effort="high",
            label="testgen-code",
        )
        # Generated code is written OUTSIDE the test folder: a person reviews it before it can run in CI.
        gen_dir = code_dir or Path(cfg.generated_dir)
        gen_dir.mkdir(parents=True, exist_ok=True)
        name = Path(gen.filename).name if gen.filename.startswith("test_") else f"test_{_slug(suite.feature)}_generated.py"
        paths["code"] = gen_dir / name
        paths["code"].write_text(gen.code, encoding="utf-8")
        print(f"[testgen] automation -> {paths['code']}  ({gen.notes}) - review it, then move it into your tests folder")
    return paths
