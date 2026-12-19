"""Integration tests for Gate 3: Explainable Matching, Volunteer Claim/Pickup/Expiry, and Mid-Route Revise/Ack."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import uuid

from handler import create_handler
from org_auth import issue_test_token
from org_repository import InMemoryOrgRepository
from repository import InMemoryRepository
from tests.integration.helpers import invoke_http


class _Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 4, 3, 10, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: int) -> None:
        self.now = self.now + timedelta(**kwargs)


def _setup_gate3(monkeypatch):
    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "gate3-test-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    clk = _Clock()
    now_epoch = int(clk().timestamp())
    repo = InMemoryRepository()
    org_repo = InMemoryOrgRepository()
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)

    tokens = {
        "organizer": issue_test_token("uid-org", "org@g3.org", exp=now_epoch + 86400),
        "coordinator": issue_test_token("uid-coord", "coord@g3.org", exp=now_epoch + 86400),
        "vol1": issue_test_token("uid-v1", "v1@g3.org", exp=now_epoch + 86400),
        "vol2": issue_test_token("uid-v2", "v2@g3.org", exp=now_epoch + 86400),
    }

    _, b_ws = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "Gate 3 Org"},
        token=tokens["organizer"],
        idem_key=str(uuid.uuid4()),
    )
    org_id = b_ws["workspace"]["orgId"]

    for email, role, key in [
        ("coord@g3.org", "coordinator", "coordinator"),
        ("v1@g3.org", "volunteer", "vol1"),
        ("v2@g3.org", "volunteer", "vol2"),
    ]:
        _, b_i = invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/invites",
            {"email": email, "role": role},
            token=tokens["organizer"],
            idem_key=str(uuid.uuid4()),
        )
        invoke_http(
            handler,
            "POST",
            "/org/invites/accept",
            {"inviteToken": b_i["inviteToken"]},
            token=tokens[key],
            idem_key=str(uuid.uuid4()),
        )

    return handler, org_repo, org_id, tokens, clk


def test_explainable_matching_ranking_window_and_capacity(monkeypatch) -> None:
    handler, _, org_id, tokens, _ = _setup_gate3(monkeypatch)

    # Shelter at (28.60, 77.20)
    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Central Shelter", "type": "shelter", "openHours": "24/7", "lat": 28.60, "lon": 77.20},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    sh_id = b_sh["location"]["locationId"]

    # Near hub (08:00-20:00) vs Far hub (08:00-20:00) vs Closed-window hub (21:00-23:00)
    _, b_near = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Near Hub", "type": "hub", "openHours": "08:00-20:00", "lat": 28.61, "lon": 77.20},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    _, b_far = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Far Hub", "type": "hub", "openHours": "08:00-20:00", "lat": 28.70, "lon": 77.20},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    _, b_late = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Late Hub", "type": "hub", "openHours": "21:00-23:00", "lat": 28.605, "lon": 77.20},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    near_id = b_near["location"]["locationId"]
    far_id = b_far["location"]["locationId"]
    late_id = b_late["location"]["locationId"]

    for hid, b_qty, k_qty in [(near_id, 10, 7), (far_id, 10, 10), (late_id, 10, 10)]:
        invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/locations/{hid}/intake",
            {"variant": "blanket", "quantity": b_qty, "condition": "new"},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )
        invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/locations/{hid}/intake",
            {"variant": "hygiene_kit:pack5", "quantity": k_qty, "condition": "new"},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )

    _, b_req = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests",
        {
            "shelterId": sh_id,
            "urgency": "high",
            "deliveryWindow": "10:00-14:00",
            "lines": [
                {"variant": "blanket", "requested": 8},
                {"variant": "hygiene_kit:pack5", "requested": 10},
            ],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    req_id = b_req["request"]["requestId"]

    # Query with window 10:00-14:00 -> Late Hub excluded; Far Hub fulfills 18 > Near Hub 13 (because 7 kits -> 5 packable)
    s_m, b_m = invoke_http(
        handler,
        "GET",
        f"/org/workspaces/{org_id}/requests/{req_id}/matches",
        token=tokens["coordinator"],
        query={"windowStart": "10:00", "windowEnd": "14:00"},
    )
    assert s_m == 200
    assert [m["hubId"] for m in b_m["matches"]] == [far_id, near_id]
    assert b_m["matches"][0]["totalFulfillable"] == 18
    assert b_m["matches"][1]["totalFulfillable"] == 13
    assert "distanceKm" in b_m["matches"][0]
    assert "Fulfills" in b_m["matches"][0]["reason"]

    # With capacity=10, both hubs fulfill 10 (8 blankets + 0 kits since 2 < 5) -> Near Hub ranks first by distanceKm
    s_cap, b_cap = invoke_http(
        handler,
        "GET",
        f"/org/workspaces/{org_id}/requests/{req_id}/matches",
        token=tokens["coordinator"],
        query={"windowStart": "10:00", "windowEnd": "14:00", "capacity": "10"},
    )
    assert s_cap == 200
    assert [m["hubId"] for m in b_cap["matches"]] == [near_id, far_id]
    assert b_cap["matches"][0]["totalFulfillable"] == 8


def test_competing_claims_pickup_expiry_race_and_intransit_preservation(monkeypatch) -> None:
    handler, org_repo, org_id, tokens, clk = _setup_gate3(monkeypatch)

    _, b_hub = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Hub 1", "type": "hub", "openHours": "24/7"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Shelter 1", "type": "shelter", "openHours": "24/7"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    hub_id = b_hub["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{hub_id}/intake",
        {"variant": "blanket", "quantity": 10, "condition": "new"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )

    _, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {"hubId": hub_id, "shelterId": sh_id, "lines": [{"variant": "blanket", "quantity": 6}]},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    trip_id = b_trip["trip"]["tripId"]

    # Competing claims: exactly 1 winner and 1 409 ALREADY_CLAIMED
    def _claim(tok_key: str):
        return invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/trips/{trip_id}/claim",
            {"claimTtlMinutes": 15},
            token=tokens[tok_key],
            idem_key=str(uuid.uuid4()),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_claim, "vol1")
        f2 = pool.submit(_claim, "vol2")
        r1, r2 = f1.result(), f2.result()

    assert sorted([r1[0], r2[0]]) == [200, 409]
    winner_tok = tokens["vol1"] if r1[0] == 200 else tokens["vol2"]
    loser = r1 if r1[0] == 409 else r2
    assert loser[1]["code"] == "ALREADY_CLAIMED"

    # Advance past 15-minute TTL -> pickup fails with 409 CLAIM_EXPIRED
    clk.advance(minutes=16)
    s_pk_exp, b_pk_exp = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/pickup",
        {},
        token=winner_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_pk_exp == 409
    assert b_pk_exp["code"] == "CLAIM_EXPIRED"

    # Coordinator releases expired claim -> back to OPEN, claimedBy cleared
    s_rel, b_rel = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/release-expired",
        {},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rel == 200
    assert b_rel["trip"]["status"] == "OPEN"
    assert "claimedBy" not in b_rel["trip"]

    # vol2 claims and picks up before expiry -> IN_TRANSIT, reserved -> inTransit
    s_c2, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/claim",
        {"claimTtlMinutes": 30},
        token=tokens["vol2"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_c2 == 200

    s_pk2, b_pk2 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/pickup",
        {},
        token=tokens["vol2"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_pk2 == 200
    assert b_pk2["trip"]["status"] == "IN_TRANSIT"

    _, b_inv = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/inventory", token=tokens["coordinator"]
    )
    bal = b_inv["balances"][0]
    assert bal["usable"] == 4 and bal["reserved"] == 0 and bal["inTransit"] == 6

    # Overdue IN_TRANSIT cannot be released via release-expired (409 INVALID_STATE)
    clk.advance(minutes=45)
    s_rel_it, b_rel_it = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/release-expired",
        {},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rel_it == 409
    assert b_rel_it["code"] == "INVALID_STATE"


def test_mid_route_mixed_reduction_and_ack_replay(monkeypatch) -> None:
    handler, org_repo, org_id, tokens, _ = _setup_gate3(monkeypatch)

    _, b_hub = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Hub A", "type": "hub", "openHours": "24/7"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "Shelter A", "type": "shelter", "openHours": "24/7"},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    hub_id = b_hub["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    for var, qty in [("blanket", 12), ("jacket:M", 6)]:
        invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/locations/{hub_id}/intake",
            {"variant": var, "quantity": qty, "condition": "new"},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )

    _, b_req = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests",
        {
            "shelterId": sh_id,
            "urgency": "high",
            "deliveryWindow": "18:00-20:00",
            "lines": [
                {"variant": "blanket", "requested": 8},
                {"variant": "jacket:M", "requested": 4},
            ],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    req_id = b_req["request"]["requestId"]

    _, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {
            "hubId": hub_id,
            "shelterId": sh_id,
            "requestId": req_id,
            "lines": [
                {"variant": "blanket", "quantity": 8},
                {"variant": "jacket:M", "quantity": 4},
            ],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    trip_id = b_trip["trip"]["tripId"]

    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/claim", {}, token=tokens["vol1"], idem_key=str(uuid.uuid4())
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/pickup", {}, token=tokens["vol1"], idem_key=str(uuid.uuid4())
    )[0] == 200

    # Reduce blanket demand 8 -> 5 while IN_TRANSIT => 5 blankets + 4 jackets, return 3 blankets
    s_upd, _ = invoke_http(
        handler,
        "PUT",
        f"/org/workspaces/{org_id}/requests/{req_id}",
        {
            "version": 2,
            "lines": [
                {"variant": "blanket", "requested": 5},
                {"variant": "jacket:M", "requested": 4},
            ],
        },
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_upd == 200

    _, b_trips = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/trips", token=tokens["vol1"]
    )
    t_rev1 = b_trips["trips"][0]
    assert t_rev1["status"] == "RETURN_DUE"
    irev1 = t_rev1["instructionRevision"]
    assert irev1 == t_rev1["revision"]
    t_lines = {ln["variant"]: ln for ln in t_rev1["lines"]}
    assert t_lines["blanket"]["toDeliver"] == 5 and t_lines["blanket"]["toReturn"] == 3
    assert t_lines["jacket:M"]["toDeliver"] == 4 and t_lines["jacket:M"]["toReturn"] == 0

    # Second revision with same effective delivery bumps instructionRevision
    s_rev2, b_rev2 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/revise",
        {"lines": [{"variant": "blanket", "toDeliver": 5}, {"variant": "jacket:M", "toDeliver": 4}]},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rev2 == 200
    irev2 = b_rev2["trip"]["instructionRevision"]
    assert irev2 > irev1

    # Acknowledging stale irev1 fails with 409 STALE_INSTRUCTION
    s_stale, b_stale = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": irev1},
        token=tokens["vol1"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_stale == 409
    assert b_stale["code"] == "STALE_INSTRUCTION"

    # Non-assigned vol2 cannot acknowledge (403 FORBIDDEN)
    s_forb, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": irev2},
        token=tokens["vol2"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_forb == 403

    # vol1 acknowledges irev2 + Idempotency-Key replay records exactly 1 ORG_ACK_INSTRUCTION event and 0 stock movement
    ack_key = str(uuid.uuid4())
    s_ack1, b_ack1 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": irev2},
        token=tokens["vol1"],
        idem_key=ack_key,
    )
    assert s_ack1 == 200
    assert b_ack1["trip"]["acknowledgedRevision"] == irev2

    s_ack2, b_ack2 = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": irev2},
        token=tokens["vol1"],
        idem_key=ack_key,
    )
    assert s_ack2 == 200
    assert b_ack2 == b_ack1

    ack_events = [e for e in org_repo._events.get(org_id, []) if e.kind == "ORG_ACK_INSTRUCTION"]
    assert len(ack_events) == 1
