"""Integration tests for Gate 2: Locations, Shared Inventory Intake, Shelter Requests, and Mixed Trips."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import uuid

from handler import create_handler
from org_auth import issue_test_token
from org_repository import InMemoryOrgRepository
from repository import InMemoryRepository
from tests.integration.helpers import invoke_http


def _setup_org_with_roles(monkeypatch):
    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "gate2-test-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    now = datetime(2026, 4, 2, 10, 0, 0, tzinfo=timezone.utc)
    now_epoch = int(now.timestamp())
    repo = InMemoryRepository()
    org_repo = InMemoryOrgRepository()
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=lambda: now)

    tokens = {
        "organizer": issue_test_token("uid-org", "org@relief.org", exp=now_epoch + 7200),
        "coordinator": issue_test_token("uid-coord", "coord@relief.org", exp=now_epoch + 7200),
        "intake": issue_test_token("uid-intake", "intake@relief.org", exp=now_epoch + 7200),
        "shelter1": issue_test_token("uid-sh1", "sh1@relief.org", exp=now_epoch + 7200),
        "shelter2": issue_test_token("uid-sh2", "sh2@relief.org", exp=now_epoch + 7200),
    }

    s_ws, b_ws = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "Relief Org"},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_ws == 201
    org_id = b_ws["workspace"]["orgId"]

    # Create 2 hubs and 2 shelters
    s_h1, b_h1 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "North Hub", "type": "hub", "openHours": "08:00-20:00", "lat": 28.61, "lon": 77.20},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_h1 == 201
    hub1_id = b_h1["location"]["locationId"]

    s_h2, b_h2 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "South Hub", "type": "hub", "openHours": "09:00-18:00"},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_h2 == 201
    hub2_id = b_h2["location"]["locationId"]

    s_s1, b_s1 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Shelter Alpha", "type": "shelter", "openHours": "24/7"},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_s1 == 201
    sh1_id = b_s1["location"]["locationId"]

    s_s2, b_s2 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Shelter Beta", "type": "shelter", "openHours": "24/7"},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_s2 == 201
    sh2_id = b_s2["location"]["locationId"]

    # Invite & accept members with scoped locationIds / shelterId
    invites = [
        ("coord@relief.org", "coordinator", [], None, "coordinator"),
        ("intake@relief.org", "intake", [hub1_id], None, "intake"),
        ("sh1@relief.org", "shelter", [], sh1_id, "shelter1"),
        ("sh2@relief.org", "shelter", [], sh2_id, "shelter2"),
    ]
    for email, role, loc_ids, sh_id, tok_key in invites:
        payload = {"email": email, "role": role, "locationIds": loc_ids}
        if sh_id is not None:
            payload["shelterId"] = sh_id
        s_i, b_i = invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/invites",
            payload,
            token=tokens["organizer"],
            idem_key=str(uuid.uuid4()),
        )
        assert s_i == 201
        s_a, _ = invoke_http(
            handler,
            "POST",
            "/org/invites/accept",
            {"inviteToken": b_i["inviteToken"]},
            token=tokens[tok_key],
            idem_key=str(uuid.uuid4()),
        )
        assert s_a == 200

    return handler, org_id, tokens, {"hub1": hub1_id, "hub2": hub2_id, "sh1": sh1_id, "sh2": sh2_id}


def test_intake_idempotency_scoping_and_buckets(monkeypatch) -> None:
    handler, org_id, tokens, locs = _setup_org_with_roles(monkeypatch)

    # Intake user can record at assigned hub1, but NOT at hub2
    intake_key = str(uuid.uuid4())
    s_ok, b_ok = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
        {"variant": "blanket", "quantity": 12, "condition": "new", "notes": "Morning drop"},
        token=tokens["intake"],
        idem_key=intake_key,
    )
    assert s_ok == 201
    assert b_ok["balance"]["usable"] == 12
    assert b_ok["balance"]["quarantined"] == 0

    # Idempotent replay returns same balance without double-counting
    s_rep, b_rep = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
        {"variant": "blanket", "quantity": 12, "condition": "new", "notes": "Morning drop"},
        token=tokens["intake"],
        idem_key=intake_key,
    )
    assert s_rep == 201
    assert b_rep == b_ok

    # KEY_REUSED on different body
    s_reused, b_reused = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
        {"variant": "blanket", "quantity": 5, "condition": "new"},
        token=tokens["intake"],
        idem_key=intake_key,
    )
    assert s_reused == 409
    assert b_reused["code"] == "KEY_REUSED"

    # Damaged intake goes to quarantined
    s_dmg, b_dmg = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
        {"variant": "blanket", "quantity": 3, "condition": "damaged"},
        token=tokens["intake"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_dmg == 201
    assert b_dmg["balance"]["usable"] == 12
    assert b_dmg["balance"]["quarantined"] == 3

    # Intake user denied on unassigned hub2 (403 FORBIDDEN)
    s_deny, b_deny = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub2']}/intake",
        {"variant": "blanket", "quantity": 5, "condition": "good"},
        token=tokens["intake"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_deny == 403
    assert b_deny["code"] == "FORBIDDEN"

    # Shelter role cannot create locations or record intake
    s_sh_loc, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Rogue Hub", "type": "hub", "openHours": "10-12"},
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_sh_loc == 403


def test_shared_six_jacket_race(monkeypatch) -> None:
    handler, org_id, tokens, locs = _setup_org_with_roles(monkeypatch)

    # Stock exactly 6 jacket:M at hub1
    s_in, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
        {"variant": "jacket:M", "quantity": 6, "condition": "good"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_in == 201

    def _reserve(shelter_key: str, tok_key: str):
        return invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/trips",
            {
                "hubId": locs["hub1"],
                "shelterId": locs[shelter_key],
                "lines": [{"variant": "jacket:M", "quantity": 4}],
            },
            token=tokens[tok_key],
            idem_key=str(uuid.uuid4()),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_reserve, "sh1", "organizer")
        f2 = pool.submit(_reserve, "sh2", "coordinator")
        r1 = f1.result()
        r2 = f2.result()

    statuses = sorted([r1[0], r2[0]])
    assert statuses == [201, 409]
    failed = r1 if r1[0] == 409 else r2
    assert failed[1]["code"] == "INSUFFICIENT_STOCK"

    s_inv, b_inv = invoke_http(
        handler,
        "GET",
        f"/org/workspaces/{org_id}/inventory",
        token=tokens["coordinator"],
        query={"locationId": locs["hub1"]},
    )
    assert s_inv == 200
    jm = next(b for b in b_inv["balances"] if b["variant"] == "jacket:M")
    assert jm["usable"] == 2
    assert jm["reserved"] == 4


def test_shelter_request_isolation_reconciliation_and_mixed_trip_cancellation(monkeypatch) -> None:
    handler, org_id, tokens, locs = _setup_org_with_roles(monkeypatch)

    # Stock hub1 with blankets, jacket:M, and hygiene_kit:pack5
    for var, qty in [("blanket", 20), ("jacket:M", 10), ("hygiene_kit:pack5", 15)]:
        s_in, _ = invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/locations/{locs['hub1']}/intake",
            {"variant": var, "quantity": qty, "condition": "new"},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )
        assert s_in == 201

    # Shelter 1 cannot submit a request for Shelter 2 (403 FORBIDDEN)
    s_cross, b_cross = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests",
        {
            "shelterId": locs["sh2"],
            "urgency": "high",
            "deliveryWindow": "18:00-21:00",
            "lines": [{"variant": "blanket", "requested": 10}],
        },
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_cross == 403
    assert b_cross["code"] == "FORBIDDEN"

    # Shelter 1 creates a request for blankets, jacket:L (will be substituted), and hygiene_kit:pack5
    s_req, b_req = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests",
        {
            "shelterId": locs["sh1"],
            "urgency": "critical",
            "deliveryWindow": "20:00-22:00",
            "lines": [
                {"variant": "blanket", "requested": 10},
                {"variant": "jacket:L", "requested": 6},
                {"variant": "hygiene_kit:pack5", "requested": 5},
            ],
        },
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_req == 201
    req_id = b_req["request"]["requestId"]
    assert b_req["request"]["version"] == 1
    assert all(ln["unmet"] == ln["requested"] for ln in b_req["request"]["lines"])

    # Shelter 2 listing requests sees 0 requests (strictly scoped)
    s_sh2_list, b_sh2_list = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/requests", token=tokens["shelter2"]
    )
    assert s_sh2_list == 200
    assert b_sh2_list["requests"] == []

    # Mixed trip validation: hygiene_kit:pack5 non-multiple of 5 -> 422
    s_bad_kit, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {
            "hubId": locs["hub1"],
            "shelterId": locs["sh1"],
            "lines": [{"variant": "hygiene_kit:pack5", "quantity": 3}],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_bad_kit == 422

    # Mixed trip validation: substitutionOf without substitutionConsentBy -> 422
    s_bad_sub, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {
            "hubId": locs["hub1"],
            "shelterId": locs["sh1"],
            "lines": [{"variant": "jacket:M", "quantity": 4, "substitutionOf": "jacket:L"}],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_bad_sub == 422

    # Valid mixed trip linked to shelter request with substitution consent
    s_trip, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {
            "hubId": locs["hub1"],
            "shelterId": locs["sh1"],
            "requestId": req_id,
            "lines": [
                {"variant": "blanket", "quantity": 8},
                {
                    "variant": "jacket:M",
                    "quantity": 4,
                    "substitutionOf": "jacket:L",
                    "substitutionConsentBy": "Shelter Alpha Lead",
                },
                {"variant": "hygiene_kit:pack5", "quantity": 5},
            ],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_trip == 201
    trip_id = b_trip["trip"]["tripId"]
    assert b_trip["trip"]["status"] == "RESERVED"

    # Verify request commitments updated (version 2)
    s_reqs, b_reqs = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/requests", token=tokens["shelter1"]
    )
    assert s_reqs == 200
    r_after = b_reqs["requests"][0]
    assert r_after["version"] == 2
    by_var = {ln["variant"]: ln for ln in r_after["lines"]}
    assert by_var["blanket"] == {"variant": "blanket", "requested": 10, "committed": 8, "accepted": 0, "unmet": 2}
    assert by_var["jacket:L"] == {"variant": "jacket:L", "requested": 6, "committed": 4, "accepted": 0, "unmet": 2}
    assert by_var["hygiene_kit:pack5"] == {"variant": "hygiene_kit:pack5", "requested": 5, "committed": 5, "accepted": 0, "unmet": 0}

    # Revise request (blanket requested 10 -> 15) preserves committed=8 and updates unmet=7
    s_rev, b_rev = invoke_http(
        handler,
        "PUT",
        f"/org/workspaces/{org_id}/requests/{req_id}",
        {"version": 2, "lines": [{"variant": "blanket", "requested": 15}]},
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rev == 200
    assert b_rev["request"]["version"] == 3
    rev_by_var = {ln["variant"]: ln for ln in b_rev["request"]["lines"]}
    assert rev_by_var["blanket"]["committed"] == 8
    assert rev_by_var["blanket"]["unmet"] == 7

    # Stale version on PUT returns 409 VERSION_CONFLICT
    s_stale, b_stale = invoke_http(
        handler,
        "PUT",
        f"/org/workspaces/{org_id}/requests/{req_id}",
        {"version": 2, "urgency": "normal"},
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_stale == 409
    assert b_stale["code"] == "VERSION_CONFLICT"

    # Cancel trip -> atomically releases reserved back to usable and decrements committed
    s_can, b_can = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/cancel",
        {},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_can == 200
    assert b_can["trip"]["status"] == "CANCELLED"

    s_inv_after, b_inv_after = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/inventory", token=tokens["coordinator"]
    )
    assert s_inv_after == 200
    inv_map = {b["variant"]: b for b in b_inv_after["balances"]}
    assert inv_map["blanket"]["usable"] == 20 and inv_map["blanket"]["reserved"] == 0
    assert inv_map["jacket:M"]["usable"] == 10 and inv_map["jacket:M"]["reserved"] == 0
    assert inv_map["hygiene_kit:pack5"]["usable"] == 15 and inv_map["hygiene_kit:pack5"]["reserved"] == 0

    # Close request
    s_cls, b_cls = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests/{req_id}/close",
        {"version": 4},
        token=tokens["shelter1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_cls == 200
    assert b_cls["request"]["status"] == "CLOSED"
