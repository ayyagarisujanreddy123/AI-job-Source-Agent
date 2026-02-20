from __future__ import annotations

"""
utils.py — Shared helpers for the AI Job Source Agent pipeline.
Provides retry logic, URL cleaning, error logging, and user-agent rotation.
"""

import asyncio
import logging
import re
from datetime import datetime
from urllib.parse import urlparse, urlunparse

# ---------------------------------------------------------------------------
# Error logger — writes to agent_errors.log
# ---------------------------------------------------------------------------
_error_logger = logging.getLogger("agent_errors")
_error_logger.setLevel(logging.ERROR)

_file_handler = logging.FileHandler("agent_errors.log", mode="a", encoding="utf-8")
_file_handler.setFormatter(logging.Formatter("%(message)s"))
_error_logger.addHandler(_file_handler)

# Also set up a general info logger for console output
logger = logging.getLogger("agent")
logger.setLevel(logging.INFO)
_console = logging.StreamHandler()
_console.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
if not logger.handlers:
    logger.addHandler(_console)


# ---------------------------------------------------------------------------
# retry() — Exponential-backoff wrapper for any async callable
# ---------------------------------------------------------------------------
async def retry(fn, retries: int = 5, backoff: float = 2):
    """
    Call *fn* (an async callable with no args) up to *retries* times.
    On failure, wait with exponential backoff (capped at 30 s).
    Returns the result of fn() on success; re-raises the last exception
    if all attempts fail.
    """
    last_exc = None
    delay = backoff

    for attempt in range(1, retries + 1):
        try:
            return await fn()
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                wait = min(delay, 30)
                logger.warning(
                    "Retry %d/%d failed (%s). Waiting %.1fs…",
                    attempt, retries, exc, wait,
                )
                await asyncio.sleep(wait)
                delay *= 2  # exponential increase
            else:
                logger.error("All %d retries exhausted. Last error: %s", retries, exc)

    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# clean_url() — Normalise a URL string
# ---------------------------------------------------------------------------
def clean_url(url: str) -> str:
    """Strip whitespace, remove fragment, remove trailing slash."""
    url = url.strip()
    if not url:
        return url

    parsed = urlparse(url)
    # Remove fragment, keep everything else
    cleaned = urlunparse(
        (parsed.scheme, parsed.netloc, parsed.path.rstrip("/"),
         parsed.params, parsed.query, "")
    )
    return cleaned


# ---------------------------------------------------------------------------
# log_error() — Append a structured error line to agent_errors.log
# ---------------------------------------------------------------------------
def log_error(company: str, stage: int, error: str) -> None:
    """
    Write one error record.
    Format: [2026-02-17 10:23:01] | Stage 2 | Company: Stripe | Error: …
    """
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    msg = f"[{ts}] | Stage {stage} | Company: {company} | Error: {error}"
    _error_logger.error(msg)


# ---------------------------------------------------------------------------
# get_user_agent() — Returns a realistic Chrome/Win user-agent string
# ---------------------------------------------------------------------------
_USER_AGENTS = [
    (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/121.0.0.0 Safari/537.36"
    ),
    (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
]

_ua_index = 0


def get_user_agent() -> str:
    """Return a user-agent string, rotating through a small pool."""
    global _ua_index
    ua = _USER_AGENTS[_ua_index % len(_USER_AGENTS)]
    _ua_index += 1
    return ua
