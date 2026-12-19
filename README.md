# AI QA Pipeline — AI writes the tests → CI runs them → AI triages failures into Jira

[![AI QA Pipeline](https://github.com/MPlabon777/ai-qa-pipeline/actions/workflows/qa-pipeline.yml/badge.svg)](https://github.com/MPlabon777/ai-qa-pipeline/actions/workflows/qa-pipeline.yml)

> **New here, or not technical?** Start with **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**: plain-language steps with screenshots. On Windows, after installing Python, you just double-click **`run-demo.bat`**. It installs everything, runs the tests in a visible browser and opens the report. To check your own team's results, drag the test-results file onto **`check-my-results.bat`**. To test **any website without writing tests**, double-click **`scan-a-website.bat`** and type its address.

![The report qa-ai produces: verdict and top risks first](docs/images/01-report-verdict.png)


An end-to-end, AI-augmented QA workflow built with **Python, Playwright, PyTest, requests, Claude (Anthropic API), GitHub Actions, Jira and Slack/Teams**.

**For corporate teams:** a risk-based priority model your team configures, a deterministic release gate (SHIP / CONDITIONAL / HOLD), redaction of secrets and personal data, an AI on/off policy, an audit log, and a `qa-ai` command that works with test results from **any** tool that writes JUnit XML. See [docs/ANALYSIS.md](docs/ANALYSIS.md) for what it tests and how it prioritises, and [SECURITY.md](SECURITY.md) for data handling.

The demo runs **45 UI and API tests against three public practice applications that were built with bugs planted in them**, finds **23 real bugs**, and has the AI sort every failure into app bug / broken test / flaky / environment, with Jira drafts for the bugs.

```
 requirements.md/.docx/.pdf
          │  qa-ai generate  (Claude or rules; redacted)
          ▼
 prioritised test cases P1-P4 (JSON · Markdown · Jira/Xray CSV)  +  pytest/Playwright code for review
          │
          ▼  GitHub Actions: pytest --junitxml
 JUnit XML results from any tool  (+ screenshots on failure)
          │  qa-ai triage  (rules for all, Claude re-checks the riskiest; redacted)
          ▼
 each failure → product_bug | test_bug | flaky | environment  →  risk S1-S4 (impact x likelihood x novelty)
          ├─► release gate: SHIP / CONDITIONAL / HOLD  (exit 1 on HOLD with --gate)
          ├─► Jira bug per root cause (deduplicated, capped, priority from severity)
          ├─► Slack / Teams summary
          └─► HTML report · GitHub job summary · audit log · artifacts
```

## Use it on your own project (5 minutes)

**Install** (Python 3.11+). Pick one:

| From | Command |
|---|---|
| GitHub, latest | `pip install "qa-ai-triage[docx,pdf] @ git+https://github.com/MPlabon777/ai-qa-pipeline"` |
| GitHub, a fixed version | `pip install "qa-ai-triage[docx,pdf] @ git+https://github.com/MPlabon777/ai-qa-pipeline@v0.4.0"` |
| A release file | download `qa_ai_triage-0.4.0-py3-none-any.whl` from the GitHub Release, then `pip install qa_ai_triage-0.4.0-py3-none-any.whl` |
| PyPI, once published | `pip install "qa-ai-triage[docx,pdf]"` |
| A clone, to develop it | `pip install -e ".[all]"` |

The package is called `qa-ai-triage` (the name `qa-ai` was already taken on PyPI); the command it installs is `qa-ai`. `[docx,pdf]` adds Word and PDF requirements input. Leave it out if you only triage test results. `pipx install` works the same way and keeps it in its own environment.

```powershell
cd C:\path\to\your-project
qa-ai init        # writes qa-ai.toml (suites, business risk areas, gate), .env.example, .gitignore entries
qa-ai doctor      # shows what is set up and what is missing
```

1. **Tell it what matters.** In `qa-ai.toml`, list your business areas with an impact from 1 (cosmetic) to 5 (money, security, legal), and the words that appear in their test names:
   ```toml
   [[risk.areas]]
   name = "payments"
   impact = 5
   keywords = ["payment", "checkout", "refund"]
   ```
2. **Test cases from a story:** `qa-ai generate specs/story-123.docx`. You get P1-P4 cases, a Jira/Xray import CSV and a list of questions for the PO.
3. **Triage any test run:** run your tests with a JUnit report, then `qa-ai triage results.xml`.

   | Tool | JUnit report |
   |---|---|
   | pytest | `pytest --junitxml=results.xml` |
   | Playwright (JS) | `npx playwright test --reporter=junit` |
   | Cypress | `mocha-junit-reporter` |
   | Jest | `jest-junit` |
   | Maven / Gradle | surefire XML reports |
   | .NET | `dotnet test --logger junit` |
4. **No tests yet? Scan the website:** `qa-ai scan https://your-site.com` (install with `[scan]`, then `python -m playwright install chromium` once). See [Scan any website](#scan-any-website-no-test-code) below.
5. **In CI:** add the GitHub Action after your test step (below). On any other CI, run `qa-ai triage results.xml --gate --notify`: it exits 1 only when the release gate says HOLD.

### Scan any website (no test code)

`qa-ai scan <address>` opens the site in a real browser, follows its links (same site only, up to `--max-pages`, default 20) and checks every page. The results go through the same triage, so you get the same report, severities, Jira drafts and SHIP / CONDITIONAL / HOLD verdict.

```powershell
pip install "qa-ai-triage[scan] @ git+https://github.com/MPlabon777/ai-qa-pipeline"
python -m playwright install chromium          # once: the test browser
qa-ai scan https://your-site.com               # report: output/scan/triage_report.html
qa-ai scan https://staging.your-site.com --max-pages 50 --gate   # CI: exit 1 on HOLD
```

| Checked on every page | Checked once for the site |
|---|---|
| Loads without an HTTP error, a blank page or a "not found" screen (catches soft 404s in single-page apps) | HTTPS is used |
| Every link on the page works (including links that open an error page) | A made-up address answers 404 |
| No JavaScript errors; images load | `/sitemap.xml` is a real sitemap |
| Title, exactly one main heading (h1), meta description | Pages don't all share one title |
| Accessibility basics: page language, image alt text, named links and buttons, labelled form fields | |
| Fits a 375 px phone screen; load time within `--budget` (8 s) | |

**Read-only and polite:** it only opens pages and follows links on the site you named. It never submits forms, clicks buttons, logs in or sends data; honours `robots.txt` (except for the address you gave it); waits `--delay` seconds between pages; checks at most 150 extra links over HTTP; skips pages behind a login (HTTP 401/403) instead of reporting them; and stops at a bot-protection page instead of trying to get past it. Only scan sites you own or are allowed to test.

**What it can't do:** it doesn't know what your site is *supposed* to do, so it finds broken things (pages, links, images, layout, basics), not wrong business behaviour such as a wrong price. For that, write tests and use `qa-ai triage`. Pages behind a login are skipped. The accessibility checks are a quick first pass, not a full WCAG audit.

Scan findings are scored by their own risk areas (broken pages and links = 4, phone layout / page content / accessibility / speed = 2, search visibility = 1), so a missing description never blocks a release while a broken page can.

### GitHub Action

```yaml
      - name: Run tests
        run: npx playwright test --reporter=junit    # any tool that writes JUnit XML
        env:
          PLAYWRIGHT_JUNIT_OUTPUT_NAME: results.xml
        continue-on-error: true                    # let the triage decide what blocks

      - name: Triage
        if: always()
        uses: MPlabon777/ai-qa-pipeline@v0          # or @v0.4.0 to pin exactly
        with:
          junit: results.xml
          notify: "true"                            # Slack/Teams, if a webhook is set
          create-jira: ${{ github.ref == 'refs/heads/main' }}
        env:                                        # all optional
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          JIRA_BASE_URL: ${{ secrets.JIRA_BASE_URL }}
          JIRA_EMAIL: ${{ secrets.JIRA_EMAIL }}
          JIRA_API_TOKEN: ${{ secrets.JIRA_API_TOKEN }}
          JIRA_PROJECT_KEY: ${{ secrets.JIRA_PROJECT_KEY }}
          SLACK_WEBHOOK_URL: ${{ secrets.SLACK_WEBHOOK_URL }}
```

What the action does:
1. Installs qa-ai. It only sets up Python when the runner has no Python 3.11+, so it never changes the Python your job already uses.
2. Restores the failure history from the cache.
3. Triages the results and writes the verdict to the job summary.
4. Uploads the report as an artifact (kept 7 days).
5. **Fails the step on HOLD.** Set `fail-on-hold: "false"` to only warn. Bad input or a setup problem always fails the step.

| Input | Default | Meaning |
|---|---|---|
| `junit` | (required) | Path to the JUnit XML report |
| `config` | auto | Path to `qa-ai.toml` (else `qa-ai.toml` / `pyproject [tool.qa-ai]`, else defaults) |
| `fail-on-hold` | `true` | Fail the step when the verdict is HOLD |
| `create-jira` / `allow-ai-tickets` | `false` | File real tickets / allow AI-written ones without review |
| `notify` | `false` | Post to Slack/Teams |
| `offline` | `false` | Never call Claude |
| `history` | `true` | Track new vs recurring failures across runs (cached) |
| `upload-report` / `retention-days` / `artifact-name` | `true` / `7` / auto | Report artifact |
| `out` | `qa-ai-report` | Report folder |

**Outputs:** `verdict` (SHIP / CONDITIONAL / HOLD), `exit-code` (0 done, 1 HOLD, 2 bad input, 3 setup problem) and `report` (path to the HTML report). For example, `if: steps.triage.outputs.verdict == 'HOLD'`.

This repo's own CI uses the same action (`uses: ./`), so every push tests it. While the repo is private, other repositories can use the action only if they belong to the same account and the repo allows it (Settings → Actions → General → Access). Otherwise make the repo public, or copy `action.yml` into your organisation's actions repo.

### Releases

Bump `__version__` in `qa_ai/__init__.py`, then push a matching tag: `git tag v0.4.0`, then `git push origin v0.4.0`. The release workflow (`.github/workflows/release.yml`) then:
1. Checks that the tag matches the version.
2. Runs the unit tests.
3. Builds the wheel and source package and test-installs the wheel in a clean environment.
4. Publishes a GitHub Release with both files attached.
5. Moves the `v0` tag, so `@v0` users get the update.

Publishing to PyPI is ready but off. The GitHub side (the `pypi` environment) is already set up. To turn it on:
1. On pypi.org, under **Your account → Publishing → Add a new pending publisher**, enter:

   | Field | Value |
   |---|---|
   | PyPI project name | `qa-ai-triage` |
   | Owner | `MPlabon777` |
   | Repository name | `ai-qa-pipeline` |
   | Workflow name | `release.yml` |
   | Environment name | `pypi` |
2. Set the repository variable `PYPI_PUBLISH` to `true`.
3. Publish: either push the next version tag, or for an existing release go to **Actions → Release → Run workflow** and enter its tag, for example `v0.4.0`.

No PyPI token is stored anywhere.

| Command | Does |
|---|---|
| `qa-ai init` / `qa-ai doctor` | Set up / check the setup |
| `qa-ai generate <doc> [--code]` | Prioritised test cases (+ automation code to review) |
| `qa-ai triage <junit.xml>` | Risk-ranked triage, verdict, report, Jira drafts |
| `--gate` | Exit 1 when the verdict is HOLD |
| `--create-jira` / `--allow-ai-tickets` | File real tickets (AI-written ones need the second flag) |
| `--notify` | Post to Slack/Teams |
| `--offline` | Never call Claude |
| `--show-payload` | Show what would be sent to Claude, send nothing |
| `--require-ai` | Fail instead of falling back to rules |

Exit codes: `0` done · `1` gate HOLD · `2` bad input · `3` config or integration problem.

### How priority is decided

`risk = business impact (1-5, from qa-ai.toml) x likelihood it is a real bug (1-5) x novelty (new 1.5 / recurring 1 / flip-flopping 0.7)`

| Risk | Severity | Means |
|---|---|---|
| 20+ | S1 | HOLD the release |
| 12-19 | S2 | HOLD the release |
| 6-11 | S3 | Fix soon (CONDITIONAL) |
| under 6 | S4 | Low |

Every row in the report shows its own calculation. Claude can re-classify a failure and explain it, but never sets severity or the verdict. Full details are in [docs/ANALYSIS.md](docs/ANALYSIS.md).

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
| `qa_ai/llm.py` | Claude client (`claude-opus-5-5`, structured outputs, server-side refusal fallback) with an AI policy switch, redaction, size caps and `--show-payload`. **Offline mode**: with no key, or policy off, rule-based fallbacks run instead, so the demo and CI cost nothing |
| `qa_ai/scan.py` | `qa-ai scan`: read-only crawler (Playwright) with page and site checks, writes JUnit XML for the triage |
| `qa_ai/scoring.py` | Risk score, severity S1-S4, failure history, root-cause grouping, release gate |
| `qa_ai/config.py` | `qa-ai.toml` / `pyproject [tool.qa-ai]` settings with safe defaults; `.env` loading |
| `qa_ai/redact.py`, `qa_ai/audit.py` | Secret and personal-data masking; append-only audit log (sizes and hashes, never content) |
| `qa-ai.toml` | The demo project's settings: suites and business risk areas for the three practice sites |
| `tests/unit/` | 76 unit tests for the tool itself (JUnit from pytest, Jest and Maven; scoring; gate; redaction; config; CLI; scan checks), no network |
| `tests/` (root) | Saucedemo UI suite (Playwright, Page Object Model in `tests/pages/`) with a screenshot on every failure |
| `tests/toolshop/` | Toolshop UI suite: catalog, search, sorting, cart math, login, contact form (17 cases) |
| `tests/api/` | API suite with `requests`: restful-booker and the Toolshop REST API: status codes, schema, auth, CRUD, validation (13 cases) |
| `run-demo.bat` / `run-demo.sh` | One-click demo: install, run the tests in a visible browser, triage, open the report |
| `check-my-results.bat` | Drag a JUnit XML file onto it and get the report |
| `scan-a-website.bat` | Type a website address and get the scan report |
| `docs/GETTING_STARTED.md` | Plain-language guide with screenshots, for non-technical users |
| `action.yml` | The reusable GitHub Action (`uses: MPlabon777/ai-qa-pipeline@v0`) |
| `pyproject.toml` | Package `qa-ai-triage`, which installs the `qa-ai` command |
| `.github/workflows/release.yml` | Tag `vX.Y.Z` → tests, build, GitHub Release with the wheel, `v0` tag moved, optional PyPI |
| `.github/workflows/qa-pipeline.yml` | CI on push/PR and manual runs: unit tests, demo suites, control run, triage and gate. A nightly schedule is included but commented out in this demo |

## Sites under test

| Site | Type | Why |
|---|---|---|
| [Saucedemo](https://www.saucedemo.com) | UI | Demo shop with "problem" users that trigger bugs |
| [Toolshop with bugs](https://with-bugs.practicesoftwaretesting.com) | UI + REST API | Practice store with planted bugs. Its **clean twin** ([UI](https://practicesoftwaretesting.com), [API](https://api.practicesoftwaretesting.com)) runs the same code without them |
| [Restful-booker](https://restful-booker.herokuapp.com) | REST API | Booking API built for API-testing practice, with known validation bugs |

**Proof the failures are real bugs, not bad tests:** CI runs the same Toolshop tests against the clean twin (`TOOLSHOP_URL` / `TOOLSHOP_API_URL`), and all 23 pass there.

## Bugs found (latest run: 45 tests, 20 passed, 25 failed)

| Site | Bug caught | Test |
|---|---|---|
| Toolshop UI | Every sort option (name A-Z/Z-A, price low-high/high-low) returns the reverse order | `test_sort_orders_products` ×4 |
| Toolshop UI | No pagination: only 9 products can be reached | `test_home_lists_priced_products_with_pagination` |
| Toolshop UI | Menu shows "UNDEFINED"; typos "Contakt", "Serch", "Sorth"; Home link opens Contact | `test_navigation_and_toolbar_labels` |
| Toolshop UI | Search with no results shows no "no products found" message | `test_search_without_matches_shows_empty_state` |
| Toolshop UI | "+" quantity button does nothing; add to cart errors with "Oeps, something went wrong." | `test_quantity_selector_and_add_to_cart` |
| Toolshop UI | Cart line price shows $00.00 | `test_cart_line_prices_and_total_add_up` |
| Toolshop UI | After signing in, the account menu with the user's name never appears | `test_demo_customer_can_sign_in` |
| Toolshop UI | Empty login shows a server error instead of "required" messages | `test_empty_login_shows_field_validation` |
| Toolshop UI | Contact form accepts "not-an-email" | `test_contact_form_validates_required_fields_and_email_format` |
| Toolshop UI | Subject list contains "Error 101: Subject not found" and "Error 202: Translation error" | `test_contact_subject_options` |
| Toolshop API | `is_rental` / `is_location_offer` returned as ints, not booleans | `test_products_list_schema_and_response_time` |
| Toolshop API | Brand filter reports 27 results, more than the whole catalog (26) | `test_search_and_filters_return_matching_products` |
| Toolshop API | A made-up product id returns product 1 instead of 404 | `test_unknown_product_id_returns_404` |
| Toolshop API | `/users/me` leaks the password hash | `test_users_me_requires_auth_and_hides_password` |
| Toolshop API | Unauthenticated DELETE /brands is not rejected with 401 | `test_delete_brand_requires_auth` |
| Restful-booker | Missing required fields gives 500 instead of 400 | `test_create_booking_missing_required_fields_returns_400` |
| Restful-booker | Booking with checkout before checkin is accepted | `test_create_booking_rejects_invalid_values` |
| Restful-booker | `totalprice: "abc"` is accepted and saved as null | `test_create_booking_rejects_invalid_values` |
| Saucedemo | Z→A sort doesn't reorder; last-name field drops input (`problem_user`) | `demo_failure` tests |

## Triage demo: one failure of each kind

The Saucedemo suite also has **4 tests marked `demo_failure`** so every triage category shows up in a demo:

| Test | Why it fails | Expected triage |
|---|---|---|
| `test_problem_user_sort_z_to_a` | App bug: Z→A sort doesn't reorder | product_bug → Jira |
| `test_problem_user_last_name_is_kept` | App bug: last-name field drops input | product_bug → Jira |
| `test_login_with_outdated_locator` | Test uses a stale selector `#login-btn` | test_bug |
| `test_performance_glitch_user_login_within_budget` | Login takes ~5 s against a 1.5 s budget | flaky / performance |

## Run it locally (Windows / macOS / Linux)

```powershell
pip install -e ".[all]"
python -m playwright install chromium

# 1) AI writes prioritised test cases (+ code for review in output/testgen/generated)
qa-ai generate requirements/checkout_requirements.md --code

# 2) Run the demo suites (or pick:  -m toolshop  |  -m api  |  -m "not demo_failure")
python -m pytest --ignore=tests/unit --junitxml=output/junit.xml

#    Control: same Toolshop tests on the clean twin - all should pass
$env:TOOLSHOP_URL="https://practicesoftwaretesting.com"; $env:TOOLSHOP_API_URL="https://api.practicesoftwaretesting.com"
python -m pytest -m "toolshop or api" -k "not restful"
Remove-Item Env:TOOLSHOP_URL, Env:TOOLSHOP_API_URL

# 3) Risk-ranked triage and release verdict
qa-ai triage output/junit.xml --notify

# Unit tests for the tool itself
python -m pytest tests/unit --confcutdir=tests/unit -q
start output/triage/triage_report.html      # macOS: open, Linux: xdg-open
```

### Turning on the real integrations (all optional)

Copy `.env.example` to `.env` (it is loaded automatically), set the variables in your shell, or add them as GitHub repository secrets. `qa-ai doctor` shows what it found.

- `ANTHROPIC_API_KEY`: uses Claude instead of offline rules for generation and triage.
- `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN`, `JIRA_PROJECT_KEY`: add `--create-jira` to file real bugs. Without these, drafts go to `output/triage/jira_drafts.json`.
- `SLACK_WEBHOOK_URL` or `TEAMS_WEBHOOK_URL`: with `--notify`, the run summary is posted to that channel.
- `--gate`: exits with code 1 when the release gate says HOLD. `--fail-on-product-bug` still works as an alias, but now follows the severity-based gate instead of stopping on any bug.
- Behind a company proxy: set `HTTPS_PROXY`, plus `SSL_CERT_FILE` and `REQUESTS_CA_BUNDLE` for your company certificate (see [SECURITY.md](SECURITY.md)).

## Outputs

- `output/testgen/*_cases.md|json`, `*_jira_import.csv`: generated test cases
- `output/testgen/generated/test_*_generated.py`: generated automation for review (real Playwright code in Claude mode; skeletons in offline mode). Move it into `tests/` through a normal pull request.
- `output/junit.xml`, `output/screenshots/*.png`: test results and evidence
- `output/triage/triage_report.html|md`, `triage_result.json`, `risk_scores.json`, `jira_drafts.json`, `audit.jsonl`: triage results, risk calculation and audit trail
- `.qa-ai/history.json`: last 10 outcomes per test, used to spot new and flip-flopping failures (cache it in CI)

## 5-minute demo script

1. Show `requirements/checkout_requirements.md`, then run `generate`. Open the Markdown cases and the Jira CSV.
2. Run `pytest` across the three practice sites: 45 tests, 25 red.
3. Run `triage` and open the HTML report. The **HOLD** banner explains itself: the worst bugs are the security ones (an API that returns password hashes, a delete that needs no login), ahead of catalog sorting. Open "why" on any row to see its risk calculation.
4. Show the control run: the same Toolshop tests pass on the clean twin, proving the red ones are real bugs.
5. Show `.github/workflows/qa-pipeline.yml`: the same flow runs on every push (and nightly once enabled), posts to Slack/Teams, and blocks the merge on a HOLD when `QA_GATE_ENFORCE` is on.
6. Next steps: connect it to our Jira project and our app's staging URL (`BASE_URL` env var), then add the API key.

## Design notes

- **Structured outputs.** Claude's responses are validated against Pydantic schemas (`qa_ai/schemas.py`), so the pipeline never parses free text.
- **Grounded code generation.** The generator is given the real page-object source and told to skip any case it can't express, instead of guessing selectors.
- **Human in the loop.** Tickets are drafts by default, and AI-written tickets need `--allow-ai-tickets` to be filed. Generated tests are written to `output/` and reviewed before they reach `tests/`.
- **Deterministic priority.** Severity and the release verdict come from `qa-ai.toml` and a published formula, so they are the same in rule-based and Claude mode and can be audited.
- **Honest results on shared public sites.** Tests use a demo account other visitors can't lock (`customer2@`), find products by search rather than catalog position, and pick seeded data, so a stranger's activity can't create a fake bug. Known limit: the sort test checks the first page only.
- **Bot protection on CI runners.** Toolshop's website sits behind Cloudflare, which shows a "verifying you are not a bot" page to GitHub's cloud runners. The UI tests detect that page and skip with the reason instead of reporting fake failures, and the triage counts it as an environment problem. The Toolshop UI suite runs fully from a normal connection (your PC); its API, Restful-booker and Saucedemo suites run everywhere. The tests never try to get past the bot check.
- **No duplicate tickets.** Each Jira ticket is labelled with a hash of its test id and looked up before filing, so nightly runs don't re-file the same bugs. Variations of one test failing the same way share a single ticket.
- **Cost and resilience.** Rule-based mode is used when there's no key and after an API error, so CI never fails because of the AI step. The report says so, and the verdict becomes CONDITIONAL; use `--require-ai` to fail instead.
