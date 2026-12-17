"""Jira + Slack/Teams integrations. Dry-run (writes JSON payloads) unless credentials are set."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import requests

from .schemas import TriageResult

TIMEOUT = 20


def _jira_env() -> dict | None:
    keys = ["JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"]
    vals = {k: os.getenv(k) for k in keys}
    return vals if all(vals.values()) else None


def _dedupe_label(test_id: str) -> str:
    return "ai-triage-" + hashlib.sha1(test_id.encode()).hexdigest()[:10]


def file_jira_tickets(result: TriageResult, out_dir: Path, create: bool) -> dict[str, str]:
    """Returns {test_id: ticket key or 'draft'}. Skips tests that already have an open ticket."""
    drafts, tickets = [], {}
    env = _jira_env() if create else None
    for t in result.triages:
        if not t.file_jira_ticket:
            continue
        label = _dedupe_label(t.test_id)
        fields = {
            "summary": t.jira_summary[:250],
            "description": t.jira_description,
            "issuetype": {"name": os.getenv("JIRA_ISSUE_TYPE", "Bug")},
            "priority": {"name": t.jira_priority},
            "labels": ["ai-triage", "automation", label],
        }
        if env is None:
            drafts.append(fields)
            tickets[t.test_id] = "draft"
            continue
        base, auth = env["JIRA_BASE_URL"].rstrip("/"), (env["JIRA_EMAIL"], env["JIRA_API_TOKEN"])
        fields["project"] = {"key": env["JIRA_PROJECT_KEY"]}
        try:
            jql = f'project = "{env["JIRA_PROJECT_KEY"]}" AND labels = "{label}" AND statusCategory != Done'
            found = requests.get(f"{base}/rest/api/3/search/jql",
                                 params={"jql": jql, "maxResults": 1, "fields": "key"},
                                 auth=auth, timeout=TIMEOUT)
            if not found.ok:  # never create blindly: a failed dedupe search would duplicate tickets every run
                print(f"[jira] duplicate check failed ({found.status_code}) for {t.test_id} - kept as draft")
                drafts.append(fields)
                tickets[t.test_id] = "draft (dedupe check failed)"
                continue
            if found.json().get("issues"):
                tickets[t.test_id] = found.json()["issues"][0]["key"] + " (existing)"
                continue
            r = requests.post(f"{base}/rest/api/2/issue", json={"fields": fields}, auth=auth, timeout=TIMEOUT)
            if r.status_code == 400 and "priority" in r.text:  # project without priority field
                fields.pop("priority")
                r = requests.post(f"{base}/rest/api/2/issue", json={"fields": fields}, auth=auth, timeout=TIMEOUT)
            r.raise_for_status()
            tickets[t.test_id] = r.json()["key"]
        except requests.RequestException as e:
            print(f"[jira] could not create ticket for {t.test_id}: {e}")
            drafts.append(fields)
            tickets[t.test_id] = "draft (Jira error)"
    if drafts:
        (out_dir / "jira_drafts.json").write_text(json.dumps(drafts, indent=2), encoding="utf-8")
        print(f"[jira] {len(drafts)} ticket draft(s) -> {out_dir / 'jira_drafts.json'}"
              + ("" if env else "  (dry-run: set JIRA_* env vars and --create-jira to file them)"))
    return tickets


def notify_chat(result: TriageResult, stats: dict, tickets: dict) -> None:
    slack, teams = os.getenv("SLACK_WEBHOOK_URL"), os.getenv("TEAMS_WEBHOOK_URL")
    counts: dict[str, int] = {}
    for t in result.triages:
        counts[t.category] = counts.get(t.category, 0) + 1
    run_url = ""
    if os.getenv("GITHUB_RUN_ID"):
        run_url = (f"{os.getenv('GITHUB_SERVER_URL')}/{os.getenv('GITHUB_REPOSITORY')}"
                   f"/actions/runs/{os.getenv('GITHUB_RUN_ID')}")
    headline = f"AI test triage - {stats['passed']}/{stats['total']} passed, {stats['failed']} failed"
    lines = [", ".join(f"{k}: {v}" for k, v in counts.items()) or "no failures",
             f"Recommendation: {result.release_recommendation}",
             *[f"• {tid.split('::')[-1]} → {key}" for tid, key in tickets.items()]]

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
            requests.post(url, json=payload, timeout=TIMEOUT).raise_for_status()
            print(f"[notify] {name} message sent")
        except requests.RequestException as e:
            print(f"[notify] {name} failed: {e}")
