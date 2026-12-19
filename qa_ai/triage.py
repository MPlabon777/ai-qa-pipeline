"""Failure triage: JUnit XML -> category + risk per failure -> release gate -> report, Jira, Slack/Teams.

Works with any test tool that writes JUnit XML (pytest, Playwright, Cypress, Jest, Maven/Gradle, .NET...).

Flow: parse -> redact -> rule-based triage of every failure -> risk score -> sort -> Claude re-checks the
most important ones (the rest keep the rule result; nothing is dropped) -> final risk -> group by root
cause -> deterministic release gate -> reports / Jira / chat / audit log.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from . import audit, integrations, llm
from .config import Config
from .redact import Redactor
from .schemas import FailureTriage, TriageResult
from .scoring import Gate, History, Score, gate, score

CATEGORIES = ("product_bug", "test_bug", "flaky", "environment")
_COLORS = {"product_bug": "#c62828", "test_bug": "#6a1b9a", "flaky": "#ef6c00", "environment": "#1565c0"}
_SEV_COLORS = {"S1": "#b71c1c", "S2": "#e65100", "S3": "#f9a825", "S4": "#78909c"}
_VERDICT_COLORS = {"SHIP": "#2e7d32", "CONDITIONAL": "#f9a825", "HOLD": "#c62828"}

SYSTEM = """You are a senior SDET triaging automated UI and API test failures after a CI run.
For each failure decide exactly one category:
- product_bug: the application behaves wrong (wrong data, broken feature, assertion on business behaviour fails).
- test_bug: the test itself is wrong (outdated/incorrect selector, bad test data, wrong assertion, code error in the test).
- flaky: timing-dependent / non-deterministic (tight timing budgets, races, intermittent timeouts on elements that exist).
- environment: infrastructure (network/DNS errors, connection timeouts, site down, bot-protection pages,
  browser not installed, CI resources).
  An API that answers a valid or invalid request with a status code the docs do not allow (e.g. 500 for bad
  input, 200 where 201 is documented) is a product_bug, not environment.
