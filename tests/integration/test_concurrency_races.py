"""Concurrency and race tests through the HTTP handler and InMemoryRepository."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import threading
import uuid

import pytest

from handler import create_handler
from repository import InMemoryRepository
from tests.integration.helpers import create_demo_round, invoke_http


@pytest.mark.integration
def test_50_concurrent_claims_one_commit_49_logical_conflicts() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_id = snap["loads"][0]["loadId"]

    barrier = threading.Barrier(50)

    def attempt_claim(idx: int) -> tuple[int, dict | None]:
        actor_token = tokens["v1"] if idx % 2 == 0 else tokens["v2"]
        barrier.wait()
        return invoke_http(
            handler,
            "POST",
            f"/rounds/{round_id}/loads/{load_id}/claim",
            {"revision": 1},
            token=actor_token,
            idem_key=str(uuid.uuid4()),
        )

    with ThreadPoolExecutor(max_workers=50) as pool:
        results = list(pool.map(attempt_claim, range(50)))

    successes = [r for r in results if r[0] == 200]
    conflicts = [r for r in results if r[0] == 409]
    others = [r for r in results if r[0] not in (200, 409)]

    assert len(successes) == 1, f"Expected 1 commit, got {len(successes)}"
    assert len(conflicts) == 49, f"Expected 49 conflicts, got {len(conflicts)}"
    assert len(others) == 0, f"Unexpected status codes: {others}"
    assert all(r[1]["code"] == "ALREADY_CLAIMED" for r in conflicts)


@pytest.mark.integration
def test_two_approvals_same_version_race() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    # Edit A to 8 so proposal has changes
    s, _ = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s == 200

    _, p1 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    _, p2 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    barrier = threading.Barrier(2)

    def approve(prop_id: str) -> tuple[int, dict | None]:
        barrier.wait()
        return invoke_http(
            handler,
            "POST",
            f"/rounds/{round_id}/proposals/{prop_id}/approve",
            {"version": 2},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, [p1["proposalId"], p2["proposalId"]]))

    statuses = sorted(r[0] for r in results)
    assert statuses == [200, 409]
    err = next(r[1] for r in results if r[0] == 409)
    assert err["code"] == "STALE_PROPOSAL"


@pytest.mark.integration
def test_edit_vs_approval_race() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    _, p1 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    barrier = threading.Barrier(2)

    def do_edit():
        barrier.wait()
        return invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 2, "need": 10}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    def do_approve():
        barrier.wait()
        return invoke_http(handler, "POST", f"/rounds/{round_id}/proposals/{p1['proposalId']}/approve", {"version": 2}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(do_edit)
        f2 = pool.submit(do_approve)
        r1, r2 = f1.result(), f2.result()

    statuses = sorted([r1[0], r2[0]])
    assert statuses == [200, 409]


@pytest.mark.integration
def test_claim_vs_release_and_pickup_vs_reduction_races() -> None:
    # 1. Claim vs Release (approve reducing A to 0)
    repo1 = InMemoryRepository()
    h1 = create_handler(repo=repo1, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    r1_id, t1 = create_demo_round(h1)
    _, snap1 = invoke_http(h1, "GET", f"/rounds/{r1_id}", token=t1["v1"])
    load1_id = snap1["loads"][0]["loadId"]

    invoke_http(h1, "PUT", f"/rounds/{r1_id}/needs/A", {"version": 1, "need": 8}, token=t1["coordinator"], idem_key=str(uuid.uuid4()))
    _, prop1 = invoke_http(h1, "POST", f"/rounds/{r1_id}/proposals", {"version": 2}, token=t1["coordinator"], idem_key=str(uuid.uuid4()))

    b1 = threading.Barrier(2)

    def race_claim():
        b1.wait()
        return invoke_http(h1, "POST", f"/rounds/{r1_id}/loads/{load1_id}/claim", {"revision": 2}, token=t1["v1"], idem_key=str(uuid.uuid4()))

    def race_approve():
        b1.wait()
        return invoke_http(h1, "POST", f"/rounds/{r1_id}/proposals/{prop1['proposalId']}/approve", {"version": 2}, token=t1["coordinator"], idem_key=str(uuid.uuid4()))

    with ThreadPoolExecutor(max_workers=2) as pool:
        res_c = pool.submit(race_claim)
        res_a = pool.submit(race_approve)
        rc, ra = res_c.result(), res_a.result()

    # Legal serial outcomes: either both succeed (claim re-evaluated after approve? No, approve bumped rev to 3 so claim fails STALE_INSTRUCTION), or claim wins then approve fails STALE_PROPOSAL
    assert sorted([rc[0], ra[0]]) == [200, 409]

    # 2. Pickup vs Reduction
    repo2 = InMemoryRepository()
    h2 = create_handler(repo=repo2, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    r2_id, t2 = create_demo_round(h2)
    _, snap2 = invoke_http(h2, "GET", f"/rounds/{r2_id}", token=t2["v1"])
    load2_id = snap2["loads"][0]["loadId"]
    invoke_http(h2, "POST", f"/rounds/{r2_id}/loads/{load2_id}/claim", {"revision": 1}, token=t2["v1"], idem_key=str(uuid.uuid4()))

    b2 = threading.Barrier(2)

    def race_pickup():
        b2.wait()
        return invoke_http(h2, "POST", f"/rounds/{r2_id}/loads/{load2_id}/pickup", {"revision": 2}, token=t2["v1"], idem_key=str(uuid.uuid4()))

    def race_reduce():
        b2.wait()
        return invoke_http(h2, "PUT", f"/rounds/{r2_id}/needs/A", {"version": 2, "need": 5}, token=t2["coordinator"], idem_key=str(uuid.uuid4()))

    with ThreadPoolExecutor(max_workers=2) as pool:
        fp = pool.submit(race_pickup)
        fr = pool.submit(race_reduce)
        rp, rr = fp.result(), fr.result()

    assert sorted([rp[0], rr[0]]) == [200, 409]
