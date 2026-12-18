"""Mask secrets and personal data before text leaves the machine (Claude, Jira, Slack/Teams, reports).

Regex redaction catches structured secrets (tokens, keys, passwords in key=value form, cards,
emails...). It cannot catch free-text personal data such as names - see SECURITY.md.
"""
from __future__ import annotations

import re
from typing import Iterable

# (type, pattern, replacement). Order matters: specific secrets before generic ones.
_BUILTIN: list[tuple[str, str, str]] = [
    ("private_key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", "[REDACTED:private_key]"),
    ("private_key_tail", r"[A-Za-z0-9+/=\s]{16,}-----END [A-Z ]*PRIVATE KEY-----", "[REDACTED:private_key]"),
    ("auth_header", r"(?i)\b((?:proxy-)?authorization\s*[:=]\s*[\"']?)(?:(?:bearer|basic|token|digest)\s+)?[^\s\"',;]{8,}", r"\1[REDACTED:auth]"),
    ("bearer", r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{8,}=*", "Bearer [REDACTED:token]"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*", "[REDACTED:jwt]"),
    ("cookie", r"(?i)\b((?:set-)?cookie\s*:)[^\n]*", r"\1 [REDACTED:cookie]"),
    ("session", r"(?i)\b((?:jsessionid|phpsessid|connect\.sid|sessionid|csrftoken|xsrf-token)=)[^;\s\"']+", r"\1[REDACTED]"),
    ("anthropic_key", r"\bsk-ant-[A-Za-z0-9_-]{20,}", "[REDACTED:anthropic_key]"),
    ("aws_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", "[REDACTED:aws_key]"),
    ("gcp_key", r"\bAIza[0-9A-Za-z_-]{35}\b", "[REDACTED:gcp_key]"),
    ("github_token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b", "[REDACTED:github_token]"),
    ("slack", r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b|https://hooks\.slack\.com/[A-Za-z0-9/_-]+", "[REDACTED:slack]"),
    ("teams_webhook", r"https://[\w.-]+\.(?:webhook\.office\.com|logic\.azure\.com|powerplatform\.com)\S*", "[REDACTED:webhook]"),
    ("stripe_key", r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}", "[REDACTED:stripe_key]"),
    ("atlassian_token", r"\bATATT[A-Za-z0-9_=-]{20,}", "[REDACTED:atlassian_token]"),
    ("url_credentials", r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@]+:[^/\s@]+@", r"\1[REDACTED]@"),
    ("query_secret", r"(?i)([?&](?:access_token|id_token|token|api_key|apikey|sig|signature|password|secret|"
                     r"X-Amz-(?:Signature|Credential|Security-Token))=)[^&\s#\"']+", r"\1[REDACTED]"),
    ("conn_string", r"(?i)\b((?:Password|Pwd|AccountKey|SharedAccessKey|SharedAccessSignature)=)[^;\s\"']+", r"\1[REDACTED]"),
    ("key_value", r"(?i)\b([\w.-]*(?:password|passwd|pwd|passphrase|secret|token|credentials?|"
                  r"(?:api|access|secret|signing|private|encryption|master|client|auth)[_-]?key))([\"']?\s*[:=]\s*[\"']?)(?!\[REDACTED)[^\s\"',;&}\]]{3,}", r"\1\2[REDACTED]"),
    ("email", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "[REDACTED:email]"),
    ("ssn", r"\b\d{3}-\d{2}-\d{4}\b", "[REDACTED:ssn]"),
    ("private_ip", r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b", "[REDACTED:ip]"),
    ("internal_host", r"(?i)\b[a-z0-9.-]+\.(?:internal|corp|intranet|intra|lan)\b", "[REDACTED:host]"),
]
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total, alt = total + d, not alt
    return total % 10 == 0


class Redactor:
    """Compiled redaction rules. A match that is exactly (part of) an `allow` value is kept - so allowing a
    public host keeps that host readable but still masks emails or credentials that merely contain it."""

    def __init__(self, builtin: bool = True, extra: Iterable[str] = (), allow: Iterable[str] = ()):
        rules = list(_BUILTIN) if builtin else []
        rules += [("custom", p, "[REDACTED:custom]") for p in extra]
        self.rules = [(name, re.compile(p), repl) for name, p, repl in rules]
        self.cards = builtin
        self.allow = [a for a in allow if a]

    def _keep(self, text: str) -> bool:
        return any(text == a or text in a for a in self.allow)

    def __call__(self, text: str, counts: dict[str, int] | None = None) -> str:
        if not text:
            return text
        for name, rx, repl in self.rules:
            def sub(m: re.Match, name=name, repl=repl) -> str:
                if self.allow and self._keep(m.group(0)):   # e.g. a public demo host, exactly as allowed
                    return m.group(0)
                if counts is not None:
                    counts[name] = counts.get(name, 0) + 1
                return m.expand(repl)
            text = rx.sub(sub, text)
        if self.cards:
            def card(m: re.Match) -> str:
                digits = re.sub(r"\D", "", m.group())
                if 13 <= len(digits) <= 19 and _luhn_ok(digits):
                    if counts is not None:
                        counts["card"] = counts.get("card", 0) + 1
                    return "[REDACTED:card]"
                return m.group()
            text = _CARD.sub(card, text)
        return text


def redact_obj(obj, redactor: Redactor, counts: dict[str, int] | None = None):
    """Redact every string inside nested dicts/lists (Jira payloads, chat cards)."""
    if isinstance(obj, str):
        return redactor(obj, counts)
    if isinstance(obj, list):
        return [redact_obj(v, redactor, counts) for v in obj]
    if isinstance(obj, dict):
        return {k: redact_obj(v, redactor, counts) for k, v in obj.items()}
    return obj
