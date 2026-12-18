"""Append-only audit trail: what was sent where, when, how big - never the content itself."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from . import __version__

_PATH: Path | None = None
_RUN = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def configure(out_dir: Path) -> None:
    global _PATH
    _PATH = out_dir / "audit.jsonl"


def record(event: str, destination: str = "", payload: str | bytes | None = None, **fields) -> None:
    if _PATH is None:
        return
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run": _RUN,
             "version": __version__, "event": event, "destination": destination}
    if payload is not None:
        data = payload.encode() if isinstance(payload, str) else payload
        entry.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    entry.update({k: v for k, v in fields.items() if v is not None})
    try:
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        with _PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError as e:
        print(f"[qa-ai] could not write audit log {_PATH}: {type(e).__name__}")
