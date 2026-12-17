"""Bearer token parsing and constant-time role authentication."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone

from domain.fixture import parse_utc_ms
from domain.invariants import DomainError, RoundState


def extract_bearer_token(headers: dict[str, str]) -> str:
    """Parse Authorization: Bearer <token> header; raise 401 on missing/malformed."""
    auth_value: str | None = None
    for key, value in headers.items():
        if key.lower() == "authorization":
            auth_value = value
            break

    if not auth_value or not isinstance(auth_value, str):
        raise DomainError(401, "UNAUTHENTICATED", "Missing Authorization header.")

    parts = auth_value.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise DomainError(401, "UNAUTHENTICATED", "Invalid Authorization scheme.")

    token = parts[1].strip()
    if not token or any(ch.isspace() for ch in token):
        raise DomainError(401, "UNAUTHENTICATED", "Malformed bearer token.")

    return token


def hash_token(token: str) -> str:
    """Hash ASCII bearer token to lowercase SHA-256 hex digest."""
    try:
        raw = token.encode("ascii")
    except UnicodeEncodeError as exc:
        raise DomainError(401, "UNAUTHENTICATED", "Malformed bearer token.") from exc
    return hashlib.sha256(raw).hexdigest()


def authenticate_round_actor(
    state: RoundState | None,
    token_digest: str,
    now: datetime,
    allowed_actors: tuple[str, ...],
) -> str:
    """Authenticate token digest against round role digests and check expiry/role.

    Returns matched actor ("coordinator", "v1", or "v2").
    Unknown round or non-matching token both return 404 NOT_FOUND.
    Matched expired round returns 410 EXPIRED.
    Valid role without permission returns 403 FORBIDDEN.
    """
    if state is None:
        raise DomainError(404, "NOT_FOUND", "Round not found.")

    matched_actor: str | None = None
    for role in ("coordinator", "v1", "v2"):
        expected_digest = state.role_digests.get(role, "")
        if len(expected_digest) == 64 and hmac.compare_digest(token_digest, expected_digest):
            matched_actor = role

    if matched_actor is None:
        raise DomainError(404, "NOT_FOUND", "Round not found.")

    now_utc = now.astimezone(timezone.utc)
    expires_dt = parse_utc_ms(state.expires_at)
    if now_utc >= expires_dt or int(now_utc.timestamp()) >= state.ttl_epoch:
        raise DomainError(410, "EXPIRED", "This round has expired.")

    if matched_actor not in allowed_actors:
        raise DomainError(403, "FORBIDDEN", "Insufficient permissions for this action.")

    return matched_actor