Use the error type, message, stack trace, stdout and duration as evidence; quote the decisive evidence in reasoning.
Return one entry per failure, using the exact test_id you were given. Confidence is 0.0-1.0 and honest.
Jira descriptions must contain: Summary, Steps to reproduce, Expected, Actual, Evidence (error excerpt),
Environment. Be concise and factual - do not invent details that are not in the evidence.
Severity and priority are computed by the tool from business risk; jira_priority is ignored."""


class InputError(Exception):
    """Bad or missing input file (exit code 2)."""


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
def _num(value) -> float:
    """JUnit time attributes: '1.5', '1,5', '' or garbage -> float, never a crash."""
    try:
        return float(str(value or 0).replace(",", "."))
    except ValueError:
        return 0.0


def parse_junit(path: Path, cfg: Config | None = None,
                redactor: Redactor | None = None) -> tuple[list[Failure], dict, dict[str, bool]]:
    """-> failures, stats, {test_id: passed} for every non-skipped test.

    Text is redacted *before* it is truncated, so a secret cut in half by truncation is still masked.
    Repeated test ids (retries, tools that reuse names) get a #2, #3... suffix so none are merged.
    """
    cfg = cfg or Config()
    r = redactor or (lambda text, counts=None: text)
    counts = llm.S.redactions
    if not path.is_file():
        raise InputError(f"{path} not found - run your tests with a JUnit report first, "
                         "e.g. `pytest --junitxml=output/junit.xml`")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise InputError(f"{path} is not valid JUnit XML ({e}) - was the test run interrupted?") from None
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    failures, outcomes, seen = [], {}, Counter()
    stats = {"total": 0, "failed": 0, "skipped": 0, "passed": 0, "duration_s": 0.0}
    for suite in suites:
        stats["duration_s"] += _num(suite.get("time"))
        for tc in suite.findall("testcase"):
            stats["total"] += 1
            classname = r(tc.get("classname", "") or suite.get("name", ""), counts)
            name = r(tc.get("name", ""), counts)       # parametrized ids can carry emails, tokens...
            test_id = f"{classname}::{name}"
            seen[test_id] += 1
            if seen[test_id] > 1:
                test_id, name = f"{test_id} #{seen[test_id]}", f"{name} #{seen[test_id]}"
            bad = tc.find("failure")
            if bad is None:
                bad = tc.find("error")
            if tc.find("skipped") is not None:
                stats["skipped"] += 1
            elif bad is None:
                stats["passed"] += 1
                outcomes[test_id] = True
            else:
                stats["failed"] += 1
                outcomes[test_id] = False
                failures.append(Failure(
                    test_id=test_id, name=name, classname=classname,
                    file=r(tc.get("file", ""), counts), kind=bad.tag,
                    error_type=r((bad.get("type") or "").strip(), counts),
                    message=r((bad.get("message") or "").strip(), counts)[:800],
                    details=r((bad.text or "").strip(), counts)[-cfg.max_log_chars:],
                    stdout=r((tc.findtext("system-out") or "").strip(), counts)[-cfg.max_stdout_chars:],
                    duration_s=_num(tc.get("time")),
                ))
    return failures, stats, outcomes


def _node_id(f: Failure) -> str:
    """Best-effort pytest node id, e.g. tests/test_login.py::TestLogin::test_x."""
    parts = f.classname.split(".") if f.classname else []
    cls = [p for p in parts if p[:1].isupper()]
    mod = [p for p in parts if not p[:1].isupper()]
    path = f.file or ("/".join(mod) + ".py" if mod else "")
    if not f.name or not path:
        return path or f.test_id
    return "::".join([path, *cls, f.name])


def _repro(f: Failure) -> str:
    if f.classname.startswith("scan.") and f.file.startswith("http"):
        return f"Open {f.file} in a browser (found by `qa-ai scan`, check `{f.name}`)"
    return f"Run `pytest \"{_node_id(f)}\"`"


# ---------------------------------------------------------------- offline heuristics
_RULES = [  # evaluated in order; first match wins
    ("environment", 0.8, r"Performing security verification|bot-protection|cf-challenge|net::ERR_|ECONNREFUSED|"
                         r"Name or service not known|getaddrinfo|"
                         r"Executable doesn't exist|browserType.launch|ConnectionError|ConnectTimeout|"
                         r"ReadTimeout|Max retries exceeded|RemoteDisconnected|"
                         # a fixture (login, token) that can't get in = site/account problem, not a test bug
                         r"failed on setup[^\n]*(\b5\d\d\b|\b401\b|\b423\b|locked)"),
    ("flaky", 0.65, r"performance|budget|perf_counter|took \d+ ?ms|glitch"),
    ("test_bug", 0.75, r"TimeoutError.*waiting for locator|strict mode violation|NameError|AttributeError|"
                       r"TypeError|fixture '.*' not found|SyntaxError|ImportError|ModuleNotFoundError|"
                       r"collection failure|failed on setup|error during collection"),
    # assertion failures: pytest, Playwright, Jest/Vitest, JUnit/TestNG, NUnit/xUnit, Cypress/Chai
    ("product_bug", 0.6, r"AssertionError|AssertionFailedError|ComparisonFailure|expected .* to |assert |"
                         r"expect\(received\)|\.to(Be|Equal|StrictEqual|Contain|HaveLength|HaveBeenCalled)\w*\(|"
                         r"expected:?\s*<.*>\s*but was|Assert\.(Equal|AreEqual|True|False|That)|"
                         r"Expected: .*\n\s*(Received|But was|Actual)"),
    # a server error with no assertion around it: the service is down/broken for this run
    ("environment", 0.7, r"\bHTTP 5\d\d\b|\b50[234] (Bad Gateway|Service Unavailable|Gateway Timeout)"),
]


def _offline_one(f: Failure, extra_rules: list[tuple[str, float, str]] = ()) -> FailureTriage:
    # Judge by the error itself first; the full trace (test source, stdout) only if that is inconclusive,
    # so a word in the test's code (e.g. "budget") cannot outvote the actual assertion message.
    headline = f"{f.error_type}\n{f.message}"
    blob = f"{f.name}\n{headline}\n{f.details}"
    # Unmatched <error> (setup/collection) is infrastructure, not the app; unmatched <failure> -> probable bug.
    category, conf = ("environment", 0.4) if f.kind == "error" else ("product_bug", 0.4)
    rules = [*extra_rules, *_RULES]
    match = next(((cat, c) for text in (headline, blob) for cat, c, pattern in rules
                  if re.search(pattern, text, re.I | re.S)), None)
    if match:
        category, conf = match
    first_line = (f.message or f.details).splitlines()[0][:160] if (f.message or f.details) else "failure"
    is_bug = category == "product_bug"
    return FailureTriage(
        test_id=f.test_id, category=category, confidence=conf,
        reasoning=f"[rules] matched '{category}' pattern in: {first_line}",
        root_cause_hint=first_line,
        file_jira_ticket=is_bug,
        jira_summary=f"[Automated] {f.name} failed: {first_line[:90]}",
        jira_description=(f"*Summary:* Automated test `{f.test_id}` failed.\n"
                          f"*Steps to reproduce:* {_repro(f)}\n"
                          f"*Expected:* Test passes\n*Actual:* {first_line}\n"
                          f"*Evidence:*\n{{code}}\n{f.details[-1500:]}\n{{code}}"),
        jira_priority="Medium",
        suggested_action={"product_bug": "Assign to the owning dev team; attach the CI screenshot/log.",
                          "test_bug": "Fix the test (selector/data/code); no product ticket.",
                          "flaky": "Re-run; if intermittent, stabilise waits or relax the timing budget.",
                          "environment": "Check CI runner / network / app availability and re-run."}[category],
    )


# ---------------------------------------------------------------- reports
def _shot(f: Failure | None, out_dir: Path) -> str:
    """Relative link to the failure screenshot when the test printed one (`screenshot: path.png`)."""
    m = re.search(r"screenshot:\s*(\S+\.png)", f"{f.details}\n{f.stdout}") if f else None
    if not m or not Path(m.group(1)).is_file():
        return ""
    try:
        return os.path.relpath(Path(m.group(1)).resolve(), out_dir.resolve()).replace("\\", "/")
    except ValueError:  # different drive on Windows
        return Path(m.group(1)).resolve().as_uri()


def _cluster_labels(scores: dict[str, Score]) -> dict[str, str]:
    """Clusters with 2+ failures get a short label (G1, G2...), largest first."""
    sizes = Counter(s.cluster for s in scores.values())
    big = [c for c, n in sizes.most_common() if n > 1]
    return {c: f"G{i} ({sizes[c]})" for i, c in enumerate(big, 1)}


def _short_path(source: str) -> str:
    """Show the config file relative to the current folder, so reports don't reveal local folder names."""
    path, _, rest = source.partition(" [")
    try:
        rel = os.path.relpath(path)
        path = rel if not rel.startswith("..") else Path(path).name
    except ValueError:  # other drive on Windows
        path = Path(path).name
    return path + (f" [{rest}" if rest else "")


