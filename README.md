# AI QA Pipeline — AI writes the tests → CI runs them → AI triages failures into Jira

An end-to-end, AI-augmented QA workflow built with **Python, Playwright, PyTest, Claude (Anthropic API), GitHub Actions, Jira and Slack/Teams**.

```
 requirements.md/.docx/.pdf
          │  qa_ai generate  (Claude)
          ▼
 test cases (JSON · Markdown · Jira/Xray CSV)  +  pytest/Playwright code
          │
          ▼  GitHub Actions: pytest --junitxml
 JUnit XML results  (+ screenshots on failure)
          │  qa_ai triage  (Claude)
          ▼
 each failure → product_bug | test_bug | flaky | environment
          ├─► Jira bug for product bugs (deduplicated)
          ├─► Slack / Teams summary + release recommendation
          └─► HTML report · GitHub job summary · artifacts
```

## Why it matters

| Manual today | With this pipeline |
|---|---|
| QA writes test cases from each story by hand | Cases generated in seconds, with coverage gaps flagged for the PO |
| Someone reads every red CI run to find out what broke | Each failure is classified with reasoning and evidence |
| Bugs filed by hand, often duplicated | Jira bugs drafted or filed automatically, deduplicated per test |
| "Is it safe to release?" decided in a meeting | Release recommendation posted to chat after every run |

## What's in the box

| Path | What it is |
|---|---|
| `qa_ai/testgen.py` | Requirements (md/txt/docx/pdf) → structured test suite (Pydantic schema enforced on Claude's output) → JSON, Markdown, Jira CSV, and a pytest module built only from the real page objects |
| `qa_ai/triage.py` | Parses JUnit XML → Claude classifies every failure, gives its confidence and reasoning, and drafts a Jira description and a release recommendation → HTML/MD report |
| `qa_ai/integrations.py` | Jira Cloud REST (create + dedupe by label) and Slack/Teams webhook |
| `qa_ai/llm.py` | Claude client (`claude-opus-5-5`, structured outputs, server-side refusal fallback). **Offline mode**: with no API key, rule-based fallbacks run instead, so the demo and CI cost nothing |
| `tests/` | Playwright + PyTest suite for saucedemo.com with the Page Object Model (`tests/pages/`) and a screenshot on every failure |
| `.github/workflows/qa-pipeline.yml` | CI on push/PR, nightly on weekdays, and manual runs |

The suite has **11 regression tests that pass** and **4 tests marked `demo_failure` that fail on purpose**, one or more per triage category:

| Test | Why it fails | Expected triage |
|---|---|---|
| `test_problem_user_sort_z_to_a` | App bug: Z→A sort doesn't reorder | product_bug → Jira |
| `test_problem_user_last_name_is_kept` | App bug: last-name field drops input | product_bug → Jira |
| `test_login_with_outdated_locator` | Test uses a stale selector `#login-btn` | test_bug |
| `test_performance_glitch_user_login_within_budget` | Login takes ~5 s against a 1.5 s budget | flaky / performance |

## Run it locally (Windows / macOS / Linux)

```powershell
pip install -r requirements.txt
python -m playwright install chromium

# 1) AI writes the tests
python -m qa_ai generate requirements/checkout_requirements.md --code

# 2) Run the suite (exclude the intentional failures with:  -m "not demo_failure")
python -m pytest --junitxml=output/junit.xml

# 3) AI triages the failures
python -m qa_ai triage output/junit.xml --notify
start output/triage/triage_report.html      # macOS: open, Linux: xdg-open
```

### Turning on the real integrations (all optional)

Copy `.env.example`, set the variables in your shell, or add them as GitHub repository secrets:

- `ANTHROPIC_API_KEY`: uses Claude instead of offline rules for generation and triage.
- `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT_KEY`: add `--create-jira` to file real bugs. Without these, drafts go to `output/triage/jira_drafts.json`.
- `SLACK_WEBHOOK_URL` or `TEAMS_WEBHOOK_URL`: with `--notify`, the run summary is posted to that channel.
- `--fail-on-product-bug`: exits with code 1 only when a product bug is found, which you can use as a release gate.

## Outputs

- `output/testgen/*_cases.md|json`, `*_jira_import.csv`: generated test cases
- `tests/generated/test_*_generated.py`: generated automation (real Playwright code in Claude mode; skeletons in offline mode)
- `output/junit.xml`, `output/screenshots/*.png`: test results and evidence
- `output/triage/triage_report.html|md`, `triage_result.json`, `jira_drafts.json`: triage results

## 5-minute demo script

1. Show `requirements/checkout_requirements.md`, then run `generate`. Open the Markdown cases and the Jira CSV.
2. Run `pytest` and point out the 4 red tests.
3. Run `triage` and open the HTML report. Two failures are classified as product bugs with Jira drafts, one as a broken test (no ticket), and one as flaky. The report ends with a "HOLD" release recommendation.
4. Show `.github/workflows/qa-pipeline.yml`: the same flow runs on every push and nightly, and posts to Slack/Teams.
5. Next steps: connect it to our Jira project and our app's staging URL (`BASE_URL` env var), then add the API key.

## Design notes

- **Structured outputs.** Claude's responses are validated against Pydantic schemas (`qa_ai/schemas.py`), so the pipeline never parses free text.
- **Grounded code generation.** The generator is given the real page-object source and told to skip any case it can't express, instead of guessing selectors.
- **Human in the loop.** Tickets are drafts by default. Generated tests carry the `ai_generated` marker so people can review them before merging.
- **Cost and resilience.** Offline mode is used when there's no key and after an API error, so CI never fails because of the AI step.
