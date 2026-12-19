"""Integration tests for Gate 1 Organization Identity, Workspaces, Invites, and Members."""
from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import uuid

import pytest

from handler import create_handler
from org_auth import issue_test_token
from org_repository import InMemoryOrgRepository
from repository import InMemoryRepository
from tests.integration.helpers import create_demo_round, invoke_http


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int_to_b64url(val: int) -> str:
    length = max(1, (val.bit_length() + 7) // 8)
    return _b64url(val.to_bytes(length, "big"))


def _make_test_rsa_keypair() -> tuple[int, int, int]:
    """Deterministic 1024-bit RSA keypair for pure-Python RS256 JWKS tests."""
    p = int(
        "d3ce1f2b5a91c47d8812ef3409ab7c552130495867768594a3b2c1d0e9f8a7b5"
        "c3d1e2f30415263748596a7b8c9daebfc0d1e2f30415263748596a7b8c9daea7",
        16,
    )
    q = int(
        "e5a7b9c1d3e5f7091b2d3f41536577899badcfe0123456789abcdef012345679"
        "876543210fedcba9876543210fedcba9876543210fedcba9876543210fedcbf3",
        16,
    )
    # Find next primes via Fermat/Miller-Rabin so the modulus is guaranteed valid
    def _is_prime(n: int) -> bool:
        if n < 2 or n % 2 == 0:
            return False
        d = n - 1
        s = 0
        while d % 2 == 0:
            d //= 2
            s += 1
        for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29):
            x = pow(a, d, n)
            if x == 1 or x == n - 1:
                continue
            for _ in range(s - 1):
                x = pow(x, 2, n)
                if x == n - 1:
                    break
            else:
                return False
        return True

    while not _is_prime(p):
        p += 2
    while not _is_prime(q):
        q += 2
    n = p * q
    e = 65537
    phi = (p - 1) * (q - 1)
    d = pow(e, -1, phi)
    return n, e, d


def _sign_rs256_jwt(payload: dict, kid: str, n: int, d: int) -> str:
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    h_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")

    digest = hashlib.sha256(signing_input).digest()
    digest_info = bytes.fromhex("3031300d060960864801650304020105000420") + digest
    k = (n.bit_length() + 7) // 8
    ps_len = k - len(digest_info) - 3
    em = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + digest_info
    sig_int = pow(int.from_bytes(em, "big"), d, n)
    sig_bytes = sig_int.to_bytes(k, "big")
    return f"{h_b64}.{p_b64}.{_b64url(sig_bytes)}"


class _Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 4, 1, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: int) -> None:
        self.now = self.now + timedelta(**kwargs)


def _make_org_handler(monkeypatch, clock: _Clock | None = None, jwks_fetcher=None):
    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "test-secret-key")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)
    clk = clock or _Clock()
    repo = InMemoryRepository()
    org_repo = InMemoryOrgRepository()
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk, jwks_fetcher=jwks_fetcher)
    return handler, org_repo, repo, clk


def test_org_auth_modes_lambda_guard_and_token_isolation(monkeypatch) -> None:
    clk = _Clock()
    handler, _, _, _ = _make_org_handler(monkeypatch, clock=clk)
    now_epoch = int(clk().timestamp())

    # 1. Valid test token works on /org/workspaces
    org_tok = issue_test_token("uid-org-1", "organizer@example.org", exp=now_epoch + 3600)
    s, body = invoke_http(handler, "GET", "/org/workspaces", token=org_tok)
    assert s == 200
    assert body == {"workspaces": []}

    # 2. Unverified email is rejected with 403 EMAIL_UNVERIFIED
    unverified_tok = issue_test_token(
        "uid-unv", "unverified@example.org", email_verified=False, exp=now_epoch + 3600
    )
    s_unv, b_unv = invoke_http(handler, "GET", "/org/workspaces", token=unverified_tok)
    assert s_unv == 403
    assert b_unv["code"] == "EMAIL_UNVERIFIED"

    # 3. Demo token cannot access /v1/org/* (401 UNAUTHORIZED)
    round_id, demo_tokens = create_demo_round(handler)
    s_demo_org, b_demo_org = invoke_http(
        handler, "GET", "/org/workspaces", token=demo_tokens["coordinator"]
    )
    assert s_demo_org == 401
    assert b_demo_org["code"] == "UNAUTHENTICATED"

    # 4. Org token cannot access /v1/rounds/* (404 NOT_FOUND / unauthorized for round)
    s_org_round, b_org_round = invoke_http(
        handler, "GET", f"/rounds/{round_id}", token=org_tok
    )
    assert s_org_round == 404
    assert b_org_round["code"] == "NOT_FOUND"

    # 5. Lambda guard blocks test tokens unless NIYOJAN_ALLOW_TEST_AUTH=1
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "niyojan-prod-api")
    s_lam, b_lam = invoke_http(handler, "GET", "/org/workspaces", token=org_tok)
    assert s_lam == 401
    assert b_lam["code"] == "UNAUTHENTICATED"

    monkeypatch.setenv("NIYOJAN_ALLOW_TEST_AUTH", "1")
    s_lam_allow, _ = invoke_http(handler, "GET", "/org/workspaces", token=org_tok)
    assert s_lam_allow == 200


