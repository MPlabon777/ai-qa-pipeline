"""qa-ai command line.

Exit codes: 0 = done (SHIP / CONDITIONAL), 1 = release gate says HOLD, 2 = bad input or usage,
3 = configuration or integration problem.
"""
from __future__ import annotations

import argparse
import os
import platform
import sys
from pathlib import Path

from . import __version__, audit, config, llm
from .redact import Redactor

EXAMPLES = """examples:
  qa-ai init                                     write a starter qa-ai.toml in this folder
  qa-ai doctor                                   check setup: config, AI mode, Jira, chat, proxy
  qa-ai generate specs/checkout.md               requirements -> prioritised test cases (+ Jira CSV)
  qa-ai triage results.xml                       JUnit XML from any test tool -> risk-ranked report
  qa-ai triage results.xml --gate                same, and exit 1 when the release gate says HOLD (CI)
  qa-ai triage results.xml --show-payload        write what WOULD be sent to Claude, send nothing

JUnit XML: pytest --junitxml=results.xml | npx playwright test --reporter=junit | jest-junit |
           Cypress mocha-junit-reporter | Maven/Gradle surefire reports | dotnet test --logger junit"""


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="qa-ai", formatter_class=argparse.RawDescriptionHelpFormatter,
                                description="AI-assisted QA: prioritised test cases from requirements, "
                                            "risk-ranked triage of test failures.", epilog=EXAMPLES)
    p.add_argument("--version", action="version", version=f"qa-ai {__version__}")
    # accepted before or after the command name
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", type=Path, default=argparse.SUPPRESS,
                        help="config file (default: qa-ai.toml or pyproject [tool.qa-ai])")
    common.add_argument("--offline", action="store_true", default=argparse.SUPPRESS,
                        help="never call Claude (same as llm policy = off)")
    p.add_argument("--config", type=Path, default=None, help=argparse.SUPPRESS)
    p.add_argument("--offline", action="store_true", default=False, help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="cmd", metavar="command")

    sub.add_parser("init", help="write a starter qa-ai.toml and .env.example")
    sub.add_parser("doctor", parents=[common], help="check the setup and say what to fix")

    g = sub.add_parser("generate", parents=[common], help="requirements doc -> prioritised test cases (+ pytest code)")
    g.add_argument("requirements", type=Path, help="requirements / user story / spec: .md .txt .docx .pdf")
    g.add_argument("--out", type=Path, help="output folder (default from config: output/testgen)")
    g.add_argument("--code", action="store_true", help="also write Playwright/pytest code for review")
    g.add_argument("--code-dir", type=Path, help="where to write generated code (default: output/testgen/generated)")
    g.add_argument("--show-payload", action="store_true", help="write the redacted prompt to a file; send nothing")

    t = sub.add_parser("triage", parents=[common], help="JUnit XML -> risk-ranked triage, release verdict, Jira drafts, report")
    t.add_argument("junit", type=Path, help="JUnit XML report from your test run")
    t.add_argument("--out", type=Path, help="output folder (default from config: output/triage)")
    t.add_argument("--gate", action="store_true", help="exit 1 when the release gate says HOLD (use in CI)")
    t.add_argument("--fail-on-product-bug", action="store_true", help=argparse.SUPPRESS)  # old name of --gate
    t.add_argument("--create-jira", action="store_true", help="really create Jira issues (needs JIRA_* settings)")
    t.add_argument("--allow-ai-tickets", action="store_true",
                   help="with Claude mode, allow --create-jira to file AI-written tickets without review")
    t.add_argument("--notify", action="store_true", help="post the verdict to Slack/Teams (webhook settings)")
    t.add_argument("--show-payload", action="store_true", help="write the redacted prompt to a file; send nothing")
    t.add_argument("--require-ai", action="store_true", help="fail (exit 3) instead of falling back to rules")
    t.add_argument("--no-history", action="store_true",
                   help="don't read or update .qa-ai/history.json (e.g. for a control or one-off run)")
    return p


def _init() -> int:
    target = Path("qa-ai.toml")
    if target.exists():
        print(f"{target} already exists - not overwritten.")
    else:
        target.write_text(config.TEMPLATE.format(project=Path.cwd().name), encoding="utf-8")
        print(f"wrote {target} - edit suites and risk areas to match your product.")
    env = Path(".env.example")
    if not env.exists():
        env.write_text("# Copy to .env (never commit .env). Leave empty to run without AI.\n"
                       "ANTHROPIC_API_KEY=\nJIRA_BASE_URL=https://your-company.atlassian.net\nJIRA_EMAIL=\n"
                       "JIRA_API_TOKEN=\nJIRA_PROJECT_KEY=\nSLACK_WEBHOOK_URL=\nTEAMS_WEBHOOK_URL=\n", encoding="utf-8")
        print(f"wrote {env} - copy it to .env and fill in what you use.")
    gi = Path(".gitignore")
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    add = [x for x in (".env", "output/", ".qa-ai/") if x not in lines]
    if add:
        gi.write_text("\n".join([*lines, *add]) + "\n", encoding="utf-8")
        print(f"added {', '.join(add)} to .gitignore")
    print("next: run your tests with a JUnit report, then `qa-ai triage <report.xml>`. `qa-ai doctor` checks setup.")
    return 0


