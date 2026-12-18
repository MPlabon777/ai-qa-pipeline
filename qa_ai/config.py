"""Project settings: qa-ai.toml (or [tool.qa-ai] in pyproject.toml), with safe defaults for every key.

Precedence: command-line flag > environment variable > config file > default.
Secrets (API keys, Jira token, webhook URLs) are only ever read from the environment / .env.
"""
from __future__ import annotations

import fnmatch
import os
import re as _re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_NAMES = ("qa-ai.toml", ".qa-ai.toml")


class ConfigError(Exception):
    """A config problem the user must fix (exit code 3)."""


@dataclass
class Suite:
    name: str
    match: list[str]

    def matches(self, test_id: str, file: str = "") -> bool:
        hay = [test_id.replace("\\", "/"), test_id.replace("/", "."), file.replace("\\", "/")]
        return any(fnmatch.fnmatch(h, p) or p.strip("*") and p.strip("*") in h
                   for p in self.match for h in hay if h)


@dataclass
class Area:
    name: str
    impact: int                     # 1 (cosmetic) .. 5 (money, security, legal)
    keywords: list[str]
    owner: str = ""

    def matches(self, text: str) -> bool:
        low = text.lower()
        return any(k.lower() in low for k in self.keywords)


@dataclass
class Config:
    project: str = ""
    source: str = "defaults"
    suites: list[Suite] = field(default_factory=list)
    areas: list[Area] = field(default_factory=list)
    default_impact: int = 2
    rules: list[tuple[str, float, str]] = field(default_factory=list)   # extra offline triage rules, checked first
    # gate
    block_on: list[str] = field(default_factory=lambda: ["S1", "S2"])
    min_confidence: float = 0.6
    max_environment_share: float = 0.3
    # limits
    max_ai_failures: int = 25
    max_log_chars: int = 3500
    max_stdout_chars: int = 1200
    max_input_chars: int = 60_000
    # llm
    llm_policy: str = "auto"        # auto (use Claude if credentials exist) | on | off
    model: str = "claude-opus-5-5"
    effort: str = "high"
    send_stdout: bool = True
    # redaction
    redact_builtin: bool = True
    redact_extra: list[str] = field(default_factory=list)
    redact_allow: list[str] = field(default_factory=list)
    # jira
    jira_issue_type: str = "Bug"
    jira_labels: list[str] = field(default_factory=lambda: ["ai-triage", "automation"])
    jira_component: str = ""
    jira_priority: dict[str, str] = field(default_factory=lambda: {
        "S1": "Highest", "S2": "High", "S3": "Medium", "S4": "Low"})
    jira_max_tickets: int = 10
    jira_min_confidence: float = 0.7
    # history (new vs recurring vs flipping failures)
    history_file: str = ".qa-ai/history.json"
    history_runs: int = 10
    # testgen
    pages_dir: str = "tests/pages"
    generated_dir: str = "output/testgen/generated"
    out_testgen: str = "output/testgen"
    out_triage: str = "output/triage"

    def suite_of(self, test_id: str, file: str = "") -> str:
        for s in self.suites:
            if s.matches(test_id, file):
                return s.name
        # No suites configured: use the top-level package/folder of the test, e.g. tests.api.test_x -> "api"
        parts = [p for p in test_id.split("::")[0].replace("/", ".").replace("\\", ".").split(".") if p]
        parts = [p for p in parts if p not in ("tests", "test", "src")]
        return parts[0] if len(parts) > 1 else "All"

    def area_of(self, text: str) -> Area | None:
        return next((a for a in self.areas if a.matches(text)), None)


def load_dotenv(path: Path = Path(".env")) -> int:
    """Minimal .env reader: KEY=VALUE lines. Never overrides variables that are already set."""
    if not path.is_file():
        return 0
    n = 0
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.removeprefix("export ").strip(), val.strip().strip('"').strip("'")
        if key and val and key not in os.environ:
            os.environ[key] = val
            n += 1
    return n


