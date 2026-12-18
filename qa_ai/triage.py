"""AI failure triage: JUnit XML -> category per failure -> Jira tickets + Slack/Teams + HTML/Markdown report."""
from __future__ import annotations

import html
import json
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from . import integrations, llm
from .schemas import FailureTriage, TriageResult

MAX_FAILURES = 25
MAX_LOG_CHARS = 3500

SYSTEM = """You are a senior SDET triaging automated UI and API test failures after a CI run.
For each failure decide exactly one category:
- product_bug: the application behaves wrong (wrong data, broken feature, assertion on business behaviour fails).
- test_bug: the test itself is wrong (outdated/incorrect selector, bad test data, wrong assertion, code error in the test).
- flaky: timing-dependent / non-deterministic (tight timing budgets, races, intermittent timeouts on elements that exist).
- environment: infrastructure (network/DNS errors, connection timeouts, site down, browser not installed, CI resources).
  An API that answers a valid or invalid request with a status code the docs do not allow (e.g. 500 for bad
  input, 200 where 201 is documented) is a product_bug, not environment.
Use the error type, message, stack trace, stdout and duration as evidence; quote the decisive evidence in reasoning.
Only product bugs get file_jira_ticket=true. Jira descriptions must contain: Summary, Steps to reproduce,
Expected, Actual, Evidence (error excerpt), Environment. Be concise and factual - do not invent details
that are not in the evidence."""


@dataclass
class Failure:
    test_id: str
    name: str
    classname: str
    file: str
    kind: str          # failure | error
    error_type: str
    message: str
    details: str
    stdout: str
    duration_s: float


# ---------------------------------------------------------------- parsing
def parse_junit(path: Path) -> tuple[list[Failure], dict]:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise SystemExit(f"[triage] {path} is not valid JUnit XML ({e}) - was the test run interrupted?")
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    failures, stats = [], {"total": 0, "failed": 0, "skipped": 0, "passed": 0, "duration_s": 0.0}
    for suite in suites:
        stats["duration_s"] += float(suite.get("time", 0) or 0)
        for tc in suite.iter("testcase"):
            stats["total"] += 1
            bad = tc.find("failure")
            if bad is None:
                bad = tc.find("error")
            if tc.find("skipped") is not None:
                stats["skipped"] += 1
            elif bad is None:
                stats["passed"] += 1
            else:
                stats["failed"] += 1
                classname, name = tc.get("classname", ""), tc.get("name", "")
                out = tc.findtext("system-out") or ""
                failures.append(Failure(
                    test_id=f"{classname}::{name}", name=name, classname=classname,
                    file=tc.get("file", ""), kind=bad.tag,
                    error_type=(bad.get("type") or "").strip(),
                    message=(bad.get("message") or "").strip()[:800],
                    details=(bad.text or "").strip()[-MAX_LOG_CHARS:],
                    stdout=out.strip()[-1200:],
                    duration_s=float(tc.get("time", 0) or 0),
                ))
    return failures, stats


# ---------------------------------------------------------------- offline heuristics
_RULES = [  # evaluated in order; first match wins
    ("environment", 0.8, r"Performing security verification|bot-protection|cf-challenge|net::ERR_|ECONNREFUSED|Name or service not known|getaddrinfo|HTTP 5\d\d|"
                         r"Executable doesn't exist|browserType.launch|ConnectionError|ConnectTimeout|"
                         r"ReadTimeout|Max retries exceeded|RemoteDisconnected|"
                         # a fixture (login, token) that can't get in = site/account problem, not a test bug
                         r"failed on setup[^\n]*(\b5\d\d\b|\b401\b|\b423\b|locked)"),
    ("flaky", 0.65, r"performance|budget|perf_counter|took \d+ ?ms|glitch"),
    ("test_bug", 0.75, r"TimeoutError.*waiting for locator|strict mode violation|NameError|AttributeError|"
                       r"TypeError|fixture '.*' not found|SyntaxError|ImportError|ModuleNotFoundError|"
                       r"collection failure|failed on setup|error during collection"),
    ("product_bug", 0.6, r"AssertionError|expected .* to |assert "),
]


def _node_id(f: Failure) -> str:
    """Best-effort pytest node id, e.g. tests/test_login.py::TestLogin::test_x."""
    parts = f.classname.split(".") if f.classname else []
    cls = [p for p in parts if p[:1].isupper()]
    mod = [p for p in parts if not p[:1].isupper()]
    path = f.file or ("/".join(mod) + ".py" if mod else "")
    if not f.name or not path:
        return path or f.test_id
    return "::".join([path, *cls, f.name])