def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _code(s) -> str:
    """For an id shown in `code`: a test or page name (which a scanned site controls) can't become a link."""
    return _cell(s).replace("`", "'")


def _markdown(ctx: dict) -> str:
    g: Gate = ctx["gate"]
    stats, triages, scores, tickets = ctx["stats"], ctx["triages"], ctx["scores"], ctx["tickets"]
    icon = {"SHIP": "🟢", "CONDITIONAL": "🟡", "HOLD": "🔴"}[g.verdict]
    lines = [f"## {icon} {g.verdict} - {ctx['project']} test triage", "",
             *[f"- {_cell(r)}" for r in g.reasons], "",
             f"**Run:** {stats['total']} tests · ✅ {stats['passed']} passed · ❌ {stats['failed']} failed · "
             f"⏭️ {stats['skipped']} skipped · triage: `{ctx['mode']}`", ""]
    if ctx["notes"]:
        lines += [f"> {_cell(n)}" for n in ctx["notes"]] + [""]
    if triages:
        groups = _cluster_labels(scores)
        lines += ["| Sev | Risk | Suite | Test | Category | Confidence | Group | Jira | Action |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for t in triages:
            s = scores[t.test_id]
            lines.append(f"| **{s.severity}** | {s.risk:g} | {_cell(s.suite)} | `{_cell(t.test_id.split('::')[-1])}` | "
                         f"{t.category} | {t.confidence:.0%} | {groups.get(s.cluster, '')} | "
                         f"{_cell(tickets.get(t.test_id, '—'))} | {_cell(t.suggested_action)} |")
        lines += ["", "<details><summary>Why (risk formula and reasoning per failure)</summary>", ""]
        lines += [f"- **`{_code(t.test_id)}`** — {_cell(scores[t.test_id].explain)}. {_cell(t.reasoning)}"
                  for t in triages]
        lines += ["", "</details>"]
    return "\n".join(lines) + "\n"


def _html(ctx: dict) -> str:
    e = html.escape
    g: Gate = ctx["gate"]
    stats, triages, scores, tickets = ctx["stats"], ctx["triages"], ctx["scores"], ctx["tickets"]
    by_id, out_dir = ctx["failures"], ctx["out_dir"]
    groups = _cluster_labels(scores)
    counts = {c: sum(t.category == c for t in triages) for c in CATEGORIES}
    chips = "".join(f'<span class="chip" style="background:{_COLORS[c]}">{c}: {n}</span>' for c, n in counts.items())
    sev_chip = lambda s: f'<span class="chip" style="background:{_SEV_COLORS[s]}">{s}</span>'  # noqa: E731

    top = [t for t in triages if t.category == "product_bug"][:5]
    top_html = "".join(
        f"<li>{sev_chip(scores[t.test_id].severity)} <b>{e(t.test_id.split('::')[-1])}</b> "
        f"<span class='muted'>({e(scores[t.test_id].suite)} · area {e(scores[t.test_id].area)})</span><br>"
        f"{e(t.root_cause_hint)}</li>" for t in top) or "<li>No product bugs.</li>"

    suite_rows = {}
    for t in triages:
        row = suite_rows.setdefault(scores[t.test_id].suite, {c: 0 for c in CATEGORIES})
        row[t.category] += 1
    suites = "".join(f"<tr><td>{e(n)}</td>" + "".join(f"<td>{r[c] or ''}</td>" for c in CATEGORIES)
                     + f"<td><b>{sum(r.values())}</b></td></tr>" for n, r in suite_rows.items())

    rows = []
    for t in triages:
        s, f = scores[t.test_id], by_id.get(t.test_id)
        shot = _shot(f, out_dir)
        rows.append(
            f"<tr><td>{sev_chip(s.severity)}<br><span class='muted'>{s.risk:g}</span></td><td>{e(s.suite)}</td>"
            f"<td><code>{e(t.test_id.split('::')[-1])}</code><br><span class='muted'>{e(t.test_id.split('::')[0])}</span></td>"
            f'<td><span class="chip" style="background:{_COLORS[t.category]}">{t.category}</span><br>'
            f"<span class='muted'>{t.confidence:.0%}{' (rules)' if t.reasoning.startswith('[rules]') else ''}</span></td>"
            f"<td>{e(groups.get(s.cluster, ''))}</td><td>{e(tickets.get(t.test_id, '—'))}</td>"
            f"<td>{e(t.suggested_action)}<details><summary>why</summary><p><b>Risk:</b> {e(s.explain)}</p>"
            f"<p>{e(t.reasoning)}</p>{f'<p><b>Reproduce:</b> {e(_repro(f))}</p>' if f else ''}"
            f"{f'<p><a href=&quot;{e(shot)}&quot;>screenshot</a></p>' if shot else ''}</details></td></tr>")
    jira = "".join(
        f"<details><summary>{e(t.jira_summary)} ({e(tickets.get(t.test_id, ''))})</summary><pre>{e(t.jira_description)}</pre></details>"
        for t in triages if tickets.get(t.test_id, "").startswith(("draft", "existing")) or
        re.match(r"^[A-Z][A-Z0-9]+-\d+", tickets.get(t.test_id, ""))
    ) or "<p>No tickets.</p>"
    reasons = "".join(f"<li>{e(r)}</li>" for r in g.reasons)
    notes = "".join(f'<p class="note">{e(n)}</p>' for n in ctx["notes"])
    red = ", ".join(f"{k}: {v}" for k, v in sorted(ctx["redactions"].items())) or "none found"
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{e(ctx['project'])} - test triage</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:32px auto;color:#222;max-width:1200px;padding:0 16px}}
.chip{{color:#fff;border-radius:12px;padding:2px 10px;font-size:12px;margin-right:6px;white-space:nowrap}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}td,th{{border:1px solid #ddd;padding:8px;vertical-align:top;font-size:13px}}
th{{background:#f4f4f4;text-align:left}}.kpi{{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}}
.kpi div{{background:#f7f7f9;border-radius:8px;padding:10px 16px}}.kpi b{{font-size:22px;display:block}}
.verdict{{border-left:8px solid {_VERDICT_COLORS[g.verdict]};background:#fafafa;padding:12px 18px;margin:16px 0}}
.verdict h2{{margin:0 0 6px;color:{_VERDICT_COLORS[g.verdict]}}}.muted{{color:#777;font-size:12px}}
.note{{background:#fff8e1;border-left:4px solid #f9a825;padding:8px 12px}}pre{{background:#f7f7f9;padding:12px;white-space:pre-wrap}}
.scroll{{overflow-x:auto}}.scroll table{{min-width:900px}}code{{overflow-wrap:anywhere}}details summary{{cursor:pointer;color:#1565c0}}
ul.top li{{margin-bottom:8px}}.verdict li,ul.top li,h1{{overflow-wrap:anywhere}}</style></head><body>
<h1>{e(ctx['project'])} - test triage</h1>
<p class="muted">{datetime.now():%Y-%m-%d %H:%M} · triage: {e(ctx['mode'])} · config: {e(ctx['config_source'])} · qa-ai {e(ctx['version'])}</p>
<div class="verdict"><h2>{g.verdict}</h2><ul>{reasons}</ul></div>{notes}
<div class="kpi"><div><b>{stats['total']}</b>tests</div><div><b>{stats['passed']}</b>passed</div>
<div><b>{stats['failed']}</b>failed</div><div><b>{stats['skipped']}</b>skipped</div><div><b>{stats['duration_s']:.0f}s</b>duration</div></div>
<h2>Top risks</h2><ul class="top">{top_html}</ul><p>{chips}</p>
{f'<h2>Failures by suite</h2><div class="scroll"><table><tr><th>Suite</th>' + ''.join(f'<th>{c}</th>' for c in CATEGORIES) + f'<th>Total</th></tr>{suites}</table></div>' if suites else ''}
<h2>All failures, highest risk first</h2><div class="scroll"><table><tr><th>Severity</th><th>Suite</th><th>Test</th><th>Category</th>
<th>Same cause</th><th>Jira</th><th>Action</th></tr>{''.join(rows)}</table></div>
<h2>Jira tickets</h2>{jira}
<p class="muted">Severity = business impact x likelihood x novelty (see "why"). Redacted before leaving this machine: {e(red)}.</p>
</body></html>"""


# ---------------------------------------------------------------- entry
def triage(junit: Path, out_dir: Path, cfg: Config, redactor: Redactor, create_jira: bool = False,
           notify: bool = False, allow_ai_tickets: bool = False, extra_rules=(), use_history: bool = True) -> dict:
    from . import __version__

    # Redacted while parsing: nothing un-redacted goes to Claude, Jira, chat, history or the reports.
    failures, stats, outcomes = parse_junit(junit, cfg, redactor)
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = llm.mode()
    print(f"[triage] {cfg.project}: {stats['failed']} failure(s) of {stats['total']} tests · triage: {mode}")

    counts: dict[str, int] = llm.S.redactions
    by_id = {f.test_id: f for f in failures}
    run_key = hashlib.sha256(junit.read_bytes()).hexdigest()[:16]
    history = History(Path(cfg.history_file), cfg.history_runs, run_key) if use_history else None

    def scored(t: FailureTriage) -> Score:
        f = by_id[t.test_id]
        return score(f.test_id, f.name, f.file, f.error_type, f.message, t.category, t.confidence, cfg, history)

    notes: list[str] = []
    rules = {f.test_id: _offline_one(f, extra_rules) for f in failures}
    order = sorted(failures, key=lambda f: -scored(rules[f.test_id]).risk)
    final = dict(rules)
    ai_note = ""
    if failures and mode == "claude" or (failures and llm.S.preview):
        ai_batch = order[: cfg.max_ai_failures]
        # Claude sees short aliases (F1, F2...) instead of test ids, so prompt-side redaction can never
        # change an id, and an id Claude makes up cannot match anything.
        alias = {f"F{i}": f.test_id for i, f in enumerate(ai_batch, 1)}
        payload = [{**asdict(f), "test_id": a, "stdout": f.stdout if cfg.send_stdout else ""}
                   for a, f in zip(alias, ai_batch)]
        res = llm.structured(SYSTEM, f"<failures>\n{json.dumps(payload, indent=1)}\n</failures>", TriageResult,
                             offline=lambda: TriageResult(triages=[], release_recommendation=""),
                             effort=cfg.effort, label="triage")
        got = {}
        for t in res.triages:
            if t.test_id in alias and alias[t.test_id] not in got:   # ignore ids Claude invented
                t.test_id = alias[t.test_id]
                got[t.test_id] = t
        if not res.triages and not llm.S.fallbacks and mode == "claude":
            notes.append("Claude returned no usable answer - rule-based results only.")
        for tid, t in got.items():
            # Risk must not depend on how sure the model says it is: keep the rule confidence when Claude
            # agrees, and a fixed 0.6 when Claude changes the category. Claude's own number is only shown.
            claude_conf = min(max(t.confidence, 0.0), 1.0)
            t.confidence = rules[tid].confidence if t.category == rules[tid].category else 0.6
            t.reasoning = f"[Claude, {claude_conf:.0%} sure] {t.reasoning}"
            for fld in ("reasoning", "root_cause_hint", "jira_summary", "jira_description", "suggested_action"):
                setattr(t, fld, redactor(getattr(t, fld), counts))  # model text may echo secrets
            final[tid] = t
        if got:
            ai_note = res.release_recommendation
            rest = len(failures) - len(got)
            if rest:
                notes.append(f"Claude re-checked the {len(got)} highest-risk failures; {rest} kept the rule-based result.")
    if llm.S.fallbacks:
        notes.append("AI step unavailable (" + "; ".join(dict.fromkeys(llm.S.fallbacks)) + ") - rule-based results only.")
    if mode.startswith("offline") and failures:
        notes.append("Rule-based triage (no AI): categories are heuristics - review before acting.")

    scores = {tid: scored(t) for tid, t in final.items()}
    triages = sorted(final.values(), key=lambda t: (-scores[t.test_id].risk, t.test_id))
    for t in triages:  # the tool, not the model, owns severity and ticket priority
        t.jira_priority = {"Highest": "Highest", "High": "High", "Medium": "Medium", "Low": "Low"}.get(
            cfg.jira_priority.get(scores[t.test_id].severity, "Medium"), "Medium")
        t.file_jira_ticket = t.category == "product_bug" and t.confidence >= cfg.min_confidence

    gate_notes = [n for n in notes if n.startswith("AI step unavailable")]
    g = gate(triages, scores, stats, cfg, gate_notes)
    result = TriageResult(triages=triages, release_recommendation=g.text + (f" | AI note: {ai_note}" if ai_note else ""))
    tickets = integrations.file_jira_tickets(triages, scores, out_dir, create_jira, cfg, redactor,
                                             ai_mode=mode == "claude", allow_ai_tickets=allow_ai_tickets)
    if history and not llm.S.preview:   # a payload preview is not a real run
        history.record(outcomes)

    ctx = {"gate": g, "stats": stats, "triages": triages, "scores": scores, "tickets": tickets, "mode": mode,
           "notes": notes, "project": cfg.project, "failures": by_id, "out_dir": out_dir, "redactions": counts,
           "config_source": _short_path(cfg.source), "version": __version__}
    md = redactor(_markdown(ctx))
    (out_dir / "triage_report.md").write_text(md, encoding="utf-8")
    (out_dir / "triage_report.html").write_text(_html(ctx), encoding="utf-8")
    (out_dir / "triage_result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    (out_dir / "risk_scores.json").write_text(json.dumps(
        {"gate": asdict(g), "scores": [asdict(scores[t.test_id]) for t in triages]}, indent=2), encoding="utf-8")
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(md)
    cat_counts = {c: sum(t.category == c for t in triages) for c in CATEGORIES}
    if notify:
        integrations.notify_chat(g, stats, cat_counts, tickets, redactor)
    audit.record("triage_run", str(junit), junit.read_bytes(), mode=mode, verdict=g.verdict, failures=len(failures),
                 tests=stats["total"], categories=cat_counts, redactions=sum(counts.values()),
                 tickets=sum(1 for v in tickets.values() if re.match(r"^[A-Z][A-Z0-9]+-\d+$", v)))

    for t in triages:
        s = scores[t.test_id]
        print(f"  {s.severity} {s.risk:>5g}  {t.category:<12} {t.confidence:>4.0%}  {t.test_id}  {tickets.get(t.test_id, '')}")
    print(f"[triage] {g.verdict}: " + "; ".join(g.reasons))
    print(f"[triage] report -> {out_dir / 'triage_report.html'}")
    return {"result": result, "stats": stats, "gate": g, "scores": scores}
