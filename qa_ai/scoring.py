"""Deterministic, explainable risk scoring and release gate (same answer offline and with Claude).

risk = impact (business area, 1-5) x likelihood it is a real bug (1-5) x novelty (new 1.5 / recurring 1.0 / flipping 0.7)

    risk >= 20 -> S1 / P1     12-19 -> S2 / P2     6-11 -> S3 / P3     < 6 -> S4 / P4

Claude may change the *category* of a failure and explain it; it never sets severity or the gate.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .config import Config

TYPE_WEIGHT = {"positive": 3, "security": 3, "negative": 2, "boundary": 2, "edge": 1, "accessibility": 1}


def severity(risk: float) -> str:
    return "S1" if risk >= 20 else "S2" if risk >= 12 else "S3" if risk >= 6 else "S4"


def priority(risk: float) -> str:
    return {"S1": "P1", "S2": "P2", "S3": "P3", "S4": "P4"}[severity(risk)]


def likelihood(category: str, confidence: float) -> int:
    if category == "product_bug":
        return 5 if confidence >= 0.75 else 3 if confidence >= 0.5 else 2
    return 2 if category == "test_bug" else 1


@dataclass
class Score:
    test_id: str
    suite: str
    area: str
    impact: int
    likelihood: int
    novelty: float
    novelty_label: str
    risk: float
    severity: str
    cluster: str
    explain: str


# ---------------------------------------------------------------- history (new / recurring / flipping)
class History:
    """Last N outcomes per test id ("P"/"F"), kept in a small JSON file between runs.

    Each run is identified by the hash of its JUnit file: triaging the same results twice does not add a
    second entry, and the rerun sees the history as it was before that run (same answer both times).
    """

    def __init__(self, path: Path, runs: int, run_key: str = ""):
        self.path, self.runs, self.run_key = path, runs, run_key
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        except (OSError, ValueError):
            raw = {}
        self.last_run = raw.pop("_last_run", "") if isinstance(raw, dict) else ""
        self.data: dict[str, str] = {k: v for k, v in raw.items() if isinstance(v, str)} if isinstance(raw, dict) else {}
        self.rerun = bool(run_key) and run_key == self.last_run

    def novelty(self, test_id: str) -> tuple[float, str]:
        past = self.data.get(test_id, "")
        if self.rerun:          # this run is already the last entry: judge against what came before it
            past = past[:-1]
        if not past:
            return 1.0, "no history"
        flips = sum(a != b for a, b in zip(past, past[1:]))
        if len(past) >= 3 and flips / (len(past) - 1) > 0.2:
            return 0.7, f"flipping ({past})"
        return (1.5, "new failure") if past[-1] == "P" else (1.0, "recurring")

    def record(self, outcomes: dict[str, bool]) -> None:
        if self.rerun:
            return
        for tid, passed in outcomes.items():
            self.data[tid] = (self.data.get(tid, "") + ("P" if passed else "F"))[-self.runs:]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"_last_run": self.run_key, **self.data}, indent=0, sort_keys=True),
                                 encoding="utf-8")
        except OSError as e:
            print(f"[qa-ai] could not save history to {self.path}: {type(e).__name__}")


# ---------------------------------------------------------------- clustering (same root cause)
_NOISE = [(r"https?://\S+", "<url>"), (r"0x[0-9a-f]+", "<hex>"), (r"\b[0-9a-f]{8,}\b", "<id>"),
          (r"\d+(\.\d+)?", "<n>"), (r"\s+", " ")]


def signature(error_type: str, message: str) -> str:
    """Same error with different numbers/ids/urls -> same signature (one cluster, one ticket)."""
    first = (message or "").strip().splitlines()[0] if (message or "").strip() else ""
    s = f"{error_type}|{first}".lower()
    for pattern, repl in _NOISE:
        s = re.sub(pattern, repl, s)
    return hashlib.sha1(s[:300].encode()).hexdigest()[:8]


# ---------------------------------------------------------------- scoring
def score(test_id: str, name: str, file: str, error_type: str, message: str,
          category: str, confidence: float, cfg: Config, history: History | None) -> Score:
    # match on the test's own name/path, not parametrize values (e.g. [checkout_before_checkin])
    strip = lambda x: re.sub(r"\[.*?\]", "", x or "")  # noqa: E731
    area = cfg.area_of(f"{strip(test_id)} {strip(name)} {file}")
    impact = area.impact if area else cfg.default_impact
    lk = likelihood(category, confidence)
    nov, nov_label = history.novelty(test_id) if history else (1.0, "no history")
    risk = round(impact * lk * nov, 1)
    area_name = area.name if area else "default"
    explain = (f"{area_name}({impact}) x {category}@{confidence:.0%}({lk}) x {nov_label}({nov:g}) "
               f"= {risk:g} -> {severity(risk)}")
    # Product bugs group only within one test function (e.g. its parametrized variants), so two different
    # bugs with a similar message never collapse into one ticket. Other categories group across tests.
    key = signature(error_type, message)
    if category == "product_bug":
        key = signature(strip(test_id.split("::")[-1]), key)
    return Score(test_id, cfg.suite_of(test_id, file), area_name, impact, lk, nov, nov_label,
                 risk, severity(risk), key, explain)


def testcase_priority(text: str, case_type: str, cfg: Config) -> tuple[str, str]:
    """Priority for a generated test case: business impact of the requirement x weight of the case type."""
    area = cfg.area_of(text)
    impact = area.impact if area else cfg.default_impact
    weight = TYPE_WEIGHT.get(case_type, 2)
    # a test case has no "likelihood" yet; scale so a critical-area happy path lands in P1
    risk = impact * weight * 1.4
    return priority(risk), f"{area.name if area else 'default'}({impact}) x {case_type}({weight})"


# ---------------------------------------------------------------- release gate
@dataclass
class Gate:
    verdict: str        # SHIP | CONDITIONAL | HOLD
    exit_code: int      # 0 ship/conditional, 1 hold
    reasons: list[str]

    @property
    def text(self) -> str:
        return f"{self.verdict}: " + "; ".join(self.reasons)


def gate(triages, scores: dict[str, Score], stats: dict, cfg: Config, notes: list[str]) -> Gate:
    if not triages:
        ran = stats["total"] - stats.get("skipped", 0)
        skipped = f" ({stats['skipped']} skipped)" if stats.get("skipped") else ""
        return Gate("SHIP", 0, [f"all {ran} tests that ran passed{skipped}" if ran else "no tests ran"])
    blocking = [t for t in triages if t.category == "product_bug" and t.confidence >= cfg.min_confidence
                and scores[t.test_id].severity in cfg.block_on]
    env_share = sum(t.category == "environment" for t in triages) / max(stats["total"], 1)
    reasons = []
    if blocking:
        worst = sorted(blocking, key=lambda t: -scores[t.test_id].risk)[:3]
        reasons.append(f"{len(blocking)} product bug(s) at {'/'.join(cfg.block_on)} - worst: "
                       + ", ".join(f"{t.test_id.split('::')[-1]} ({scores[t.test_id].severity}, "
                                   f"{scores[t.test_id].area})" for t in worst))
        return Gate("HOLD", 1, reasons + notes)
    bugs = [t for t in triages if t.category == "product_bug"]
    if bugs:
        reasons.append(f"{len(bugs)} lower-severity or low-confidence product bug(s) to review (none blocking)")
    if env_share > cfg.max_environment_share:
        reasons.append(f"{env_share:.0%} of tests failed for environment reasons - results are unreliable, re-run")
    reasons += notes
    others = len(triages) - len(bugs)
    if not reasons:
        reasons.append(f"{others} failure(s) are test, flaky or environment issues - no product risk found")
    verdict = "CONDITIONAL" if (env_share > cfg.max_environment_share or notes or bugs) else "SHIP"
    return Gate(verdict, 0, reasons)
