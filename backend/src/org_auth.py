"""Organization identity authentication: Firebase ID tokens (RS256 JWKS) and local/CI test tokens."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import threading
import time
from typing import Any, Callable
import urllib.request

from domain.invariants import DomainError

GOOGLE_JWKS_URL = (
    "https://www.googleapis.com/service_accounts/v1/jwk/"
    "securetoken@system.gserviceaccount.com"
)
# ASN.1 DigestInfo prefix for SHA-256 in EMSA-PKCS1-v1_5
_SHA256_DIGEST_INFO_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")

_JWKS_LOCK = threading.Lock()
_JWKS_CACHE: dict[str, Any] = {"keys": {}, "expires_at": 0.0}


@dataclass(frozen=True)
class OrgIdentity:
    uid: str
    email: str
    email_verified: bool
    auth_mode: str = "firebase"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    if not isinstance(data, str) or not data:
        raise ValueError("Invalid base64url segment")
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _is_test_auth_allowed() -> bool:
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") and os.environ.get("NIYOJAN_ALLOW_TEST_AUTH") != "1":
        return False
    return (
        os.environ.get("NIYOJAN_AUTH_MODE", "").lower() == "test"
        or bool(os.environ.get("NIYOJAN_TEST_AUTH_SECRET"))
    )


def _get_test_auth_secret() -> bytes:
    secret = os.environ.get("NIYOJAN_TEST_AUTH_SECRET") or "niyojan-local-test-auth-secret"
    return secret.encode("utf-8")


def issue_test_token(
    uid: str,
    email: str,
    *,
    email_verified: bool = True,
    exp: int | None = None,
    secret: str | None = None,
) -> str:
    """Issue an HMAC-SHA256 signed test token for local/CI org auth."""
    now_epoch = int(time.time())
    header = {"alg": "HS256", "typ": "NIYOJAN_TEST"}
    payload = {
        "uid": uid,
        "sub": uid,
        "email": email.strip().lower(),
        "email_verified": email_verified,
        "iat": now_epoch,
        "exp": exp if exp is not None else now_epoch + 3600,
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    key = secret.encode("utf-8") if secret is not None else _get_test_auth_secret()
    sig = hmac.new(key, signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def _fetch_google_jwks() -> dict[str, dict[str, Any]]:
    now = time.monotonic()
    with _JWKS_LOCK:
        if _JWKS_CACHE["keys"] and now < float(_JWKS_CACHE["expires_at"]):
            return dict(_JWKS_CACHE["keys"])

    req = urllib.request.Request(GOOGLE_JWKS_URL, method="GET")
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    keys = {k["kid"]: k for k in data.get("keys", []) if isinstance(k, dict) and "kid" in k}
    with _JWKS_LOCK:
        _JWKS_CACHE["keys"] = keys
        _JWKS_CACHE["expires_at"] = now + 3600.0
    return keys


def _verify_rs256_pkcs1(jwk: dict[str, Any], signing_input: bytes, signature: bytes) -> bool:
    if jwk.get("kty") != "RSA":
        return False
    n_bytes = _b64url_decode(jwk["n"])
    e_bytes = _b64url_decode(jwk["e"])
    n = int.from_bytes(n_bytes, "big")
    e = int.from_bytes(e_bytes, "big")
    k = len(n_bytes)
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    m = pow(s, e, n)
    em = m.to_bytes(k, "big")
    digest = hashlib.sha256(signing_input).digest()
    t = _SHA256_DIGEST_INFO_PREFIX + digest
    ps_len = k - len(t) - 3
    if ps_len < 8:
        return False
    expected = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + t
    return hmac.compare_digest(em, expected)


def authenticate_org_bearer(
    token: str,
    now_epoch: int,
    *,
    jwks_fetcher: Callable[[], dict[str, dict[str, Any]]] | None = None,
) -> OrgIdentity:
    """Verify an organization Bearer token (Firebase RS256 ID token or local/CI test token)."""
    parts = token.split(".")
    if len(parts) != 3:
        raise DomainError(401, "UNAUTHENTICATED", "Invalid organization bearer token.")

    h_b64, p_b64, s_b64 = parts
    try:
        header = json.loads(_b64url_decode(h_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
        sig_bytes = _b64url_decode(s_b64)
    except Exception as exc:
        raise DomainError(401, "UNAUTHENTICATED", "Malformed organization bearer token.") from exc

    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise DomainError(401, "UNAUTHENTICATED", "Malformed organization bearer token.")

    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    alg = header.get("alg")

    if alg == "HS256" and header.get("typ") == "NIYOJAN_TEST":
        if not _is_test_auth_allowed():
            raise DomainError(401, "UNAUTHENTICATED", "Test authentication is not enabled.")
        expected_sig = hmac.new(_get_test_auth_secret(), signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected_sig, sig_bytes):
            raise DomainError(401, "UNAUTHENTICATED", "Invalid test token signature.")
        auth_mode = "test"
    elif alg == "RS256":
        project_id = os.environ.get("NIYOJAN_FIREBASE_PROJECT_ID", "").strip()
        if not project_id:
            raise DomainError(401, "UNAUTHENTICATED", "Firebase project is not configured.")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise DomainError(401, "UNAUTHENTICATED", "Missing Firebase key id.")
        try:
            jwks = (jwks_fetcher or _fetch_google_jwks)()
        except Exception as exc:
            raise DomainError(503, "AUTH_UNAVAILABLE", "Unable to fetch identity keys.") from exc
        jwk = jwks.get(kid)
        if jwk is None or not _verify_rs256_pkcs1(jwk, signing_input, sig_bytes):
            raise DomainError(401, "UNAUTHENTICATED", "Invalid Firebase ID token signature.")
        expected_iss = f"https://securetoken.google.com/{project_id}"
        if payload.get("aud") != project_id or payload.get("iss") != expected_iss:
            raise DomainError(401, "UNAUTHENTICATED", "Invalid Firebase token audience or issuer.")
        auth_mode = "firebase"
    else:
        raise DomainError(401, "UNAUTHENTICATED", "Unsupported token algorithm.")

    exp = payload.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= now_epoch:
        raise DomainError(401, "UNAUTHENTICATED", "Organization session token has expired.")

    uid = payload.get("sub") or payload.get("uid")
    email = payload.get("email")
    email_verified = payload.get("email_verified")
    if not isinstance(uid, str) or not uid.strip():
        raise DomainError(401, "UNAUTHENTICATED", "Missing user id claim.")
    if not isinstance(email, str) or "@" not in email:
        raise DomainError(401, "UNAUTHENTICATED", "Missing email claim.")
    if email_verified is not True:
        raise DomainError(403, "EMAIL_UNVERIFIED", "Verified email is required.")

    return OrgIdentity(
        uid=uid.strip(),
        email=email.strip().lower(),
        email_verified=True,
        auth_mode=auth_mode,
    )