def _offline_one(f: Failure) -> FailureTriage:
    # Judge by the error itself first; the full trace (test source, stdout) only if that is inconclusive,
    # so a word in the test's code (e.g. "budget") cannot outvote the actual assertion message.
    headline = f"{f.error_type}\n{f.message}"
    blob = f"{f.name}\n{headline}\n{f.details}"
    # Unmatched <error> (setup/collection) is infrastructure, not the app; unmatched <failure> -> probable bug.
    category, conf = ("environment", 0.4) if f.kind == "error" else ("product_bug", 0.4)
    match = next(((cat, c) for text in (headline, blob) for cat, c, pattern in _RULES
                  if re.search(pattern, text, re.I | re.S)), None)
    if match:
        category, conf = match
    first_line = (f.message or f.details).splitlines()[0][:160] if (f.message or f.details) else "failure"
    is_bug = category == "product_bug"
    return FailureTriage(
        test_id=f.test_id, category=category, confidence=conf,
        reasoning=f"[offline rule] matched '{category}' pattern in: {first_line}",
        root_cause_hint=first_line,
        file_jira_ticket=is_bug,
        jira_summary=f"[Automated] {f.name} failed: {first_line[:90]}",
        jira_description=(f"*Summary:* Automated test `{f.test_id}` failed.\n"
                          f"*Steps to reproduce:* Run `pytest \"{_node_id(f)}\"`\n"
                          f"*Expected:* Test passes\n*Actual:* {first_line}\n"
                          f"*Evidence:*\n{{code}}\n{f.details[-1500:]}\n{{code}}"),
        jira_priority="High" if is_bug else "Medium",
        suggested_action={"product_bug": "Assign to dev team; attach screenshot from CI artifacts.",
                          "test_bug": "Fix the test (selector/data); no product ticket.",
                          "flaky": "Re-run; if intermittent, stabilise waits or relax the timing budget.",
                          "environment": "Check CI runner / network / app availability and re-run."}[category],
    )


def _offline(failures: list[Failure]) -> TriageResult:
    triages = [_offline_one(f) for f in failures]
    bugs = sum(t.category == "product_bug" for t in triages)
    rec = (f"HOLD: {bugs} probable product bug(s) need a look before release." if bugs
           else "OK to ship from a product standpoint; remaining failures are test/infra issues.")
    return TriageResult(triages=triages, release_recommendation=f"[offline mode] {rec}")


# ---------------------------------------------------------------- reports
_COLORS = {"product_bug": "#c62828", "test_bug": "#6a1b9a", "flaky": "#ef6c00", "environment": "#1565c0"}
_SUITES = [("api.test_restful_booker", "Restful-booker API"), ("api.test_toolshop", "Toolshop API"),
           ("toolshop", "Toolshop UI"), ("generated", "AI-generated"), ("tests.test_", "Saucedemo UI"), ("", "Other")]


def suite_of(test_id: str) -> str:
    """Which practice site/suite a test belongs to, from its id (tests.toolshop.test_x::test_y)."""
    tid = test_id.replace("/", ".").replace("\\", ".")
    return next(name for key, name in _SUITES if key in tid)


def _by_suite(result: TriageResult) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = {}
    for t in result.triages:
        row = table.setdefault(suite_of(t.test_id), {c: 0 for c in _COLORS})
        row[t.category] += 1
    return table


def _markdown(result: TriageResult, stats: dict, tickets: dict, mode: str) -> str:
    lines = [
        "## 🤖 AI Test Failure Triage", "",
        f"**Run:** {stats['total']} tests · ✅ {stats['passed']} passed · ❌ {stats['failed']} failed · "
        f"⏭️ {stats['skipped']} skipped · triage mode: `{mode}`", "",
        f"**Release recommendation:** {result.release_recommendation}", "",
        "| Suite | Test | Category | Confidence | Jira | Suggested action |", "|---|---|---|---|---|---|",
    ]
    def cell(s: str) -> str:
        return str(s).replace("|", "\\|").replace("\r", " ").replace("\n", " ")

    for t in result.triages:
        ticket = tickets.get(t.test_id, "—")
        lines.append(f"| {suite_of(t.test_id)} | `{cell(t.test_id.split('::')[-1])}` | **{t.category}** | {t.confidence:.0%} | "
                     f"{cell(ticket)} | {cell(t.suggested_action)} |")
    lines += ["", "<details><summary>Reasoning per failure</summary>", ""]
    lines += [f"- **{cell(t.test_id)}** — {cell(t.reasoning)}" for t in result.triages]
    lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def _html(result: TriageResult, stats: dict, tickets: dict, mode: str) -> str:
    e = html.escape
    counts = {c: sum(t.category == c for t in result.triages) for c in _COLORS}
    chips = "".join(f'<span class="chip" style="background:{_COLORS[c]}">{c}: {n}</span>' for c, n in counts.items())
    suites = "".join(
        f"<tr><td>{e(name)}</td>" + "".join(f"<td>{row[c] or ''}</td>" for c in _COLORS)
        + f"<td><b>{sum(row.values())}</b></td></tr>"
        for name, row in _by_suite(result).items()
    )
    suite_table = (f'<h2>Failures by site</h2><div class="scroll"><table><tr><th>Site / suite</th>'
                   + "".join(f"<th>{c}</th>" for c in _COLORS) + f"<th>Total</th></tr>{suites}</table></div>"
                   ) if suites else ""
    rows = "".join(
        f"<tr><td>{e(suite_of(t.test_id))}</td><td><code>{e(t.test_id)}</code></td>"
        f'<td><span class="chip" style="background:{_COLORS[t.category]}">{t.category}</span></td>'
        f"<td>{t.confidence:.0%}</td><td>{e(tickets.get(t.test_id, '—'))}</td>"
        f"<td>{e(t.reasoning)}</td><td>{e(t.suggested_action)}</td></tr>"
        for t in result.triages
    )
    jira = "".join(
        f"<details><summary>{e(t.jira_summary)} ({t.jira_priority})</summary><pre>{e(t.jira_description)}</pre></details>"
        for t in result.triages if t.file_jira_ticket
    ) or "<p>No product bugs - no tickets drafted.</p>"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>AI Test Triage Report</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:32px;color:#222;max-width:1200px}}
