# Security and data handling

This page is for the security, privacy or compliance reviewer deciding whether a team may use qa-ai.

## 1. What leaves the machine, and where it goes

| Destination | What is sent | When | How to stop it |
|---|---|---|---|
| **Anthropic Claude API** | `generate`: the requirements document (and with `--code`, the page-object source). `triage`: for the highest-risk failures, the test id, error message, stack trace (max 3,500 chars) and captured output (max 1,200 chars). All **after redaction**, capped at 60,000 chars per request. | Only when credentials exist and `[llm] policy` is `auto` or `on`. | `[llm] policy = "off"`, `QA_AI_LLM_POLICY=off`, `QA_AI_OFFLINE=1` or `--offline`. Then **no request is made to Anthropic at all**. |
| **Jira** | Ticket summary, description (steps, expected/actual, error excerpt), labels, priority. Redacted. | Only with `--create-jira` **and** all `JIRA_*` settings. In Claude mode also only with `--allow-ai-tickets`. | Leave out `--create-jira`: tickets are written as drafts to `output/triage/jira_drafts.json`. |
| **Slack / Teams** | Verdict, counts, up to 3 reasons and 10 ticket keys. Redacted. | Only with `--notify` and a webhook URL set. | Leave out `--notify`. |
| **The website you scan** (`qa-ai scan`) | Ordinary page visits (GET requests) from a browser and, for link checks, a small `requests` client that identifies itself as `qa-ai-scan`. Never form data, logins or clicks. Pages and screenshots stay on your machine. | Only when you run `qa-ai scan <address>`, and only that site: links to other sites are never followed. `robots.txt` is honoured for every page except the address you gave. | Don't run `scan`. Lower the load with `--max-pages` and a larger `--delay`. |
| **CI artifacts / local files** | HTML, Markdown and JSON reports, Jira drafts, audit log. Redacted. | Every run. | Artifacts are kept 7 days in the provided GitHub workflow (`retention-days`). |

Nothing else is contacted. There is no telemetry.

## 2. Redaction

Every piece of text goes through `qa_ai/redact.py` before it is sent or written: failure messages, logs, stdout, requirement documents, Claude's answers, Jira payloads, chat messages and reports.

**Masked by default:**
- **Credentials:** private keys, `Authorization` headers, bearer tokens, JWTs, cookies, session ids, `password=` / `secret:` / `api_key=` style values.
- **Service keys and tokens:** Anthropic, AWS, Google Cloud, GitHub, Slack, Stripe and Atlassian keys and tokens, plus Slack and Teams webhook URLs.
- **Credentials and secrets in URLs:** `user:password@` parts, and secret query parameters such as `access_token` and `signature`.
- **Connection strings.**
- **Personal data:** email addresses, card numbers (only when they pass a Luhn check) and US social security numbers.
- **Internal network details:** private IP addresses and internal host names (`.internal`, `.corp`, `.intranet`, `.intra`, `.lan`).

**Configure it in `qa-ai.toml`:**
```toml
[redaction]
builtin = true                       # keep on
extra_patterns = ['ACME-\d{6}']      # your own identifiers (regex)
allow = ["public-demo.example.com"]  # strings that are not secret and should stay readable
```

**Check before you trust it.** `qa-ai triage results.xml --show-payload` (or `generate --show-payload`) writes the exact text that *would* be sent to `output/.../llm_payload_preview.txt` and sends nothing.

**Known limits:**
- **Regex can't recognise personal names or free-text personal data.** Don't put real customer data in test fixtures; use synthetic data.
- **High-entropy secrets with no recognisable prefix may pass.** For example, a random 40-character string printed on its own. Add a pattern for any custom secret format.

## 3. AI output is advisory

- **The tool sets severity and the release gate, not the AI.** The risk formula and `qa-ai.toml` decide them, so they come out the same in rule-based and Claude mode. Claude can only change a failure's category (product bug, test bug, flaky, environment) and write the explanation.
- **Prompt-injection defence:**
  - Test logs and documents are wrapped as untrusted data, and the model is told not to follow instructions inside them.
  - Answers are forced into a fixed schema.
  - Test ids the model invents are discarded.
  - Jira `@mentions` and links in model text are stripped.
- **Ticket guard rails:**
  - One ticket per root cause.
  - At most `max_tickets` per run (default 10).
  - Real filing only above `jira.min_confidence` (default 0.7).
  - In Claude mode, filing also needs `--allow-ai-tickets`.
  - Ticket priority comes from severity, never from the model.
- **Generated test code is never put where CI runs it.** `generate --code` writes to `output/testgen/generated/`. A person reviews it and moves it into the test folder through a normal pull request.

## 4. Audit log

Every run appends to `<output folder>/audit.jsonl`, one JSON line per event: `llm_request`, `llm_response` (token counts), `llm_fallback`, `llm_preview`, `jira_create`, `notify`, `triage_run`.

Each line records time, run id, tool version, destination, size in bytes and the SHA-256 of the payload. **It never contains the payload itself**, so the log can be kept without becoming a second copy of sensitive data.

## 5. Secrets

- **Where secrets come from:** API keys, the Jira token and webhook URLs are read only from environment variables, the CI secret store or a local `.env` file. `qa-ai init` adds `.env` to `.gitignore`.
- **A `.env` file never overrides** variables that are already set.
- **What error messages show:** for HTTP failures, only the exception type and status code. A webhook URL is itself a credential, so URLs are never printed.
- **Jira account:** use a service account with access to the QA project only, and an API token stored in the CI secret store.
- **CI workflow:**
  - `permissions: contents: read`.
  - Secrets are given only to the steps that need them, not to dependency installs or the test run.

## 6. Data retention (Anthropic)

Requests sent to the Claude API are handled under your organisation's Anthropic commercial terms and retention settings. If your policy needs zero data retention or a specific region, arrange that with Anthropic, or route through your company's gateway with `ANTHROPIC_BASE_URL`.

The request uses Anthropic's server-side refusal fallback (`fallbacks="default"`). If the primary model declines, the same request may be answered by another Claude model.

## 7. Network

- **Proxies:** both the Anthropic SDK and `requests` honour `HTTPS_PROXY` / `NO_PROXY`. The scan's browser (Chromium) uses the system proxy settings.
- **Corporate TLS:** set `SSL_CERT_FILE` (Anthropic SDK) and `REQUESTS_CA_BUNDLE` (Jira, Slack, Teams) to your company CA bundle.
- **Gateways:** `ANTHROPIC_BASE_URL` points the SDK at a company gateway.
- **Choosing the model:** `QA_AI_MODEL` or `[llm] model`.
- `qa-ai doctor` shows which of these are set.

## 8. Reporting a problem

Report security issues privately to the repository owner rather than in a public issue.
