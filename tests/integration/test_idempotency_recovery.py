"""Idempotency replay, failure injection, terminal retirement, size cap, and edge-case tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import Mock
import uuid

import pytest

from domain.invariants import DomainError, LoadState, SiteState, validate_invariants
from handler import create_handler
from repository import DynamoDBRepository, InMemoryRepository
from tests.integration.helpers import create_demo_round, invoke_http


@pytest.mark.integration
def test_replay_dynamodb_encoded_proposal(monkeypatch: pytest.MonkeyPatch) -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo)
    round_id, tokens = create_demo_round(handler)
    path = f"/rounds/{round_id}/proposals"
    key = str(uuid.uuid4())
    token = tokens["coordinator"]
    original = invoke_http(handler, "POST", path, {"version": 1}, token=token, idem_key=key)
    assert original[0] == 200
    receipt = repo.get_idempotency(round_id, "coordinator", key)
    assert receipt is not None
    client = Mock()
    dynamo = DynamoDBRepository("test", client=client)
    client.get_item.return_value = {"Item": dynamo._to_av({
        "roundId": round_id,
        "actor": "coordinator",
        "key": key,
        "fingerprint": receipt.fingerprint,
        "statusCode": receipt.status_code,
        "body": receipt.body,
        "ttlEpoch": receipt.ttl_epoch,
    })}
    monkeypatch.setattr(repo, "get_idempotency", dynamo.get_idempotency)

    replay = invoke_http(handler, "POST", path, {"version": 1}, token=token, idem_key=key)
    assert replay == original
    assert type(replay[1]["changes"][0]["before"]) is int


@pytest.mark.integration
def test_configured_round_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TTL_HOURS", "2")
    now = datetime(2026, 12, 16, 18, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)
    round_id, tokens = create_demo_round(handler)
    state = repo.get_state(round_id)
    assert state is not None
    assert state.expires_at == "2026-12-16T20:00:00.000Z"
    now += timedelta(hours=2)
    status, body = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert status == 410 and body["code"] == "EXPIRED"

    monkeypatch.setenv("TTL_HOURS", "169")
    with pytest.raises(ValueError, match="TTL_HOURS"):
        create_handler(repo=repo)


@pytest.mark.integration
def test_idempotency_replay_and_key_reuse() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_id = snap["loads"][0]["loadId"]

    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 5}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    # Deliver with idem_key_deliv, then replay identically
    deliver_key = str(uuid.uuid4())
    s1, r1 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 4}, token=tokens["v1"], idem_key=deliver_key)
    s2, r2 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 4}, token=tokens["v1"], idem_key=deliver_key)
    assert s1 == 200 and s2 == 200 and r1 == r2

    # Same key different body -> KEY_REUSED
    s3, err3 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 99}, token=tokens["v1"], idem_key=deliver_key)
    assert s3 == 409 and err3["code"] == "KEY_REUSED"

    # Return with idem_key_ret, then replay identically
    ret_key = str(uuid.uuid4())
    s4, r4 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/return", {"revision": 5}, token=tokens["v1"], idem_key=ret_key)
    s5, r5 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/return", {"revision": 5}, token=tokens["v1"], idem_key=ret_key)
    assert s4 == 200 and s5 == 200 and r4 == r5

    # Verify only ONE DELIVER and ONE RETURN event in ledger
    _, ledger = invoke_http(handler, "GET", f"/rounds/{round_id}/ledger", token=tokens["coordinator"])
    kinds = [e["kind"] for e in ledger["events"]]
    assert kinds.count("DELIVER") == 1
    assert kinds.count("RETURN") == 1


@pytest.mark.integration
def test_simulated_transaction_failure_leaves_no_partial_items() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    repo.inject_commit_failure()
    key = str(uuid.uuid4())
    s, err = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=tokens["coordinator"], idem_key=key)
    assert s == 503 and err["code"] == "BUSY"

    # State and ledger unchanged (still v1)
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert snap["version"] == 1
    assert snap["sites"][0]["need"] == 20

    # Retry with same key succeeds cleanly
    s2, rec2 = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=tokens["coordinator"], idem_key=key)
    assert s2 == 200 and rec2["version"] == 2


@pytest.mark.integration
def test_replay_after_terminal_load_retirement_and_need_drops_to_zero_and_below_delivered() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load1_id = snap["loads"][0]["loadId"]

    # Claim, pickup, then need drops to 0 in transit -> RETURN_DUE
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load1_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load1_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 0}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert snap["loads"][0]["status"] == "RETURN_DUE"
    assert snap["loads"][0]["toReturn"] == 20

    # Full return
    ret_key = str(uuid.uuid4())
    s_ret, r_ret = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load1_id}/return", {"revision": 4}, token=tokens["v1"], idem_key=ret_key)
    assert s_ret == 200

    # Raise A need to 10, preview & approve new load2, deliver 5 -> retires load1 from STATE.loads
    invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 10}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    _, prop = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 6}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/proposals/{prop['proposalId']}/approve", {"version": 6}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load2 = next(l for l in snap["loads"] if l["site"] == "A" and l["status"] == "OPEN")
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load2['loadId']}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load2['loadId']}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load2['loadId']}/deliver", {"revision": 3}, token=tokens["v1"], idem_key=str(uuid.uuid4()))

    # Replay old return key for retired load1 still returns 200!
    s_replay, r_replay = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load1_id}/return", {"revision": 4}, token=tokens["v1"], idem_key=ret_key)
    assert s_replay == 200 and r_replay == r_ret

    # Fresh action on retired load1 returns 404
    s_fresh, _ = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load1_id}/return", {"revision": 4}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s_fresh == 404

    # Need below delivered (10 delivered on A) -> 422 BELOW_DELIVERED
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    s_below, err_below = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": snap["version"], "need": 5}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s_below == 422 and err_below["code"] == "BELOW_DELIVERED"


@pytest.mark.integration
def test_250_kib_state_size_cap() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, _ = create_demo_round(handler)
    state = repo.get_state(round_id)
    assert state is not None
    # Inflate loads map past 250 KiB to verify ROUND_LIMIT enforcement
    for i in range(1500):
        lid = str(uuid.uuid4())
        state.loads[lid] = LoadState(
            load_id=lid,
            site="A",
            status="CLOSED",
            owner="v1",
            revision=1,
            units=0,
            to_deliver=0,
            to_return=0,
        )
    with pytest.raises(DomainError) as exc_info:
        validate_invariants(state)
    assert exc_info.value.status == 422
    assert exc_info.value.code == "ROUND_LIMIT"


@pytest.mark.integration
def test_lambda_handler_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    import handler as handler_mod

    monkeypatch.delenv("TABLE_NAME", raising=False)
    monkeypatch.setattr(handler_mod, "_DEFAULT_HANDLER", None)
    monkeypatch.setattr(handler_mod, "_DEFAULT_MEMORY_REPO", None)

    round_id, tokens = create_demo_round(handler_mod.lambda_handler)
    status, snap = invoke_http(
        handler_mod.lambda_handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"]
    )
    assert status == 200
    assert snap["roundId"] == round_id
    assert snap["actor"] == "coordinator"


@pytest.mark.integration
def test_v2_policy_fingerprint_compat_and_subsequent_trip() -> None:
    from tests.integration.helpers import sha256_hex

    repo = InMemoryRepository()
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    handler = create_handler(repo=repo, now_fn=lambda: now)

    # Custom round omitting policy preserves V1 fingerprint and exposes V1 defaults
    r_legacy = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "c-leg", "v1-leg", "v2-leg"
    s, _ = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": r_legacy,
            "tokenHashes": {
                "coordinator": sha256_hex(c_tok),
                "v1": sha256_hex(v1_tok),
                "v2": sha256_hex(v2_tok),
            },
            "initial": {
                "mode": "custom",
                "received": 10,
                "sites": [{"site": "A", "need": 6, "minimum": 1, "priority": 1}],
            },
        },
    )
    assert s == 201
    _, snap_leg = invoke_http(handler, "GET", f"/rounds/{r_legacy}", token=c_tok)
    assert snap_leg["policy"] == {"capacity": None, "weights": {"1": 3, "2": 2, "3": 1}}

    # V2 2-site / 6-need / 6-avail / 4-cap scenario with subsequent trip
    r_v2 = str(uuid.uuid4())
    c2, v1_2, v2_2 = "c-v2", "v1-v2", "v2-v2"
    s, _ = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": r_v2,
            "tokenHashes": {
                "coordinator": sha256_hex(c2),
                "v1": sha256_hex(v1_2),
                "v2": sha256_hex(v2_2),
            },
            "initial": {
                "mode": "custom",
                "received": 6,
                "sites": [
                    {"site": "A", "need": 6, "minimum": 1, "priority": 1},
                    {"site": "B", "need": 6, "minimum": 1, "priority": 2},
                ],
                "policy": {"capacity": 4, "weights": {"1": 5, "2": 2, "3": 1}},
            },
        },
    )
    assert s == 201
    _, prop = invoke_http(
        handler, "POST", f"/rounds/{r_v2}/proposals", {"version": 1}, token=c2, idem_key=str(uuid.uuid4())
    )
    changes = {c["site"]: c for c in prop["changes"]}
    assert changes["A"]["after"] == 4 and changes["A"]["blockers"] == ["CAPACITY"]
    assert changes["B"]["after"] == 2 and changes["B"]["blockers"] == ["CAPACITY", "LOW_STOCK"]

    s_app, _ = invoke_http(
        handler,
        "POST",
        f"/rounds/{r_v2}/proposals/{prop['proposalId']}/approve",
        {"version": 1},
        token=c2,
        idem_key=str(uuid.uuid4()),
    )
    assert s_app == 200
    _, snap = invoke_http(handler, "GET", f"/rounds/{r_v2}", token=v1_2)
    load_a = next(ld for ld in snap["loads"] if ld["site"] == "A")
    invoke_http(handler, "POST", f"/rounds/{r_v2}/loads/{load_a['loadId']}/claim", {"revision": 1}, token=v1_2, idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{r_v2}/loads/{load_a['loadId']}/pickup", {"revision": 2}, token=v1_2, idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{r_v2}/loads/{load_a['loadId']}/deliver", {"revision": 3}, token=v1_2, idem_key=str(uuid.uuid4()))

    # Return B's unpicked 2 or check subsequent trip for A after A closes
    _, snap_after = invoke_http(handler, "GET", f"/rounds/{r_v2}", token=c2)
    assert snap_after["stock"] == {"received": 6, "available": 0, "reserved": 2, "inTransit": 0, "delivered": 4}
    # Lower B's need to 0 so 2 returns to pool, then preview A's subsequent trip for remaining 2
    invoke_http(handler, "PUT", f"/rounds/{r_v2}/needs/B", {"version": snap_after["version"], "need": 0}, token=c2, idem_key=str(uuid.uuid4()))
    _, prop2 = invoke_http(
        handler, "POST", f"/rounds/{r_v2}/proposals", {"version": snap_after["version"] + 1}, token=c2, idem_key=str(uuid.uuid4())
    )
    changes2 = {c["site"]: c for c in prop2["changes"]}
    assert changes2["A"]["after"] == 2 and changes2["A"]["reason"] == "ALLOCATE"


@pytest.mark.integration
def test_expiry_fractional_second_and_tx_boundary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TTL_HOURS", "2")
    now = datetime(2026, 12, 16, 18, 0, 0, 750000, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)
    round_id, tokens = create_demo_round(handler)
    state = repo.get_state(round_id)
    assert state is not None
    # Aligned to ceiling whole second so expiresAt and ttlEpoch match identically
    assert state.expires_at == "2026-12-16T20:00:01.000Z"
    assert state.ttl_epoch == int(datetime(2026, 12, 16, 20, 0, 1, tzinfo=timezone.utc).timestamp())

    now = datetime(2026, 12, 16, 20, 0, 0, 999000, tzinfo=timezone.utc)
    s_ok, _ = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert s_ok == 200

    now = datetime(2026, 12, 16, 20, 0, 1, 0, tzinfo=timezone.utc)
    s_exp, b_exp = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert s_exp == 410 and b_exp["code"] == "EXPIRED"


@pytest.mark.integration
def test_dynamodb_boto3_timeout_config_and_dependency_failure() -> None:
    from botocore.exceptions import ClientError, ReadTimeoutError

    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.connect_timeout == 1.5
    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.read_timeout == 2.0
    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.retries == {"max_attempts": 1, "mode": "standard"}

    # Exhausted TransactionConflict -> 503 BUSY
    client = Mock()
    dynamo = DynamoDBRepository("test-table", client=client)
    client.transact_write_items.side_effect = ClientError(
        {"Error": {"Code": "TransactionCanceledException"}, "CancellationReasons": [{"Code": "TransactionConflict"}]},
        "TransactWriteItems",
    )
    with pytest.raises(DomainError) as exc_info:
        dynamo._transact_write_with_retries([])
    assert exc_info.value.status == 503 and exc_info.value.code == "BUSY"

    # Unexpected dependency failure (ReadTimeoutError) propagates and is not swallowed
    client.transact_write_items.side_effect = ReadTimeoutError(endpoint_url="http://localhost:8000")
    with pytest.raises(ReadTimeoutError):
        dynamo._transact_write_with_retries([])


@pytest.mark.integration
def test_demand_increase_while_return_due() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_a_id = next(ld["loadId"] for ld in snap["loads"] if ld["site"] == "A")

    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 5}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    s_del, _ = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 4}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s_del == 200

    # Load A is now RETURN_DUE (delivered=5, units=15, toReturn=15). Increase A's need to 12.
    s_inc, _ = invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 12}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    assert s_inc == 200

    _, snap2 = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    load_a = next(ld for ld in snap2["loads"] if ld["loadId"] == load_a_id)
    assert load_a["status"] == "RETURN_DUE"
    assert load_a["toReturn"] == 15
    assert load_a["units"] == 15

    # Proposal while RETURN_DUE does not allocate a second load for A (IN_TRANSIT blocker)
    _, prop = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 6}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    change_a = next(c for c in prop["changes"] if c["site"] == "A")
    assert change_a["after"] == 0
    assert "IN_TRANSIT" in change_a["blockers"]

    # After return completes, A's remaining 7 (12 - 5) can be allocated
    s_ret, _ = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/return", {"revision": load_a["revision"]}, token=tokens["v1"], idem_key=str(uuid.uuid4()))
    assert s_ret == 200
    _, prop2 = invoke_http(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 7}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))
    change_a2 = next(c for c in prop2["changes"] if c["site"] == "A")
    assert change_a2["after"] == 7 and change_a2["reason"] == "ALLOCATE"


@pytest.mark.integration
def test_cross_volunteer_forbidden_on_pickup_deliver_return() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_id = next(ld["loadId"] for ld in snap["loads"] if ld["site"] == "A")

    # v1 claims -> v2 cannot pickup
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    s_pick, b_pick = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/pickup", {"revision": 2}, token=tokens["v2"], idem_key=str(uuid.uuid4()))
    assert s_pick == 403 and b_pick["code"] == "FORBIDDEN"

    # v1 picks up -> v2 cannot deliver
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    s_del, b_del = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 3}, token=tokens["v2"], idem_key=str(uuid.uuid4()))
    assert s_del == 403 and b_del["code"] == "FORBIDDEN"

    # Lower need to 5, v1 delivers -> RETURN_DUE -> v2 cannot return
    assert invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 5}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 4}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    s_ret, b_ret = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/return", {"revision": 5}, token=tokens["v2"], idem_key=str(uuid.uuid4()))
    assert s_ret == 403 and b_ret["code"] == "FORBIDDEN"


@pytest.mark.integration
def test_creation_disabled_returns_503(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.integration.helpers import sha256_hex

    monkeypatch.setenv("CREATION_ENABLED", "false")
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    s, body = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": str(uuid.uuid4()),
            "tokenHashes": {
                "coordinator": sha256_hex("c"),
                "v1": sha256_hex("v1"),
                "v2": sha256_hex("v2"),
            },
            "initial": {"mode": "demo"},
        },
    )
    assert s == 503 and body["code"] == "CREATION_PAUSED"


@pytest.mark.integration
def test_ledger_before_version_snapshot_pinning_and_bounds() -> None:
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id, tokens = create_demo_round(handler)

    # Advance to N = 28 (>25 events), then simulate concurrent mutations to 29 and 30
    for v in range(1, 28):
        s, _ = invoke_http(
            handler,
            "PUT",
            f"/rounds/{round_id}/needs/A",
            {"version": v, "need": 20 + v},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )
        assert s == 200
    for v in (28, 29):
        s, _ = invoke_http(
            handler,
            "PUT",
            f"/rounds/{round_id}/needs/A",
            {"version": v, "need": 20 + v},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )
        assert s == 200

    # Pin export to N = 28 via beforeVersion = 29 -> excludes 29 and 30
    s1, p1 = invoke_http(
        handler,
        "GET",
        f"/rounds/{round_id}/ledger",
        token=tokens["coordinator"],
        query={"beforeVersion": "29"},
    )
    assert s1 == 200
    assert [e["version"] for e in p1["events"]] == list(range(28, 3, -1))
    assert p1["nextBeforeVersion"] == 4

    s2, p2 = invoke_http(
        handler,
        "GET",
        f"/rounds/{round_id}/ledger",
        token=tokens["coordinator"],
        query={"beforeVersion": str(p1["nextBeforeVersion"])},
    )
    assert s2 == 200
    assert [e["version"] for e in p2["events"]] == [3, 2, 1]
    assert "nextBeforeVersion" not in p2

    # Boundary: beforeVersion=0 -> empty events, no nextBeforeVersion
    s0, p0 = invoke_http(
        handler,
        "GET",
        f"/rounds/{round_id}/ledger",
        token=tokens["coordinator"],
        query={"beforeVersion": "0"},
    )
    assert s0 == 200 and p0["events"] == [] and "nextBeforeVersion" not in p0

    # Boundary: beforeVersion=2147483647 -> 200; 2147483648 or -1 -> 400 BAD_REQUEST
    s_max, p_max = invoke_http(
        handler,
        "GET",
        f"/rounds/{round_id}/ledger",
        token=tokens["coordinator"],
        query={"beforeVersion": "2147483647"},
    )
    assert s_max == 200 and p_max["events"][0]["version"] == 30

    for bad_bv in ("2147483648", "-1"):
        s_bad, b_bad = invoke_http(
            handler,
            "GET",
            f"/rounds/{round_id}/ledger",
            token=tokens["coordinator"],
            query={"beforeVersion": bad_bv},
        )
        assert s_bad == 400 and b_bad["code"] == "BAD_REQUEST"


@pytest.mark.integration
def test_v3_hygiene_kits_mid_route_reduction_whole_pack_split() -> None:
    from tests.integration.helpers import sha256_hex

    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc))
    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "c-k", "v1-k", "v2-k"
    s_create, _ = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": {
                "coordinator": sha256_hex(c_tok),
                "v1": sha256_hex(v1_tok),
                "v2": sha256_hex(v2_tok),
            },
            "initial": {"mode": "design_v3_kits"},
        },
    )
    assert s_create == 201

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=v1_tok)
    load_a_id = snap["loads"][0]["loadId"]

    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/claim", {"revision": 1}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/pickup", {"revision": 2}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200

    # Reduce A need from 20 -> 12 while OUT: whole-pack split -> toDeliver=10, toReturn=10
    assert invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 12}, token=c_tok, idem_key=str(uuid.uuid4()))[0] == 200
    _, snap_mid = invoke_http(handler, "GET", f"/rounds/{round_id}", token=v1_tok)
    load_mid = snap_mid["loads"][0]
    assert load_mid["toDeliver"] == 10 and load_mid["toReturn"] == 10

    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 4}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/return", {"revision": 5}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200

    _, snap_end = invoke_http(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    assert snap_end["stock"] == {"received": 40, "available": 30, "reserved": 0, "inTransit": 0, "delivered": 10}


@pytest.mark.integration
def test_server_backed_acknowledge_reedit_replay_and_legacy_compat() -> None:
    repo = InMemoryRepository()
    clock = [datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)]
    handler = create_handler(repo=repo, now_fn=lambda: clock[0])
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_id = snap["loads"][0]["loadId"]

    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200

    # Edit A need 20 -> 12 -> instructionRevision=4
    assert invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 12}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))[0] == 200
    _, snap_pre_ack = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])

    ack_key = str(uuid.uuid4())
    s1, r1 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/acknowledge", {"revision": 4}, token=tokens["v1"], idem_key=ack_key)
    s2, r2 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/acknowledge", {"revision": 4}, token=tokens["v1"], idem_key=ack_key)
    assert s1 == 200 and s2 == 200 and r1 == r2
    _, snap_post_ack = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert snap_post_ack["stock"] == snap_pre_ack["stock"]

    # Second EDIT 12 -> 8 bumps instructionRevision to 5 while acknowledgedRevision stays 4
    clock[0] += timedelta(minutes=1)
    assert invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 8}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))[0] == 200

    _, snap_mid = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    ld_mid = next(l for l in snap_mid["loads"] if l["loadId"] == load_id)
    assert ld_mid["instructionRevision"] == 5
    assert ld_mid["acknowledgedRevision"] == 4

    # Historical ACK_INSTRUCTION event stays in ledger (count == 1)
    _, led = invoke_http(handler, "GET", f"/rounds/{round_id}/ledger", token=tokens["coordinator"])
    assert [e["kind"] for e in led["events"]].count("ACK_INSTRUCTION") == 1

    # Deliver still works with load.revision (5) even without re-ack at API level (legacy-compatible)
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/deliver", {"revision": 5}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
