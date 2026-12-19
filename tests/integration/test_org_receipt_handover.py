"""Integration tests for Gates 4 & 5: Partial Delivery, Shelter Receipt, Reconciliation, Exceptions & Handover Export."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from handler import create_handler
from org_auth import issue_test_token
from org_repository import InMemoryOrgRepository
from repository import InMemoryRepository
from tests.integration.helpers import invoke_http


class _Clock:
    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 4, 4, 10, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: int) -> None:
        self.now = self.now + timedelta(**kwargs)


def _setup_gate45(monkeypatch):
    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "gate45-test-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    clk = _Clock()
    now_epoch = int(clk().timestamp())
    repo = InMemoryRepository()
    org_repo = InMemoryOrgRepository()
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)

    tokens = {
        "organizer": issue_test_token("uid-org", "org@g45.org", exp=now_epoch + 86400),
        "coordinator": issue_test_token("uid-coord", "coord@g45.org", exp=now_epoch + 86400),
        "intake": issue_test_token("uid-intake", "intake@g45.org", exp=now_epoch + 86400),
        "shelter": issue_test_token("uid-sh", "sh@g45.org", exp=now_epoch + 86400),
        "volunteer": issue_test_token("uid-vol", "vol@g45.org", exp=now_epoch + 86400),
    }

    _, b_ws = invoke_http(
        handler, "POST", "/org/workspaces", {"name": "Gate 4-5 Org"}, token=tokens["organizer"], idem_key=str(uuid.uuid4())
    )
    org_id = b_ws["workspace"]["orgId"]

    _, b_north = invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/locations", {"name": "North Hub", "type": "hub", "openHours": "24/7"}, token=tokens["organizer"], idem_key=str(uuid.uuid4())
    )
    _, b_east = invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/locations", {"name": "East Hub", "type": "hub", "openHours": "24/7"}, token=tokens["organizer"], idem_key=str(uuid.uuid4())
    )
    _, b_sh = invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/locations", {"name": "South Shelter", "type": "shelter", "openHours": "24/7"}, token=tokens["organizer"], idem_key=str(uuid.uuid4())
    )
    north_id = b_north["location"]["locationId"]
    east_id = b_east["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    for email, role, locs, sh, key in [
        ("coord@g45.org", "coordinator", [], None, "coordinator"),
        ("intake@g45.org", "intake", [north_id], None, "intake"),
        ("sh@g45.org", "shelter", [], sh_id, "shelter"),
        ("vol@g45.org", "volunteer", [], None, "volunteer"),
    ]:
        payload = {"email": email, "role": role, "locationIds": locs}
        if sh is not None:
            payload["shelterId"] = sh
        _, b_i = invoke_http(
            handler, "POST", f"/org/workspaces/{org_id}/invites", payload, token=tokens["organizer"], idem_key=str(uuid.uuid4())
        )
        invoke_http(
            handler, "POST", "/org/invites/accept", {"inviteToken": b_i["inviteToken"]}, token=tokens[key], idem_key=str(uuid.uuid4())
        )

    return handler, org_repo, org_id, tokens, {"north": north_id, "east": east_id, "sh": sh_id}, clk


def test_partial_delivery_receipt_discrepancy_reconcile_and_handover(monkeypatch) -> None:
    handler, org_repo, org_id, tokens, locs, clk = _setup_gate45(monkeypatch)

    # Stock North (20 blankets, 6 jacket:M) and East (10 blankets)
    invoke_http(handler, "POST", f"/org/workspaces/{org_id}/locations/{locs['north']}/intake", {"variant": "blanket", "quantity": 20, "condition": "new"}, token=tokens["intake"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/org/workspaces/{org_id}/locations/{locs['north']}/intake", {"variant": "jacket:M", "quantity": 6, "condition": "new"}, token=tokens["intake"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/org/workspaces/{org_id}/locations/{locs['east']}/intake", {"variant": "blanket", "quantity": 10, "condition": "new"}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    # Shelter requests 6 blankets + 4 jacket:M (critical)
    _, b_req = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/requests",
        {
            "shelterId": locs["sh"],
            "urgency": "critical",
            "deliveryWindow": "18:00-21:00",
            "lines": [
                {"variant": "blanket", "requested": 6},
                {"variant": "jacket:M", "requested": 4},
            ],
        },
        token=tokens["shelter"],
        idem_key=str(uuid.uuid4()),
    )
    req_id = b_req["request"]["requestId"]

    # Reserve mixed trip from North: 8 blankets + 4 jacket:M
    _, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {
            "hubId": locs["north"],
            "shelterId": locs["sh"],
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

    assert invoke_http(handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/claim", {"claimTtlMinutes": 20}, token=tokens["volunteer"], idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/pickup", {}, token=tokens["volunteer"], idem_key=str(uuid.uuid4()))[0] == 200

    # Reduce blanket demand 6 -> 5 while IN_TRANSIT -> RETURN_DUE (unacknowledged change!)
    assert invoke_http(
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
        token=tokens["shelter"],
        idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Advance past claim TTL so trip also triggers overdueTrips exception + unacknowledgedChanges
    clk.advance(minutes=25)
    s_exc1, b_exc1 = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/exceptions", token=tokens["coordinator"])
    assert s_exc1 == 200
    assert len(b_exc1["overdueTrips"]) == 1
    assert len(b_exc1["unacknowledgedChanges"]) == 1

    # Deliver before acknowledging -> 409 ACK_REQUIRED
    _, b_trips = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/trips", token=tokens["volunteer"])
    cur_t = b_trips["trips"][0]
    s_ack_req, b_ack_req = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/deliver",
        {
            "revision": cur_t["revision"],
            "lines": [
                {"variant": "blanket", "delivered": 5, "returned": 3, "damaged": 0},
                {"variant": "jacket:M", "delivered": 4, "returned": 0, "damaged": 0},
            ],
        },
        token=tokens["volunteer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_ack_req == 409
    assert b_ack_req["code"] == "ACK_REQUIRED"

    # Volunteer acknowledges, then submits delivery report
    assert invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": cur_t["instructionRevision"]},
        token=tokens["volunteer"],
        idem_key=str(uuid.uuid4()),
    )[0] == 200

    s_del, b_del = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/deliver",
        {
            "revision": cur_t["revision"],
            "lines": [
                {"variant": "blanket", "delivered": 5, "returned": 3, "damaged": 0},
                {"variant": "jacket:M", "delivered": 4, "returned": 0, "damaged": 0},
            ],
        },
        token=tokens["volunteer"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_del == 200
    assert b_del["trip"]["status"] == "DELIVERED_PENDING_RECEIPT"

    # Shelter receipt: cannot accept + return same unit (6 + 3 > 8 -> 422)
    s_bad_rcpt, _ = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/receipt",
        {
            "lines": [
                {"variant": "blanket", "accepted": 6, "damaged": 0, "refused": 0},
                {"variant": "jacket:M", "accepted": 4, "damaged": 0, "refused": 0},
            ]
        },
        token=tokens["shelter"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_bad_rcpt == 422

    # Shelter confirms 5 blankets accepted + 3 jackets accepted, 1 damaged jacket
    s_rcpt, b_rcpt = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/receipt",
        {
            "lines": [
                {"variant": "blanket", "accepted": 5, "damaged": 0, "refused": 0},
                {"variant": "jacket:M", "accepted": 3, "damaged": 1, "refused": 0, "notes": "1 torn zipper"},
            ]
        },
        token=tokens["shelter"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rcpt == 200
    assert b_rcpt["trip"]["disputed"] is True
    assert b_rcpt["trip"]["status"] == "DISPUTED_PENDING_RECONCILIATION"

    # Volunteer-reported vs shelter-accepted quantities preserved separately
    rcpt_lines = {ln["variant"]: ln for ln in b_rcpt["trip"]["lines"]}
    assert rcpt_lines["jacket:M"]["reportedDelivered"] == 4
    assert rcpt_lines["jacket:M"]["accepted"] == 3
    assert rcpt_lines["jacket:M"]["receiptDamaged"] == 1

    # Shelter request shows 5 blankets accepted, 3 jackets accepted, 1 unmet jacket
    _, b_reqs = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/requests", token=tokens["shelter"])
    sh_lines = {ln["variant"]: ln for ln in b_reqs["requests"][0]["lines"]}
    assert sh_lines["blanket"]["accepted"] == 5 and sh_lines["blanket"]["unmet"] == 0
    assert sh_lines["jacket:M"]["accepted"] == 3 and sh_lines["jacket:M"]["unmet"] == 1

    # Disputed receipt & urgent unmet demand appear in exceptions
    _, b_exc2 = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/exceptions", token=tokens["coordinator"])
    assert len(b_exc2["disputedReceipts"]) == 1
    assert len(b_exc2["urgentUnmetDemand"]) == 1

    # Intake reconciles return intake at North Hub: 3 usable blankets, 1 quarantined jacket
    s_rec, b_rec = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/reconcile",
        {
            "lines": [
                {"variant": "blanket", "returnedUsable": 3, "quarantined": 0, "writtenOff": 0},
                {"variant": "jacket:M", "returnedUsable": 0, "quarantined": 1, "writtenOff": 0},
            ]
        },
        token=tokens["intake"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_rec == 200
    assert b_rec["trip"]["status"] == "CLOSED"
    assert b_rec["trip"].get("disputed", False) is False

    # Verify final balances: North (15 usable blankets, 2 usable jackets, 1 quarantined jacket), East (10 blankets)
    _, b_inv = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/inventory", token=tokens["coordinator"])
    bal_map = {(b["locationId"], b["variant"]): b for b in b_inv["balances"]}
    nb = bal_map[(locs["north"], "blanket")]
    nj = bal_map[(locs["north"], "jacket:M")]
    eb = bal_map[(locs["east"], "blanket")]
    assert nb["usable"] == 15 and nb["inTransit"] == 0 and nb["reserved"] == 0
    assert nj["usable"] == 2 and nj["quarantined"] == 1 and nj["inTransit"] == 0 and nj["reserved"] == 0
    assert eb["usable"] == 10

    # Handover export: 403 for volunteer/shelter, 200 for coordinator
    assert invoke_http(handler, "GET", f"/org/workspaces/{org_id}/handover-export", token=tokens["volunteer"])[0] == 403
    assert invoke_http(handler, "GET", f"/org/workspaces/{org_id}/handover-export", token=tokens["shelter"])[0] == 403

    s_exp, b_exp = invoke_http(handler, "GET", f"/org/workspaces/{org_id}/handover-export", token=tokens["coordinator"])
    assert s_exp == 200
    assert b_exp["reportSchemaVersion"] == 1
    assert b_exp["orgId"] == org_id
    assert len(b_exp["balances"]) == 3
    assert len(b_exp["unresolvedItems"]["openRequests"]) == 1
    assert any(e["kind"] == "ORG_RECONCILE" for e in b_exp["ledger"])