def _find(start: Path) -> tuple[dict, str]:
    for d in [start, *start.parents]:
        for name in CONFIG_NAMES:
            if (d / name).is_file():
                return _read(d / name), str(d / name)
        py = d / "pyproject.toml"
        if py.is_file():
            data = _read(py).get("tool", {}).get("qa-ai")
            if data is not None:
                return data, f"{py} [tool.qa-ai]"
        if (d / ".git").exists():
            break
    return {}, "defaults"


def _read(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from None


def _get(d: dict, section: str, key: str, default, kind):
    val = d.get(section, {}).get(key, default) if section else d.get(key, default)
    if kind is float and isinstance(val, int):
        val = float(val)
    if not isinstance(val, kind):
        where = f"[{section}] {key}" if section else key
        raise ConfigError(f"config {where} must be {kind.__name__}, got {type(val).__name__}: {val!r}")
    return val


def load(path: Path | None = None) -> Config:
    """Load config from `path`, else qa-ai.toml / pyproject [tool.qa-ai] in this folder or a parent."""
    if path is not None:
        if not path.is_file():
            raise ConfigError(f"config file {path} not found")
        data, source = _read(path), str(path)
        if path.name == "pyproject.toml":
            data = data.get("tool", {}).get("qa-ai", {})
    else:
        data, source = _find(Path.cwd())

    c = Config(source=source)
    c.project = _get(data, "", "project", Path.cwd().name, str)
    try:
        c.suites = [Suite(s["name"], list(s["match"])) for s in data.get("suites", [])]
        risk = data.get("risk", {})
        c.default_impact = int(risk.get("default_impact", c.default_impact))
        c.areas = [Area(a["name"], int(a["impact"]), list(a.get("keywords", [a["name"]])), a.get("owner", ""))
                   for a in risk.get("areas", [])]
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError(f"config [[suites]] / [[risk.areas]] entry is missing or has a bad field: {e}") from None
    for r in data.get("rules", []):
        cat, pat = r.get("category"), r.get("pattern")
        if cat not in ("product_bug", "test_bug", "flaky", "environment") or not isinstance(pat, str):
            raise ConfigError(f"[[rules]] needs category (product_bug/test_bug/flaky/environment) and pattern: {r}")
        try:
            _re.compile(pat)
        except _re.error as e:
            raise ConfigError(f"[[rules]] pattern {pat!r} is not a valid regex: {e}") from None
        c.rules.append((cat, float(r.get("confidence", 0.8)), pat))
    for a in c.areas:
        if not 1 <= a.impact <= 5:
            raise ConfigError(f"risk area '{a.name}': impact must be 1-5, got {a.impact}")

    c.block_on = _get(data, "gate", "block_on", c.block_on, list)
    c.min_confidence = _get(data, "gate", "min_confidence", c.min_confidence, float)
    c.max_environment_share = _get(data, "gate", "max_environment_share", c.max_environment_share, float)
    c.max_ai_failures = _get(data, "limits", "max_ai_failures", c.max_ai_failures, int)
    c.max_log_chars = _get(data, "limits", "max_log_chars", c.max_log_chars, int)
    c.max_stdout_chars = _get(data, "limits", "max_stdout_chars", c.max_stdout_chars, int)
    c.max_input_chars = _get(data, "limits", "max_input_chars", c.max_input_chars, int)
    c.llm_policy = _get(data, "llm", "policy", c.llm_policy, str)
    c.model = _get(data, "llm", "model", c.model, str)
    c.effort = _get(data, "llm", "effort", c.effort, str)
    c.send_stdout = _get(data, "llm", "send_stdout", c.send_stdout, bool)
    c.redact_builtin = _get(data, "redaction", "builtin", c.redact_builtin, bool)
    c.redact_extra = _get(data, "redaction", "extra_patterns", c.redact_extra, list)
    c.redact_allow = _get(data, "redaction", "allow", c.redact_allow, list)
    for pat in c.redact_extra:
        try:
            _re.compile(pat)
        except (_re.error, TypeError) as e:
            raise ConfigError(f"[redaction] extra_patterns: {pat!r} is not a valid regex: {e}") from None
    c.jira_issue_type = _get(data, "jira", "issue_type", c.jira_issue_type, str)
    c.jira_labels = _get(data, "jira", "labels", c.jira_labels, list)
    c.jira_component = _get(data, "jira", "component", c.jira_component, str)
    c.jira_priority = {**c.jira_priority, **_get(data, "jira", "priority", {}, dict)}
    c.jira_max_tickets = _get(data, "jira", "max_tickets", c.jira_max_tickets, int)
    c.jira_min_confidence = _get(data, "jira", "min_confidence", c.jira_min_confidence, float)
    c.history_file = _get(data, "history", "file", c.history_file, str)
    c.history_runs = _get(data, "history", "runs", c.history_runs, int)
    c.pages_dir = _get(data, "testgen", "pages_dir", c.pages_dir, str)
    c.generated_dir = _get(data, "testgen", "generated_dir", c.generated_dir, str)
    c.out_testgen = _get(data, "output", "testgen", c.out_testgen, str)
    c.out_triage = _get(data, "output", "triage", c.out_triage, str)

    if c.llm_policy not in ("auto", "on", "off"):
        raise ConfigError(f"[llm] policy must be auto, on or off - got '{c.llm_policy}'")
    # environment overrides (also keeps the original env switches working)
    if os.getenv("QA_AI_OFFLINE") == "1":
        c.llm_policy = "off"
    c.llm_policy = os.getenv("QA_AI_LLM_POLICY", c.llm_policy).lower()
    c.model = os.getenv("QA_AI_MODEL", c.model)
    if c.llm_policy not in ("auto", "on", "off"):
        raise ConfigError(f"llm policy must be auto, on or off - got '{c.llm_policy}'")
    if c.effort not in ("low", "medium", "high", "xhigh", "max"):
        raise ConfigError(f"llm effort must be low, medium, high, xhigh or max - got '{c.effort}'")
    bad = [s for s in c.block_on if s not in ("S1", "S2", "S3", "S4")]
    if bad:
        raise ConfigError(f"[gate] block_on accepts S1-S4 only, got {bad}")
    return c


TEMPLATE = '''# qa-ai settings. Every key is optional; delete what you don't need.
project = "{project}"

# Name your suites so the report groups failures by them (first match wins).
# Patterns match the test id (tests/api/test_orders.py::test_x or tests.api.test_orders) or file path.
[[suites]]
name = "API"
match = ["*api*"]

[[suites]]
name = "Web UI"
match = ["*ui*", "*e2e*"]

# What matters to the business. impact: 5 = money/security/legal, 1 = cosmetic. Default for others: 2.
[risk]
default_impact = 2

[[risk.areas]]
name = "payments"
impact = 5
keywords = ["payment", "checkout", "refund", "invoice"]
owner = "team-payments"

[[risk.areas]]
name = "login"
impact = 5
keywords = ["login", "auth", "password", "token"]

[[risk.areas]]
name = "search"
impact = 3
keywords = ["search", "filter", "sort"]

# Release gate: HOLD only for product bugs at these severities (S1 highest).
[gate]
block_on = ["S1", "S2"]
min_confidence = 0.6          # ignore weaker guesses
max_environment_share = 0.3   # above this share of infra failures the run is "unreliable"

[limits]
max_ai_failures = 25          # most important failures go to Claude; the rest are triaged by rules, never dropped

[llm]
policy = "auto"               # auto = use Claude when credentials exist; off = never send anything
effort = "high"
send_stdout = true            # false = never send captured test output to Claude

[redaction]
builtin = true                # passwords, tokens, keys, cookies, emails, card numbers, internal hosts...
extra_patterns = []           # your own regexes, e.g. ["ACME-\\\\d{{6}}"]
allow = []                    # strings never to mask, e.g. a public demo host

# Teach the rule-based triage your own error patterns (checked before the built-in rules).
# [[rules]]
# category = "environment"
# pattern = "ORA-12541|Service Unavailable"
# confidence = 0.85

[jira]
issue_type = "Bug"
labels = ["ai-triage", "automation"]
component = ""
max_tickets = 10              # per run
min_confidence = 0.7          # only confident product bugs become tickets

[jira.priority]
S1 = "Highest"
S2 = "High"
S3 = "Medium"
S4 = "Low"
'''
