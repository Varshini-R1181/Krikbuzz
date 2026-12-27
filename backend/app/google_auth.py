"""Server-side verification for Google Identity Services ID tokens."""

from __future__ import annotations

import re
import time
from typing import Any

from google.auth.exceptions import GoogleAuthError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

ALLOWED_GOOGLE_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})
GOOGLE_PW_PREFIX = "google:"

_UNSAFE_NAME_HTML_RE = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|svg|img|style|link|meta)\b|javascript\s*:|\bon\w+\s*=",
    re.IGNORECASE,
)


class GoogleTokenError(ValueError):
    """Raised when a Google ID token fails verification or required claim checks."""


def make_google_pw_sentinel(sub: str) -> str:
    return f"{GOOGLE_PW_PREFIX}{sub}"


def is_google_account(pw_hash: str) -> bool:
    return pw_hash.startswith(GOOGLE_PW_PREFIX)


def _sanitize_display_name(raw_name: Any, email: str) -> str:
    candidate = str(raw_name).strip() if isinstance(raw_name, str) else ""
    if candidate and not _UNSAFE_NAME_HTML_RE.search(candidate):
        return candidate[:120]

    local_part = email.split("@", 1)[0].strip()
    if local_part and not _UNSAFE_NAME_HTML_RE.search(local_part):
        return local_part[:120]
    return "Fan"


def verify_google_id_token(credential: str, client_id: str) -> dict[str, str]:
    """Verify signature, audience, issuer, expiry, and verified email for a Google ID token."""
    token = credential.strip()
    expected_aud = client_id.strip()
    if not token or not expected_aud:
        raise GoogleTokenError("Invalid Google sign-in token.")

    try:
        claims = id_token.verify_oauth2_token(
            token,
            google_requests.Request(),
            expected_aud,
        )
    except (ValueError, GoogleAuthError) as exc:
        raise GoogleTokenError("Invalid or expired Google sign-in token.") from exc

    if not isinstance(claims, dict):
        raise GoogleTokenError("Invalid Google sign-in token.")

    aud = claims.get("aud")
    if isinstance(aud, list):
        aud_ok = expected_aud in aud
    else:
        aud_ok = aud == expected_aud
    if not aud_ok:
        raise GoogleTokenError("Google token audience mismatch.")

    iss = claims.get("iss")
    if iss not in ALLOWED_GOOGLE_ISSUERS:
        raise GoogleTokenError("Invalid Google token issuer.")

    exp = claims.get("exp")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or exp <= time.time():
        raise GoogleTokenError("Google sign-in token has expired.")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub or len(sub) > 200 or any(ch.isspace() for ch in sub):
        raise GoogleTokenError("Invalid Google account identifier.")

    email = claims.get("email")
    if not isinstance(email, str) or "@" not in email or len(email.strip()) > 255:
        raise GoogleTokenError("Google account did not provide a valid email.")

    if claims.get("email_verified") is not True:
        raise GoogleTokenError("Google email address is not verified.")

    normalized_email = email.strip().lower()
    safe_name = _sanitize_display_name(claims.get("name"), normalized_email)
    return {"sub": sub, "email": normalized_email, "name": safe_name}