.chip{{color:#fff;border-radius:12px;padding:2px 10px;font-size:12px;margin-right:6px;white-space:nowrap}}
table{{border-collapse:collapse;width:100%;margin:16px 0}}td,th{{border:1px solid #ddd;padding:8px;vertical-align:top;font-size:13px}}
th{{background:#f4f4f4;text-align:left}}.kpi{{display:flex;gap:16px;margin:16px 0}}
.kpi div{{background:#f7f7f9;border-radius:8px;padding:12px 18px}}.kpi b{{font-size:22px;display:block}}
pre{{background:#f7f7f9;padding:12px;white-space:pre-wrap}}.scroll{{overflow-x:auto}}.scroll table{{min-width:960px}}code{{overflow-wrap:anywhere}}td:nth-child(2){{min-width:220px}}
.kpi{{flex-wrap:wrap}}@media(max-width:700px){{body{{margin:12px}}}}.rec{{background:#fff8e1;border-left:4px solid #f9a825;padding:12px}}</style></head>
<body><h1>🤖 AI Test Failure Triage</h1><p>Generated {datetime.now():%Y-%m-%d %H:%M} · mode: <code>{mode}</code></p>
<div class="kpi"><div><b>{stats['total']}</b>tests</div><div><b>{stats['passed']}</b>passed</div>
<div><b>{stats['failed']}</b>failed</div><div><b>{stats['skipped']}</b>skipped</div><div><b>{stats['duration_s']:.0f}s</b>duration</div></div>
<p class="rec"><b>Release recommendation:</b> {e(result.release_recommendation)}</p><p>{chips}</p>
{suite_table}<h2>Failures</h2><div class="scroll"><table><tr><th>Suite</th><th>Test</th><th>Category</th><th>Confidence</th><th>Jira</th><th>Reasoning</th><th>Action</th></tr>{rows}</table></div>
<h2>Drafted Jira tickets</h2>{jira}</body></html>"""


# ---------------------------------------------------------------- entry
def triage(junit: Path, out_dir: Path, create_jira: bool, notify: bool) -> tuple[TriageResult, dict]:
    failures, stats = parse_junit(junit)
    mode = llm.mode()
    print(f"[triage] mode={mode}  {stats['failed']} failure(s) of {stats['total']} tests")
    failures = failures[:MAX_FAILURES]

    if failures:
        payload = json.dumps([asdict(f) for f in failures], indent=1)
        result = llm.structured(SYSTEM, f"<failures>\n{payload}\n</failures>", TriageResult,
                                offline=lambda: _offline(failures), effort="high")
    else:
        result = TriageResult(triages=[], release_recommendation="All tests passed - OK to ship.")

    out_dir.mkdir(parents=True, exist_ok=True)
    tickets = integrations.file_jira_tickets(result, out_dir, create=create_jira)
    md = _markdown(result, stats, tickets, mode)
    (out_dir / "triage_report.md").write_text(md, encoding="utf-8")
    (out_dir / "triage_report.html").write_text(_html(result, stats, tickets, mode), encoding="utf-8")
    (out_dir / "triage_result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")

    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(md)
    if notify:
        integrations.notify_chat(result, stats, tickets)

    for t in result.triages:
        print(f"  - {t.category:<12} {t.confidence:>4.0%}  {t.test_id}  {tickets.get(t.test_id, '')}")
    print(f"[triage] {result.release_recommendation}")
    print(f"[triage] report -> {out_dir / 'triage_report.html'}")
    return result, stats
