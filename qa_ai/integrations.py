"""Jira + Slack/Teams integrations. Dry-run (writes JSON payloads) unless credentials are set.

Guard rails: everything is redacted before it is sent or written, one ticket per root cause (cluster),
a per-run ticket cap, a confidence floor, severity-based priority (never chosen by the AI), and error
messages that never print URLs (a webhook URL is itself a secret).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path

import requests

from . import audit
from .config import Config
from .redact import Redactor, redact_obj

TIMEOUT = 20
JIRA_ENV = ["JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"]
_JIRA_MARKUP = [r"\[~[^\]]+\]", r"\[[^|\]]*\|https?://[^\]]+\]"]  # @mentions and links injected via model text


class IntegrationError(Exception):
    """A misconfigured integration the user asked for (exit code 3)."""


def jira_missing() -> list[str]:
    return [k for k in JIRA_ENV if not os.getenv(k)]


def _dedupe_label(key: str) -> str:
    return "ai-triage-" + hashlib.sha1(key.encode()).hexdigest()[:10]


def _err(e: Exception) -> str:
    """Exception summary without URLs or response bodies."""
    status = getattr(getattr(e, "response", None), "status_code", None)
    return f"{type(e).__name__}" + (f" (HTTP {status})" if status else "")


def _send(method: str, url: str, **kw) -> requests.Response:
    """One retry on HTTP 429 honouring Retry-After (capped at 30s)."""
    r = requests.request(method, url, timeout=TIMEOUT, **kw)
    if r.status_code == 429:
        try:
            wait = min(int(r.headers.get("Retry-After", "5")), 30)
        except ValueError:   # HTTP-date form or garbage
            wait = 5
        time.sleep(max(wait, 1))
        r = requests.request(method, url, timeout=TIMEOUT, **kw)
    return r


def file_jira_tickets(triages, scores: dict, out_dir: Path, create: bool, cfg: Config,
                      redactor: Redactor, ai_mode: bool, allow_ai_tickets: bool) -> dict[str, str]:
    """Returns {test_id: ticket key / 'draft' / 'same as <test>'}. One ticket per root-cause cluster."""
    base = os.getenv("JIRA_BASE_URL", "").rstrip("/")
    if create and jira_missing():   # keep the run (reports, verdict) - just don't file
        print("[jira] WARNING: --create-jira needs " + ", ".join(jira_missing()) +
              " (set them in .env or CI secrets) - writing drafts instead")
        create = False
    elif create and not base.startswith("https://"):
        print("[jira] WARNING: JIRA_BASE_URL must start with https:// - writing drafts instead")
        create = False
    live = create and (allow_ai_tickets or not ai_mode)
    if create and not live:
        print("[jira] Claude-mode tickets need a human OK: add --allow-ai-tickets to file them; kept as drafts")

    # Draft every product bug the gate takes seriously; only confident ones may be filed for real.
    candidates = [t for t in triages if t.category == "product_bug" and t.confidence >= cfg.min_confidence]
    candidates.sort(key=lambda t: -scores[t.test_id].risk)
    drafts, tickets, filed_for = [], {}, {}
    for t in candidates:
        s = scores[t.test_id]
        if s.cluster in filed_for:                      # same root cause as a ticket already handled
            tickets[t.test_id] = f"same as {filed_for[s.cluster].split('::')[-1]}"
            continue
        if len(filed_for) >= cfg.jira_max_tickets:
            tickets[t.test_id] = "not filed (max_tickets reached)"
            continue
        filed_for[s.cluster] = t.test_id
        label = _dedupe_label(t.test_id)
        desc = t.jira_description
        for pattern in _JIRA_MARKUP:
            desc = re.sub(pattern, "[removed]", desc)
        desc += f"\n\n*Risk:* {s.explain}\n*Suite:* {s.suite} / area: {s.area}"
        fields = redact_obj({
            "summary": t.jira_summary[:250],
            "description": desc,
            "issuetype": {"name": os.getenv("JIRA_ISSUE_TYPE", cfg.jira_issue_type)},
            "priority": {"name": cfg.jira_priority.get(s.severity, "Medium")},
            "labels": [*cfg.jira_labels, label, f"severity-{s.severity.lower()}"],
        }, redactor)
        if cfg.jira_component:
            fields["components"] = [{"name": cfg.jira_component}]
        if not live or t.confidence < cfg.jira_min_confidence:
            drafts.append(fields)
            tickets[t.test_id] = "draft" if not live else "draft (below jira min_confidence)"
            continue
        auth = (os.environ["JIRA_EMAIL"], os.environ["JIRA_API_TOKEN"])
        project = os.environ["JIRA_PROJECT_KEY"]
        fields["project"] = {"key": project}
        try:
            jql = f'project = "{project}" AND labels = "{label}" AND statusCategory != Done'
            found = _send("GET", f"{base}/rest/api/3/search/jql",
                          params={"jql": jql, "maxResults": 1, "fields": "key"}, auth=auth)
            if not found.ok:  # never create blindly: a failed dedupe search would duplicate tickets every run
                print(f"[jira] duplicate check failed (HTTP {found.status_code}) for {t.test_id} - kept as draft")
                drafts.append(fields)
                tickets[t.test_id] = "draft (dedupe check failed)"
                continue
            if found.json().get("issues"):
                tickets[t.test_id] = found.json()["issues"][0]["key"] + " (existing)"
                continue
            r = _send("POST", f"{base}/rest/api/2/issue", json={"fields": fields}, auth=auth)
            if r.status_code == 400 and "priority" in r.text:  # project without a priority field
                fields.pop("priority")
                r = _send("POST", f"{base}/rest/api/2/issue", json={"fields": fields}, auth=auth)
            r.raise_for_status()
            key = (r.json() or {}).get("key") if r.headers.get("content-type", "").startswith("application/json") else None
            if not key:
                raise requests.RequestException("Jira answered without an issue key")
            tickets[t.test_id] = key
            audit.record("jira_create", "jira", json.dumps(fields), key=tickets[t.test_id])
        except (requests.RequestException, ValueError) as e:
            print(f"[jira] could not create ticket for {t.test_id}: {_err(e)}")
            drafts.append(fields)
            tickets[t.test_id] = "draft (Jira error)"
    if drafts:
        path = out_dir / "jira_drafts.json"
        path.write_text(json.dumps(drafts, indent=2), encoding="utf-8")
        print(f"[jira] {len(drafts)} ticket draft(s) -> {path}"
              + ("" if create else "  (dry-run: use --create-jira with JIRA_* set to file them)"))
    return tickets


def notify_chat(gate, stats: dict, counts: dict, tickets: dict, redactor: Redactor) -> None:
    slack, teams = os.getenv("SLACK_WEBHOOK_URL"), os.getenv("TEAMS_WEBHOOK_URL")
    run_url = ""
    if os.getenv("GITHUB_RUN_ID"):
        run_url = (f"{os.getenv('GITHUB_SERVER_URL')}/{os.getenv('GITHUB_REPOSITORY')}"
                   f"/actions/runs/{os.getenv('GITHUB_RUN_ID')}")
    headline = f"{gate.verdict} - {stats['passed']}/{stats['total']} tests passed, {stats['failed']} failed"
    lines = [", ".join(f"{k}: {v}" for k, v in counts.items() if v) or "no failures",
             *gate.reasons[:3],
             *[f"• {tid.split('::')[-1]} → {key}" for tid, key in tickets.items()
               if not key.startswith(("same as", "not filed"))][:10]]
    lines = [redactor(x) for x in lines]

    def esc(s: str) -> str:  # Slack mrkdwn control characters
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    payloads = []
    if slack:
        text = f":robot_face: *{esc(headline)}*\n" + "\n".join(esc(x) for x in lines)
        payloads.append(("Slack", slack, {"text": text + (f"\n<{run_url}|Open CI run>" if run_url else "")}))
    if teams:  # Teams Workflows webhooks expect an Adaptive Card
        body = [{"type": "TextBlock", "text": headline, "weight": "Bolder", "size": "Medium", "wrap": True}]
        body += [{"type": "TextBlock", "text": x, "wrap": True} for x in lines]
        card = {"type": "AdaptiveCard", "version": "1.4", "body": body,
                "$schema": "http://adaptivecards.io/schemas/adaptive-card.json"}
        if run_url:
            card["actions"] = [{"type": "Action.OpenUrl", "title": "Open CI run", "url": run_url}]
        payloads.append(("Teams", teams, {"type": "message", "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}))
    if not payloads:
        print("[notify] dry-run (set SLACK_WEBHOOK_URL or TEAMS_WEBHOOK_URL):\n" + headline + "\n" + "\n".join(lines))
        return
    for name, url, payload in payloads:
        try:
            _send("POST", url, json=payload).raise_for_status()
            audit.record("notify", name, json.dumps(payload))
            print(f"[notify] {name} message sent")
        except requests.RequestException as e:
            print(f"[notify] {name} failed: {_err(e)}")
