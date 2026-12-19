# qa-ai: what it tests, how it prioritises, how easy it is to use

An analysis by four specialist reviews (QA/test analysis, developer tooling, security and architecture), and what was changed as a result.

## 1. What it tests

qa-ai is not a test suite. It sits on both sides of your existing tests:

| Step | Input | Output |
|---|---|---|
| **Before testing:** `qa-ai generate` | A requirement, user story or spec (`.md`, `.txt`, `.docx`, `.pdf`) | Prioritised test cases (positive, negative, boundary, edge, security, accessibility) as Markdown, JSON and a Jira/Xray/Zephyr import CSV. Optionally Playwright/pytest code for review. |
| **No tests at all:** `qa-ai scan` | A website address | The site crawled read-only in a real browser (same site only, default 20 pages) with general checks on every page: loads, links, images, JavaScript errors, title/heading/description, accessibility basics, phone layout, load time; plus HTTPS, soft 404s and the sitemap. The results go through the same triage below. |
| **After testing:** `qa-ai triage` | A JUnit XML report from **any** test tool: pytest, Playwright, Cypress, Jest, Maven/Gradle, .NET | Each failure classified (product bug, broken test, flaky, environment), risk-scored, grouped by root cause, with a release verdict, Jira drafts or tickets, an HTML report and a Slack/Teams message. |

The repository also contains a **demo**: 45 UI and API tests against three public practice sites (Saucedemo, Toolshop "with bugs", Restful-booker). They show the tool working on real failures. They are an example to copy from, not part of the tool.

**Not covered:**
- Load or performance testing
- Visual regression testing
- Full accessibility audits (such as axe or a screen reader). `qa-ai scan` only checks the basics: page language, image alt text, named links and buttons, labelled form fields
- Business behaviour on a site you have no tests for: `qa-ai scan` finds broken things, not wrong prices or rules
- Cross-browser runs
- API contract testing

qa-ai triages any of these if they produce JUnit XML, but it doesn't run them.

## 2. How it decides priority

### Before this change
- **Generated test cases:** every "happy path" case was P1 and everything else P2, whatever the feature. A sorting test ranked the same as a payment test.
- **Failures:**
  - Every product bug got Jira priority "High".
  - **One** bug of any kind meant "HOLD the release".
  - Only the first 25 failures in file order were looked at; failure #26 was silently dropped, even if it was the payment bug.
- **In Claude mode:** the release decision was free text, so two runs could disagree.

### Now: one explainable formula, configured by the team

```
risk = business impact of the area (1-5) x likelihood it is a real bug (1-5) x novelty (new 1.5 / recurring 1.0 / flip-flopping 0.7)
```

| Risk | Severity | Jira priority | Test-case priority |
|---|---|---|---|
| 20 or more | S1 | Highest | P1: every build (smoke) |
| 12-19 | S2 | High | P2: before each release (regression) |
| 6-11 | S3 | Medium | P3: when time allows |
| under 6 | S4 | Low | P4: nice to have |

- **Business impact** comes from `qa-ai.toml`, where the team lists its areas, for example payments = 5, login = 5, search = 3, cosmetic = 1. Each area has keywords, and anything unmatched gets the default (2).
- **Likelihood** comes from the category and confidence:
  - product bug: 5 at confidence ≥ 75%, 3 at ≥ 50%, 2 below that
  - broken test: 2
  - flaky: 1
  - environment: 1
- **Novelty** comes from a small history file:
  - A test that passed last time and fails now is *new* (×1.5).
  - A test that keeps flipping between pass and fail is down-weighted (×0.7).
- **Every row shows its working,** for example `account & security(5) x product_bug@60%(3) x recurring(1) = 15 -> S2`, so anyone can challenge a priority.
- **Test-case priority** uses the same areas: impact × case type, where happy path and security weigh 3, negative and boundary 2, edge and accessibility 1.

### Release gate (deterministic; Claude can explain but cannot override)

| Verdict | Means | Exit code with `--gate` |
|---|---|---|
| **HOLD** | A product bug at a blocking severity (default S1/S2) with confidence ≥ 60% | 1 |
| **CONDITIONAL** | Only minor or low-confidence bugs; **or** too many environment failures, so results are unreliable; **or** the AI step failed and rules were used | 0 |
| **SHIP** | Only broken-test, flaky or no failures | 0 |

### Nothing is dropped any more
1. Every failure is triaged by the rules and scored.
2. Claude re-checks the `max_ai_failures` highest-risk ones (default 25).
3. The report and Jira cover all failures.
4. Variations of the same test that fail the same way (such as one sort test run for 4 sort orders) are grouped and get **one** ticket. Different bugs are never merged.

## 3. Is it user friendly?

| Before | Now |
|---|---|
| Clone the repo and run `python -m qa_ai` from that folder | `pip install "qa-ai-triage[docx,pdf]"` gives a `qa-ai` command anywhere |
| `.env` was documented but never loaded, so filling it in did nothing | `.env` is loaded automatically; `qa-ai doctor` shows what's set and what's missing |
| No setup help | `qa-ai init` writes a commented `qa-ai.toml`, `.env.example` and `.gitignore` entries |
| Missing file meant a Python traceback; bad XML and "bugs found" both exited 1 | Plain messages that name the fix. Exit codes: 0 done, 1 gate HOLD, 2 bad input, 3 config/integration problem |
| Suites hard-coded to the demo sites; real projects showed "Other" | Suites come from the config, or are guessed from the test folder |
| Report opened with 23 near-identical rows | Verdict banner with reasons first, then the top 5 risks, then counts by suite, then all failures highest-risk first. Explanations and reproduce commands are folded under "why", with links to screenshots |
| `--create-jira` with missing settings silently made drafts | It stops and names the missing settings (exit 3) |
| An AI failure silently switched to rules and could flip the verdict | The switch is shown in the report and makes the verdict CONDITIONAL; `--require-ai` fails instead |

## 4. Corporate readiness

Details are in [SECURITY.md](../SECURITY.md). In short:
- **Redaction** of secrets and personal data before anything goes to Claude, Jira, chat or reports. Verified with planted tokens, passwords, a card number, emails, internal hosts and cookies; none got through.
- **An AI policy switch:** `off` means no request to Anthropic, ever. `--show-payload` shows exactly what would be sent, without sending it.
- **An audit log** of every outgoing call, with size and fingerprint only and never the content.
- **AI-written Jira tickets need a human OK** in Claude mode. Tickets are capped per run, and priority comes from severity, never from the model.
- **AI-generated test code is written outside the test folder,** so it is reviewed before CI can run it.
- **CI follows least privilege:** read-only token, secrets only on the steps that use them, and reports kept 7 days.
- **Unit tests for the tool itself:** 55 tests covering pytest, Jest and Maven JUnit formats, scoring, the gate, redaction, config and the CLI. They run in CI with no network.

## 5. Still open, and worth doing next

- **Real Claude mode is untested end to end;** the Console account has no API credits yet. Rule-based mode is fully tested.
- **History only works where it persists.** It lives in `.qa-ai/history.json`. On CI, cache that folder between runs, or every failure counts as "no history".
- **A GitHub Action (`action.yml`) and release workflow now exist.** No GitLab or Azure DevOps template yet; on those, run `qa-ai triage results.xml --gate` as a script step.
- **Matching is by keywords on test names.** Teams with strict naming may want to tag tests by marker or owner instead.