def test_firebase_rs256_jwks_verification(monkeypatch) -> None:
    clk = _Clock()
    now_epoch = int(clk().timestamp())
    n, e, d = _make_test_rsa_keypair()
    kid = "test-kid-1"
    jwks = {
        kid: {
            "kid": kid,
            "kty": "RSA",
            "alg": "RS256",
            "use": "sig",
            "n": _int_to_b64url(n),
            "e": _int_to_b64url(e),
        }
    }

    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "firebase")
    monkeypatch.delenv("NIYOJAN_TEST_AUTH_SECRET", raising=False)
    monkeypatch.setenv("NIYOJAN_FIREBASE_PROJECT_ID", "niyojan-test-proj")
    repo = InMemoryRepository()
    org_repo = InMemoryOrgRepository()
    handler = create_handler(
        repo=repo,
        org_repo=org_repo,
        now_fn=clk,
        jwks_fetcher=lambda: jwks,
    )

    valid_payload = {
        "aud": "niyojan-test-proj",
        "iss": "https://securetoken.google.com/niyojan-test-proj",
        "sub": "fb-uid-123",
        "user_id": "fb-uid-123",
        "email": "Coordinator@Example.Org",
        "email_verified": True,
        "auth_time": now_epoch - 10,
        "iat": now_epoch - 10,
        "exp": now_epoch + 3600,
    }
    fb_tok = _sign_rs256_jwt(valid_payload, kid, n, d)
    s, body = invoke_http(handler, "GET", "/org/workspaces", token=fb_tok)
    assert s == 200
    assert body == {"workspaces": []}

    # Wrong audience fails
    bad_aud_tok = _sign_rs256_jwt({**valid_payload, "aud": "other-project"}, kid, n, d)
    s_bad, b_bad = invoke_http(handler, "GET", "/org/workspaces", token=bad_aud_tok)
    assert s_bad == 401
    assert b_bad["code"] == "UNAUTHENTICATED"


