"""End-to-end 30-blanket golden scenario through the HTTP handler."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

import pytest

from handler import create_handler
from repository import InMemoryRepository
from tests.integration.helpers import create_demo_round, invoke_http


@pytest.mark.integration
def test_golden_30_blanket_scenario_v1_to_v8() -> None:
    tick = [0]
    base = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)

    def now_fn() -> datetime:
        tick[0] += 1
        return base + timedelta(seconds=tick[0])

    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=now_fn)
    round_id, tokens = create_demo_round(handler)

    # v1: Create
    s, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert s == 200
    assert snap["version"] == 1
    assert snap["stock"] == {"received": 30, "available": 10, "reserved": 20, "inTransit": 0, "delivered": 0}
    load_a_id = snap["loads"][0]["loadId"]
    assert snap["loads"][0]["revision"] == 1

    # v2: Edit A to 8
    s, rec = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 2
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert snap["stock"] == {"received": 30, "available": 10, "reserved": 20, "inTransit": 0, "delivered": 0}
    assert snap["loads"][0]["revision"] == 2

    # Two previews at v2
    s, p1 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200 and p1["baseVersion"] == 2
    s, p2 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200 and p2["baseVersion"] == 2

    # v3: Approve p1
    s, rec = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals/{p1['proposalId']}/approve", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 3
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert snap["stock"] == {"received": 30, "available": 7, "reserved": 23, "inTransit": 0, "delivered": 0}

    # Reject p2 -> STALE_PROPOSAL
    s, err = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals/{p2['proposalId']}/approve", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 409 and err["code"] == "STALE_PROPOSAL"

    # v4: Claim A (v1 wins)
    s, rec = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/claim", {"revision": 3}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 4

    # v5: Pickup A
    s, rec = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/pickup", {"revision": 4}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 5
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert snap["stock"] == {"received": 30, "available": 7, "reserved": 15, "inTransit": 8, "delivered": 0}

    # v6: Edit A to 5
    s, rec = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 5}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 6

    # Stale Deliver rev 5 -> 409 STALE_INSTRUCTION
    s, err = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 5}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s == 409 and err["code"] == "STALE_INSTRUCTION"

    # v7: Deliver rev 6
    s, rec = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 6}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 7
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert snap["stock"] == {"received": 30, "available": 7, "reserved": 15, "inTransit": 3, "delivered": 5}

    # v8: Return rev 7
    s, rec = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/return", {"revision": 7}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s == 200 and rec["version"] == 8
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert snap["stock"] == {"received": 30, "available": 10, "reserved": 15, "inTransit": 0, "delivered": 5}

    # Preview at v8: C held short by 2, B reserved 15
    s, p_final = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 8}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200
    by_site = {c["site"]: c for c in p_final["changes"]}
    assert by_site["B"]["before"] == 15 and by_site["B"]["after"] == 15
    assert by_site["C"]["reason"] == "HELD" and by_site["C"]["shortBy"] == 2

    # Ledger has 8 events
    s, ledger = invoke_http(handler, "GET", f"/rounds/{round_id}/ledger", token=tokens["coordinator"])
    assert s == 200
    assert [e["version"] for e in ledger["events"]] == [8, 7, 6, 5, 4, 3, 2, 1]