def _doctor(cfg: config.Config) -> int:
    ok = lambda m: print(f"  [ok]   {m}")    # noqa: E731
    warn = lambda m: print(f"  [warn] {m}")  # noqa: E731
    print(f"qa-ai {__version__} · Python {platform.python_version()} · {platform.system()}")
    ok(f"config: {cfg.source}") if cfg.source != "defaults" else warn("no qa-ai.toml - using defaults (run `qa-ai init`)")
    ok(f"{len(cfg.suites)} suite(s), {len(cfg.areas)} risk area(s); gate blocks on {'/'.join(cfg.block_on)}") \
        if cfg.areas else warn("no risk areas: every failure gets the default impact - add [[risk.areas]]")
    ok(".env loaded") if Path(".env").is_file() else warn("no .env file (fine if settings come from CI secrets)")
    src = llm.credential_source()
    if cfg.llm_policy == "off":
        ok("AI: policy off - nothing is ever sent to Claude")
    elif src:
        ok(f"AI: Claude ({cfg.model}) via {src}; redaction {'on' if cfg.redact_builtin else 'OFF'}")
    else:
        warn("AI: no Anthropic credentials - rule-based mode (set ANTHROPIC_API_KEY or run `ant auth login`)")
    for mod, extra in (("docx", "docx"), ("pypdf", "pdf")):
        try:
            __import__(mod)
            ok(f"{extra} input supported")
        except ImportError:
            warn(f"{extra} input not installed: pip install \"qa-ai-triage[{extra}]\"")
    from .integrations import jira_missing
    miss = jira_missing()
    if not miss:
        base = os.environ["JIRA_BASE_URL"]
        ok("Jira settings present") if base.startswith("https://") else warn("JIRA_BASE_URL should start with https://")
    else:
        warn("Jira: drafts only (missing " + ", ".join(miss) + ")")
    hooks = [n for n in ("SLACK_WEBHOOK_URL", "TEAMS_WEBHOOK_URL") if os.getenv(n)]
    ok("chat: " + ", ".join(hooks)) if hooks else warn("chat: no Slack/Teams webhook (notify prints a dry-run)")
    proxies = [n for n in ("HTTPS_PROXY", "https_proxy", "REQUESTS_CA_BUNDLE", "SSL_CERT_FILE") if os.getenv(n)]
    if proxies:
        ok("network: " + ", ".join(proxies) + " set")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = _parser()
    a = parser.parse_args(argv)
    if not a.cmd:
        parser.print_help()
        return 2
    if a.cmd == "init":
        return _init()

    config.load_dotenv()
    from .integrations import IntegrationError
    from .testgen import InputError as GenInputError
    from .triage import InputError as TriageInputError
    try:
        cfg = config.load(a.config)
        if a.offline:
            cfg.llm_policy = "off"
        if getattr(a, "require_ai", False):
            cfg.llm_policy = "on"
        redactor = Redactor(cfg.redact_builtin, cfg.redact_extra, cfg.redact_allow)
        if a.cmd == "doctor":
            return _doctor(cfg)

        out = a.out or Path(cfg.out_testgen if a.cmd == "generate" else cfg.out_triage)
        out.mkdir(parents=True, exist_ok=True)
        preview = out / "llm_payload_preview.txt" if a.show_payload else None
        if preview and preview.exists():
            preview.unlink()
        llm.configure(cfg.llm_policy, cfg.model, redactor, cfg.max_input_chars, preview)
        audit.configure(out)

        if a.cmd == "generate":
            from . import testgen
            testgen.generate(a.requirements, out, a.code, cfg, a.code_dir)
            return 0
        from . import triage
        res = triage.triage(a.junit, out, cfg, redactor, a.create_jira, a.notify, a.allow_ai_tickets, cfg.rules,
                            use_history=not a.no_history)
        return res["gate"].exit_code if (a.gate or a.fail_on_product_bug) else 0
    except (TriageInputError, GenInputError) as e:
        print(f"[qa-ai] {e}", file=sys.stderr)
        return 2
    except (config.ConfigError, IntegrationError, llm.LLMUnavailable) as e:
        print(f"[qa-ai] {e}", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # a tool crash must never look like a release HOLD (exit 1)
        print(f"[qa-ai] internal error ({type(e).__name__}: {str(e)[:200]}). Please report it with the command "
              "you ran; set QA_AI_DEBUG=1 for the full trace.", file=sys.stderr)
        if os.getenv("QA_AI_DEBUG") == "1":
            raise
        return 3


if __name__ == "__main__":
    sys.exit(main())