def test_org_workspace_invite_replay_expiry_cross_tenant_and_removal(monkeypatch) -> None:
    clk = _Clock()
    handler, _, _, _ = _make_org_handler(monkeypatch, clock=clk)
    now_epoch = int(clk().timestamp())

    org_tok = issue_test_token("uid-org", "organizer@acme.org", exp=now_epoch + 86400 * 7)
    coord_tok = issue_test_token("uid-coord", "coord@acme.org", exp=now_epoch + 86400 * 7)
    outsider_tok = issue_test_token("uid-out", "outsider@evil.org", exp=now_epoch + 86400 * 7)

    # Create workspace + idempotency replay + KEY_REUSED
    create_key = str(uuid.uuid4())
    s_ws, b_ws = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "Acme Relief"},
        token=org_tok,
        idem_key=create_key,
    )
    assert s_ws == 201
    org_id = b_ws["workspace"]["orgId"]
    assert b_ws["workspace"]["name"] == "Acme Relief"
    assert b_ws["member"]["role"] == "organizer"
    assert b_ws["member"]["status"] == "ACTIVE"

    s_replay, b_replay = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "Acme Relief"},
        token=org_tok,
        idem_key=create_key,
    )
    assert s_replay == 201
    assert b_replay == b_ws

    s_reused, b_reused = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "Different Name"},
        token=org_tok,
        idem_key=create_key,
    )
    assert s_reused == 409
    assert b_reused["code"] == "KEY_REUSED"

    # Cross-tenant outsider cannot list members (403 FORBIDDEN)
    s_cross, b_cross = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/members", token=outsider_tok
    )
    assert s_cross == 403
    assert b_cross["code"] == "FORBIDDEN"

    # Invite coordinator
    s_inv, b_inv = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "coord@acme.org", "role": "coordinator"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_inv == 201
    invite_token = b_inv["inviteToken"]
    assert b_inv["invite"]["role"] == "coordinator"
    assert b_inv["invite"]["email"] == "coord@acme.org"

    # Wrong email cannot accept invite (403 FORBIDDEN)
    s_wrong_email, b_wrong_email = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=outsider_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_wrong_email == 403
    assert b_wrong_email["code"] == "FORBIDDEN"

    # Coordinator accepts invite
    accept_key = str(uuid.uuid4())
    s_acc, b_acc = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=coord_tok,
        idem_key=accept_key,
    )
    assert s_acc == 200
    assert b_acc["member"]["uid"] == "uid-coord"
    assert b_acc["member"]["role"] == "coordinator"

    # Idempotent replay of accept succeeds
    s_acc_rep, b_acc_rep = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=coord_tok,
        idem_key=accept_key,
    )
    assert s_acc_rep == 200
    assert b_acc_rep == b_acc

    # New key replaying already-used invite returns 409 INVITE_USED
    s_acc_used, b_acc_used = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=coord_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_acc_used == 409
    assert b_acc_used["code"] == "INVITE_USED"

    # Coordinator cannot invite organizers (403 FORBIDDEN)
    s_coord_inv, b_coord_inv = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "intake@acme.org", "role": "organizer"},
        token=coord_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_coord_inv == 403
    assert b_coord_inv["code"] == "FORBIDDEN"

    # Organizer updates coordinator's locationIds and then removes them
    s_upd, b_upd = invoke_http(
        handler,
        "PATCH",
        f"/org/workspaces/{org_id}/members/uid-coord",
        {"role": "intake", "locationIds": ["loc-north"]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_upd == 200
    assert b_upd["member"]["role"] == "intake"
    assert b_upd["member"]["locationIds"] == ["loc-north"]

    # Last organizer cannot remove or demote themselves (409 LAST_ORGANIZER)
    s_last, b_last = invoke_http(
        handler,
        "PATCH",
        f"/org/workspaces/{org_id}/members/uid-org",
        {"status": "REMOVED"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_last == 409
    assert b_last["code"] == "LAST_ORGANIZER"

    # Remove coordinator -> immediately loses workspace access (403 FORBIDDEN)
    s_rem, b_rem = invoke_http(
        handler,
        "PATCH",
        f"/org/workspaces/{org_id}/members/uid-coord",
        {"status": "REMOVED"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_rem == 200
    assert b_rem["member"]["status"] == "REMOVED"

    s_after_rem, b_after_rem = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/members", token=coord_tok
    )
    assert s_after_rem == 403
    assert b_after_rem["code"] == "FORBIDDEN"

    # Removed workspace no longer appears in user's active workspaces
    s_list, b_list = invoke_http(handler, "GET", "/org/workspaces", token=coord_tok)
    assert s_list == 200
    assert b_list["workspaces"] == []

    # Expired invite returns 410 INVITE_EXPIRED
    s_exp_inv, b_exp_inv = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "late@acme.org", "role": "volunteer"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_exp_inv == 201
    late_token = b_exp_inv["inviteToken"]

    clk.advance(hours=73)
    late_tok = issue_test_token(
        "uid-late", "late@acme.org", exp=int(clk().timestamp()) + 3600
    )
    s_exp_acc, b_exp_acc = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": late_token},
        token=late_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_exp_acc == 410
    assert b_exp_acc["code"] == "EXPIRED"
