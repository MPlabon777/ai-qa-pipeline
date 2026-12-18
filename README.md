# AI QA Pipeline — AI writes the tests → CI runs them → AI triages failures into Jira

An end-to-end, AI-augmented QA workflow built with **Python, Playwright, PyTest, requests, Claude (Anthropic API), GitHub Actions, Jira and Slack/Teams**.

It runs **45 UI and API tests against three public practice applications that were built with bugs planted in them**, finds **23 real bugs**, and has the AI sort every failure into app bug / broken test / flaky / environment, with Jira drafts for the bugs.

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
| `tests/` (root) | Saucedemo UI suite (Playwright, Page Object Model in `tests/pages/`) with a screenshot on every failure |
| `tests/toolshop/` | Toolshop UI suite: catalog, search, sorting, cart math, login, contact form (17 cases) |
| `tests/api/` | API suite with `requests`: restful-booker and the Toolshop REST API: status codes, schema, auth, CRUD, validation (13 cases) |
| `.github/workflows/qa-pipeline.yml` | CI on push/PR, nightly on weekdays, and manual runs |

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
pip install -r requirements.txt
python -m playwright install chromium

# 1) AI writes the tests
python -m qa_ai generate requirements/checkout_requirements.md --code

# 2) Run everything (or pick:  -m toolshop  |  -m api  |  -m "not demo_failure")
python -m pytest --junitxml=output/junit.xml

#    Control: same Toolshop tests on the clean twin - all should pass
$env:TOOLSHOP_URL="https://practicesoftwaretesting.com"; $env:TOOLSHOP_API_URL="https://api.practicesoftwaretesting.com"
python -m pytest -m "toolshop or api" -k "not restful"
Remove-Item Env:TOOLSHOP_URL, Env:TOOLSHOP_API_URL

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
2. Run `pytest` across the three practice sites: 45 tests, 25 red.
3. Run `triage` and open the HTML report. The "Failures by site" table shows 23 app bugs with Jira drafts, one broken test (no ticket) and one flaky test, plus a "HOLD" release recommendation.
4. Show the control run: the same Toolshop tests pass on the clean twin, proving the red ones are real bugs.
5. Show `.github/workflows/qa-pipeline.yml`: the same flow runs on every push and nightly, and posts to Slack/Teams.
6. Next steps: connect it to our Jira project and our app's staging URL (`BASE_URL` env var), then add the API key.

## Design notes

- **Structured outputs.** Claude's responses are validated against Pydantic schemas (`qa_ai/schemas.py`), so the pipeline never parses free text.
- **Grounded code generation.** The generator is given the real page-object source and told to skip any case it can't express, instead of guessing selectors.
- **Human in the loop.** Tickets are drafts by default. Generated tests carry the `ai_generated` marker so people can review them before merging.
- **Honest results on shared public sites.** Tests use a demo account other visitors can't lock (`customer2@`), find products by search rather than catalog position, and pick seeded data, so a stranger's activity can't create a fake bug. Known limit: the sort test checks the first page only.
- **Bot protection on CI runners.** Toolshop's website sits behind Cloudflare, which shows a "verifying you are not a bot" page to GitHub's cloud runners. The UI tests detect that page and skip with the reason instead of reporting fake failures, and the triage counts it as an environment problem. The Toolshop UI suite runs fully from a normal connection (your PC); its API, Restful-booker and Saucedemo suites run everywhere. The tests never try to get past the bot check.
- **No duplicate tickets.** Each Jira ticket is labelled with a hash of its test id and looked up before filing, so nightly runs on the planted-bug sites don't re-file the same bugs.
- **Cost and resilience.** Offline mode is used when there's no key and after an API error, so CI never fails because of the AI step.
