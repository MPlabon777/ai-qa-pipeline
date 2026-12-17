"""Thin wrapper around the Anthropic SDK.

- Real mode: Claude (claude-opus-5-5) with structured outputs validated by Pydantic.
- Offline mode: used when no Anthropic credentials are available (or QA_AI_OFFLINE=1),
  so the demo and CI run for free. Each caller supplies its own deterministic fallback.
"""
from __future__ import annotations

import os
from typing import Callable, TypeVar

from pydantic import BaseModel

MODEL = os.getenv("QA_AI_MODEL", "claude-opus-5-5")
T = TypeVar("T", bound=BaseModel)


def _has_credentials() -> bool:
    if os.getenv("QA_AI_OFFLINE") == "1":
        return False
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    # `ant auth login` stores a profile under ANTHROPIC_CONFIG_DIR, else
    # %APPDATA%\Anthropic on Windows, else ~/.config/anthropic.
    dirs = [os.getenv("ANTHROPIC_CONFIG_DIR"), os.path.expanduser("~/.config/anthropic")]
    if os.getenv("APPDATA"):
        dirs.append(os.path.join(os.environ["APPDATA"], "Anthropic"))
    return any(d and os.path.isdir(os.path.join(d, "credentials")) for d in dirs)


def mode() -> str:
    return "claude" if _has_credentials() else "offline"


def structured(
    system: str,
    user: str,
    schema: type[T],
    offline: Callable[[], T],
    effort: str = "medium",
) -> T:
    """Ask Claude for output matching `schema`; use `offline()` when there are no credentials."""
    if not _has_credentials():
        return offline()

    import anthropic

    client = anthropic.Anthropic()
    try:
        # Server-side refusal fallback: if a safety classifier declines, the API
        # re-runs the request on a fallback model inside the same call.
        response = client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,  # non-streaming limit; stop_reason max_tokens -> offline fallback
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort},
            output_format=schema,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        print("[qa_ai] Anthropic credentials rejected - falling back to offline mode.")
        return offline()
    except anthropic.RateLimitError:
        print("[qa_ai] Rate limited by the Claude API - falling back to offline mode.")
        return offline()
    except anthropic.APIStatusError as e:
        reason = e.body.get("error", {}).get("message", "") if isinstance(e.body, dict) else ""
        print(f"[qa_ai] Claude API error {e.status_code}{': ' + reason if reason else ''} - falling back to offline mode.")
        return offline()
    except anthropic.APIConnectionError:
        print("[qa_ai] Could not reach the Claude API - falling back to offline mode.")
        return offline()
    except Exception as e:  # e.g. output that fails schema validation - never break CI over the AI step
        print(f"[qa_ai] Could not use Claude's answer ({type(e).__name__}: {e}) - falling back to offline mode.")
        return offline()

    if response.stop_reason in ("refusal", "max_tokens") or response.parsed_output is None:
        print(f"[qa_ai] No structured answer (stop_reason={response.stop_reason}) - using offline result.")
        return offline()
    return response.parsed_output
