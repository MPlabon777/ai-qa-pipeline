"""Unit tests for the qa-ai tool itself. No network, no browser, no API key.

Run: python -m pytest tests/unit --confcutdir=tests/unit -q
"""
import json
from pathlib import Path

import pytest

from qa_ai import __main__ as cli
from qa_ai import config, llm
from qa_ai.config import Area, Config, ConfigError, Suite
from qa_ai.redact import Redactor, redact_obj
from qa_ai.scoring import History, gate, likelihood, score, severity, signature
from qa_ai.scoring import testcase_priority as tc_priority
from qa_ai.triage import InputError, _offline_one, parse_junit

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _offline(monkeypatch, tmp_path):
    """Every test runs in a clean folder with the AI switched off."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QA_AI_OFFLINE", "1")
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "JIRA_BASE_URL", "SLACK_WEBHOOK_URL", "TEAMS_WEBHOOK_URL",
              "GITHUB_STEP_SUMMARY", "QA_AI_LLM_POLICY"):
        monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- JUnit parsing (any test tool)
@pytest.mark.parametrize("name, total, failed, skipped", [
    ("junit_pytest.xml", 5, 3, 0), ("junit_jest.xml", 3, 1, 1), ("junit_surefire.xml", 3, 1, 0)])
def test_parses_junit_from_different_tools(name, total, failed, skipped):
    failures, stats, outcomes = parse_junit(FIX / name)
    assert (stats["total"], stats["failed"], stats["skipped"]) == (total, failed, skipped)
    assert len(failures) == failed
    assert sum(1 for v in outcomes.values() if not v) == failed


def test_missing_and_broken_files_give_clear_errors(tmp_path):
    with pytest.raises(InputError, match="not found"):
        parse_junit(tmp_path / "nope.xml")
    bad = tmp_path / "bad.xml"
    bad.write_text("<testsuite><testcase", encoding="utf-8")
    with pytest.raises(InputError, match="not valid JUnit"):
        parse_junit(bad)


# ---------------------------------------------------------------- rule-based triage
def test_offline_rules_classify_each_kind():
    failures, _, _ = parse_junit(FIX / "junit_pytest.xml")
    cats = {f.name: _offline_one(f).category for f in failures}
    assert cats["test_refund_total"] == "product_bug"
    assert cats["test_login_button"] == "test_bug"          # outdated locator
    jest, _, _ = parse_junit(FIX / "junit_jest.xml")
    assert (_offline_one(jest[0]).category, _offline_one(jest[0]).confidence) == ("product_bug", 0.6)
    env, _, _ = parse_junit(FIX / "junit_surefire.xml")
    assert _offline_one(env[0]).category == "environment"   # connection refused


def test_custom_rules_win_over_builtin_rules():
    failures, _, _ = parse_junit(FIX / "junit_pytest.xml")
    refund = next(f for f in failures if f.name == "test_refund_total")
    assert _offline_one(refund, [("flaky", 0.9, r"refund total")]).category == "flaky"


# ---------------------------------------------------------------- risk scoring
def _cfg(**kw) -> Config:
    c = Config(areas=[Area("payments", 5, ["payment", "refund"]), Area("search", 3, ["search", "sort"])])
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def test_severity_thresholds():
    assert [severity(r) for r in (25, 20, 15, 12, 9, 6, 5)] == ["S1", "S1", "S2", "S2", "S3", "S3", "S4"]
    assert likelihood("product_bug", 0.8) == 5 and likelihood("product_bug", 0.6) == 3
    assert likelihood("environment", 0.99) == 1


def test_business_area_drives_risk():
    cfg = _cfg()
    pay = score("tests.api.test_payments::test_refund_total", "test_refund_total", "", "AssertionError", "x",
                "product_bug", 0.8, cfg, None)
    srch = score("tests.ui.test_search::test_sort[asc]", "test_sort[asc]", "", "AssertionError", "x",
                 "product_bug", 0.8, cfg, None)
    assert (pay.area, pay.risk, pay.severity) == ("payments", 25, "S1")
    assert (srch.area, srch.severity) == ("search", "S2")
    assert "payments(5)" in pay.explain


def test_parameter_values_do_not_pick_the_area():
    s = score("t::test_booking[checkout_before_checkin]", "test_booking[checkout_before_checkin]", "", "E", "m",
              "product_bug", 0.8, Config(areas=[Area("payments", 5, ["checkout"])]), None)
    assert s.area == "default"


def test_history_new_recurring_flipping(tmp_path):
    h = History(tmp_path / "h.json", 10)
    h.record({"a": True, "b": False, "c": True})
    h.record({"c": False})
    h.record({"c": True})
    h.record({"c": False})
    assert h.novelty("a")[1] == "new failure"   # passed last time -> new
    assert h.novelty("b")[1] == "recurring"
    assert h.novelty("c")[0] == 0.7             # P F P F -> flipping, weight down
    assert History(tmp_path / "h.json", 10).data["c"] == "PFPF"


def test_same_bug_in_parametrized_variants_groups_but_different_tests_do_not():
    cfg = Config()
    a = score("t::test_sort[a]", "test_sort[a]", "", "AssertionError", "order wrong for 3 items", "product_bug", .8, cfg, None)
    b = score("t::test_sort[b]", "test_sort[b]", "", "AssertionError", "order wrong for 7 items", "product_bug", .8, cfg, None)
    c = score("t::test_other", "test_other", "", "AssertionError", "order wrong for 3 items", "product_bug", .8, cfg, None)
    assert a.cluster == b.cluster != c.cluster
    assert signature("E", "id 123 at http://x/1") == signature("E", "id 999 at http://y/2")


def test_testcase_priority_follows_area_and_type():
    cfg = _cfg()
    assert tc_priority("refund the payment", "positive", cfg)[0] == "P1"
    assert tc_priority("sort by name", "edge", cfg)[0] in ("P3", "P4")


# ---------------------------------------------------------------- release gate
class T:
    def __init__(self, tid, cat, conf):
        self.test_id, self.category, self.confidence = tid, cat, conf


def _scores(items, cfg):
    return {t.test_id: score(t.test_id, t.test_id, "", "E", "m", t.category, t.confidence, cfg, None) for t in items}


def test_gate_holds_only_for_serious_confident_bugs():
    cfg = _cfg()
    stats = {"total": 10}
    serious = [T("payments::test_refund", "product_bug", 0.9)]
    assert gate(serious, _scores(serious, cfg), stats, cfg, []).verdict == "HOLD"
    minor = [T("misc::test_label", "product_bug", 0.9)]          # default impact 2 -> S3
    g = gate(minor, _scores(minor, cfg), stats, cfg, [])
    assert (g.verdict, g.exit_code) == ("CONDITIONAL", 0)
    weak = [T("payments::test_refund", "product_bug", 0.4)]       # below min_confidence
    assert gate(weak, _scores(weak, cfg), stats, cfg, []).verdict != "HOLD"
    infra = [T(f"x::t{i}", "environment", 0.8) for i in range(5)]
    assert "unreliable" in gate(infra, _scores(infra, cfg), stats, cfg, []).text
    assert gate([], {}, {"total": 3}, cfg, []).verdict == "SHIP"


# ---------------------------------------------------------------- redaction
@pytest.mark.parametrize("secret", [
    "Authorization: Bearer abcdefghijklmnop", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk",
    "password=Hunter2Secret", "api_key: sk-ant-abcdefghijklmnopqrstuvwx", "AKIAABCDEFGHIJKLMNOP",
    "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "https://hooks.slack.com/services/T000/B000/XXXX",
    "jane.doe@acme.com", "4111 1111 1111 1111", "postgres://admin:s3cret@db/prod", "10.2.3.4",
    "Set-Cookie: session=abc123", "https://x.com/cb?access_token=abc123", "build.corp", "123-45-6789"])
def test_redaction_masks_secrets_and_personal_data(secret):
    out = Redactor()(f"before {secret} after")
    assert "REDACTED" in out
    for part in ("Hunter2", "abcdefghijklmnop", "jane.doe", "4111 1111", "s3cret", "10.2.3.4", "abc123", "6789"):
        if part in secret:
            assert part not in out


def test_redaction_keeps_normal_text_and_allow_list():
    text = "AssertionError: expected 3 items, got 2 on https://shop.example.com/cart (order 12345)"
    assert Redactor()(text) == text
    allowed = Redactor(allow=["demo@public-site.com"])
    assert "demo@public-site.com" in allowed("login as demo@public-site.com")
    assert "[REDACTED:custom]" in Redactor(extra=[r"ACME-\d{6}"])("ticket ACME-123456")
    nested = redact_obj({"a": ["password=xyz123"], "n": 1}, Redactor())
    assert nested == {"a": ["password=[REDACTED]"], "n": 1}


# ---------------------------------------------------------------- config
def test_zero_config_defaults_are_safe():
    c = config.load()
    assert c.source == "defaults" and c.block_on == ["S1", "S2"] and c.redact_builtin
    assert c.llm_policy == "off"   # QA_AI_OFFLINE=1 from the fixture
    assert c.suite_of("tests.api.test_orders::test_x") == "api"


def test_config_file_and_pyproject(tmp_path):
    Path("pyproject.toml").write_text('[tool.qa-ai]\nproject = "Shop"\n[[tool.qa-ai.suites]]\nname = "API"\n'
                                      'match = ["*api*"]\n', encoding="utf-8")
    c = config.load()
    assert c.project == "Shop" and c.suite_of("tests.api.test_x::t") == "API"
    Path("qa-ai.toml").write_text('project = "Own file wins"\n[gate]\nblock_on = ["S1"]\n', encoding="utf-8")
    c = config.load()
    assert c.project == "Own file wins" and c.block_on == ["S1"]


@pytest.mark.parametrize("toml, msg", [
    ('[gate]\nblock_on = ["S9"]', "S1-S4"), ('[llm]\npolicy = "maybe"', "auto, on or off"),
    ('[[risk.areas]]\nname = "x"\nimpact = 9', "1-5"), ('[limits]\nmax_ai_failures = "many"', "must be int"),
    ('[[rules]]\ncategory = "oops"\npattern = "x"', "category"), ("not toml [", "not valid TOML")])
def test_bad_config_is_reported_clearly(toml, msg):
    Path("qa-ai.toml").write_text(toml, encoding="utf-8")
    with pytest.raises(ConfigError, match=msg):
        config.load()


def test_suite_patterns():
    s = Suite("Payments", ["tests/api/test_pay*"])
    assert s.matches("tests/api/test_payments.py::test_x") and not s.matches("tests/ui/test_x.py::t")


def test_dotenv_never_overrides_real_env(monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "real")
    Path(".env").write_text("JIRA_EMAIL=from-file\nJIRA_PROJECT_KEY=QA\n# comment\n", encoding="utf-8")
    monkeypatch.delenv("JIRA_PROJECT_KEY", raising=False)
    config.load_dotenv()
    import os
    assert os.environ["JIRA_EMAIL"] == "real" and os.environ["JIRA_PROJECT_KEY"] == "QA"
    monkeypatch.delenv("JIRA_PROJECT_KEY")


# ---------------------------------------------------------------- CLI end to end (offline)
def test_cli_triage_writes_reports_and_gate_exit_codes(tmp_path):
    Path("qa-ai.toml").write_text('[[risk.areas]]\nname = "payments"\nimpact = 5\nkeywords = ["payment", "refund"]\n'
                                  '[gate]\nmin_confidence = 0.5\n', encoding="utf-8")
    out = tmp_path / "out"
    assert cli.main(["triage", str(FIX / "junit_pytest.xml"), "--out", str(out)]) == 0      # no --gate
    assert cli.main(["triage", str(FIX / "junit_pytest.xml"), "--out", str(out), "--gate"]) == 1
    for f in ("triage_report.html", "triage_report.md", "triage_result.json", "risk_scores.json",
              "audit.jsonl", "jira_drafts.json"):
        assert (out / f).is_file(), f
    scores = json.loads((out / "risk_scores.json").read_text(encoding="utf-8"))
    assert scores["gate"]["verdict"] == "HOLD"
    assert scores["scores"][0]["area"] == "payments"                     # highest risk first
    assert cli.main(["triage", "missing.xml"]) == 2
    Path("qa-ai.toml").write_text('[llm]\npolicy = "maybe"\n', encoding="utf-8")
    assert cli.main(["triage", str(FIX / "junit_pytest.xml")]) == 3


def test_cli_show_payload_sends_nothing_and_is_redacted(tmp_path, monkeypatch):
    monkeypatch.delenv("QA_AI_OFFLINE")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key-000000000000")
    xml = tmp_path / "s.xml"
    xml.write_text('<testsuite><testcase classname="a" name="t"><failure message="password=Hunter2x">'
                   "token: abcdefghijklmnop</failure></testcase></testsuite>", encoding="utf-8")
    called = []
    monkeypatch.setattr("anthropic.Anthropic", lambda *a, **k: called.append(1))
    assert cli.main(["triage", str(xml), "--out", str(tmp_path / "o"), "--show-payload"]) == 0
    preview = (tmp_path / "o" / "llm_payload_preview.txt").read_text(encoding="utf-8")
    assert "Hunter2x" not in preview and "abcdefghijklmnop" not in preview and "[REDACTED]" in preview
    assert not called


def test_cli_generate_prioritises_cases(tmp_path):
    req = tmp_path / "req.md"
    req.write_text("# Checkout\n- AC1: The user can pay by card\n- AC2: Products can be sorted by name\n", encoding="utf-8")
    Path("qa-ai.toml").write_text('[[risk.areas]]\nname = "payments"\nimpact = 5\nkeywords = ["pay"]\n', encoding="utf-8")
    assert cli.main(["generate", str(req), "--out", str(tmp_path / "g")]) == 0
    cases = json.loads(next((tmp_path / "g").glob("*_cases.json")).read_text(encoding="utf-8"))["test_cases"]
    pay = [c for c in cases if "pay" in c["title"].lower() and c["type"] == "positive"]
    assert pay and pay[0]["priority"] == "P1"
    assert cases[0]["priority"] == "P1"                                   # sorted by priority
    assert cli.main(["generate", "missing.md"]) == 2


def test_llm_policy_off_never_calls_claude(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-not-a-real-key-000000000000")
    llm.configure("off", "m", Redactor(), 1000)
    called = []
    monkeypatch.setattr("anthropic.Anthropic", lambda *a, **k: called.append(1))
    assert llm.structured("s", "u", Config, offline=lambda: "offline") == "offline"
    assert not called


# ---------------------------------------------------------------- regressions from the code review
def test_allow_list_does_not_leak_emails_at_allowed_domain():
    r = Redactor(allow=["acme.com", "demo.internal"])
    assert r("mail jane.doe@acme.com") == "mail [REDACTED:email]"
    assert r("host demo.internal") == "host demo.internal"


@pytest.mark.parametrize("text", ["-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA",
                                  "QUJDREVGR0hJSktMTU5PUA==\n-----END PRIVATE KEY-----",
                                  "SECRET_KEY=abc123def", "signing_key: zzz999", "passphrase=hunter22"])
def test_truncated_keys_and_more_secret_names_are_masked(text):
    assert "REDACTED" in Redactor()(text)


def test_test_names_are_redacted_and_duplicates_kept(tmp_path):
    xml = tmp_path / "d.xml"
    xml.write_text('<testsuite time="1,5"><testcase classname="t" name="test_login[bob@acme.io]" time="x">'
                   '<failure message="AssertionError: no">a</failure></testcase>'
                   '<testcase classname="t" name="test_login[bob@acme.io]"><failure message="AssertionError: no">b'
                   "</failure></testcase></testsuite>", encoding="utf-8")
    failures, stats, _ = parse_junit(xml, None, Redactor())
    assert stats["failed"] == 2 and len({f.test_id for f in failures}) == 2
    assert all("bob@acme.io" not in f.test_id for f in failures)
    assert stats["duration_s"] == 1.5


def test_server_error_inside_an_assertion_is_a_product_bug(tmp_path):
    xml = tmp_path / "e.xml"
    xml.write_text('<testsuite><testcase classname="api" name="test_create"><failure message="AssertionError: '
                   'expected 201, got HTTP 500">x</failure></testcase><testcase classname="api" name="test_list">'
                   '<error message="HTTP 503 Service Unavailable">y</error></testcase></testsuite>', encoding="utf-8")
    f, _, _ = parse_junit(xml)
    assert [_offline_one(x).category for x in f] == ["product_bug", "environment"]


def test_rerunning_the_same_results_gives_the_same_verdict(tmp_path):
    Path("qa-ai.toml").write_text('[[risk.areas]]\nname = "payments"\nimpact = 5\nkeywords = ["payment"]\n'
                                  '[gate]\nblock_on = ["S1"]\nmin_confidence = 0.5\n', encoding="utf-8")
    first = tmp_path / "first.xml"
    first.write_text('<testsuite><testcase classname="tests.api.test_payments" name="test_refund_total"/></testsuite>', encoding="utf-8")
    assert cli.main(["triage", str(first), "--out", str(tmp_path / "o1")]) == 0          # passes: history "P"
    out = [cli.main(["triage", str(FIX / "junit_pytest.xml"), "--out", str(tmp_path / f"o{i}"), "--gate"])
           for i in (2, 3)]
    assert out == [1, 1]          # new failure in payments: 5 x 3 x 1.5 = 22.5 -> S1 -> HOLD, both times


def test_tool_errors_never_look_like_a_hold(tmp_path, monkeypatch):
    Path("qa-ai.toml").write_text('[redaction]\nextra_patterns = ["([unclosed"]\n', encoding="utf-8")
    assert cli.main(["triage", str(FIX / "junit_pytest.xml")]) == 3
    Path("qa-ai.toml").unlink()
    monkeypatch.setattr("qa_ai.triage.gate", lambda *a, **k: 1 / 0)
    assert cli.main(["triage", str(FIX / "junit_pytest.xml"), "--gate"]) == 3


def test_create_jira_without_settings_still_writes_reports(tmp_path):
    out = tmp_path / "o"
    assert cli.main(["triage", str(FIX / "junit_pytest.xml"), "--out", str(out), "--create-jira"]) == 0
    assert (out / "triage_report.html").is_file() and (out / "jira_drafts.json").is_file()


def test_claude_confidence_does_not_change_severity(tmp_path, monkeypatch):
    from qa_ai import triage as tri
    from qa_ai.schemas import FailureTriage, TriageResult
    monkeypatch.setattr(tri.llm, "mode", lambda: "claude")

    def fake(system, user, schema, offline, **k):
        assert "tests.api.test_payments" not in user.split("<failures>")[1].split('"test_id"')[1][:40]
        return TriageResult(release_recommendation="ok", triages=[FailureTriage(
            test_id="F1", category="product_bug", confidence=0.99, reasoning="r", root_cause_hint="h",
            file_jira_ticket=True, jira_summary="s", jira_description="d", jira_priority="Highest",
            suggested_action="a"), FailureTriage(
            test_id="tests.made.up::x", category="product_bug", confidence=1, reasoning="r", root_cause_hint="h",
            file_jira_ticket=True, jira_summary="s", jira_description="d", jira_priority="Highest", suggested_action="a")])
    monkeypatch.setattr(tri.llm, "structured", fake)
    res = tri.triage(FIX / "junit_pytest.xml", tmp_path / "o", Config(), Redactor(), use_history=False)
    top = res["result"].triages
    assert all(t.test_id != "tests.made.up::x" for t in top)             # invented id ignored
    claude_row = next(t for t in top if t.reasoning.startswith("[Claude"))
    assert claude_row.confidence == 0.6 and "99% sure" in claude_row.reasoning
