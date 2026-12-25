"""Chat input safety checks and moderation (English + Hinglish blocklist, then LLM)."""

from __future__ import annotations

import asyncio
import re

from app.llm import LLMClient

MAX_CHAT_LENGTH = 500
MODERATION_TIMEOUT_SECONDS = 2.0

# Whole-word/phrase patterns so benign words like "match" or "classic" are never falsely flagged.
BLOCKLIST_TERMS: tuple[str, ...] = (
    # English
    "fuck",
    "fucking",
    "fucked",
    "shit",
    "asshole",
    "bastard",
    "bitch",
    "cunt",
    "dick",
    "idiot",
    "moron",
    "stupid",
    "loser",
    "kill yourself",
    "kys",
    "go die",
    # Hinglish
    "chutiya",
    "chutiye",
    "madarchod",
    "behenchod",
    "bhenchod",
    "bhosdike",
    "bsdk",
    "gandu",
    "gaandu",
    "harami",
    "kamina",
    "kutta",
    "kutti",
    "randi",
    "saala",
    "mc",
    "bc",
    "bkl",
    "lodu",
    "lavde",
    "ullu",
)

_BLOCKLIST_PATTERN = re.compile(
    r"\b(?:" + "|".join(re.escape(term) for term in BLOCKLIST_TERMS) + r")\b",
    re.IGNORECASE,
)

# Block active HTML/script vectors in untrusted chat input.
_UNSAFE_HTML_PATTERN = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|svg|img|style|link|meta)\b|javascript\s*:|\bon\w+\s*=",
    re.IGNORECASE,
)


def check_local_safety(text: str) -> tuple[bool, str | None]:
    """Return (allowed, reason) using fast, deterministic local rules."""
    if _UNSAFE_HTML_PATTERN.search(text):
        return False, "Message contains disallowed HTML or script content."

    if _BLOCKLIST_PATTERN.search(text):
        return False, "Message blocked for abusive language."

    return True, None


async def moderate_chat_message(
    text: str,
    llm_client: LLMClient | None,
    timeout_seconds: float = MODERATION_TIMEOUT_SECONDS,
) -> tuple[bool, str | None]:
    """Apply local blocklist first, then LLM with strict 2s timeout.

    If the LLM is unavailable or times out, local blocklist results still apply.
    """
    allowed, reason = check_local_safety(text)
    if not allowed:
        return False, reason

    if llm_client is None or not llm_client.enabled:
        return True, None

    try:
        llm_allowed = await asyncio.wait_for(
            llm_client.moderate_text(text, timeout_seconds=timeout_seconds),
            timeout=timeout_seconds,
        )
    except (asyncio.TimeoutError, Exception):
        return True, None

    if llm_allowed is False:
        return False, "Message blocked by moderation."
    return True, None
