"""Real DynamoDBRepository integration tests against DynamoDB Local."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import os
import threading
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ReadTimeoutError
import pytest

from domain.invariants import EventRecord, ProposalState, validate_invariants
from handler import create_handler
from repository import DynamoDBRepository, IdempotencyRecord, TransactionConflictError
from tests.integration.helpers import create_demo_round, invoke_http, sha256_hex

DYNAMODB_LOCAL_ENDPOINT = os.environ.get("DYNAMODB_LOCAL_ENDPOINT", "http://127.0.0.1:8000")
FIXED_NOW = datetime.now(timezone.utc).replace(microsecond=0)


def _make_ddb_client():
    return boto3.client(
        "dynamodb",
        endpoint_url=DYNAMODB_LOCAL_ENDPOINT,
        region_name="ap-south-1",
        aws_access_key_id="test",
        aws_secret_access_key="test",
        config=Config(connect_timeout=2, read_timeout=5, retries={"max_attempts": 0}),
    )


@pytest.fixture(scope="module")
def ddb_table():
    require_db = os.environ.get("NIYOJAN_REQUIRE_DB", "").lower() in ("1", "true", "yes")
    client = _make_ddb_client()
    try:
        client.list_tables()
    except (BotoCoreError, ClientError) as exc:
        msg = f"DynamoDB Local not reachable at {DYNAMODB_LOCAL_ENDPOINT}: {exc}"
        if require_db:
            pytest.fail(msg)
        pytest.skip(msg)

    table_name = f"niyojan-test-{uuid.uuid4().hex[:8]}"
    client.create_table(
        TableName=table_name,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "PK", "AttributeType": "S"},
            {"AttributeName": "SK", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "PK", "KeyType": "HASH"},
            {"AttributeName": "SK", "KeyType": "RANGE"},
        ],
    )
    client.update_time_to_live(
        TableName=table_name,
        TimeToLiveSpecification={"Enabled": True, "AttributeName": "ttlEpoch"},
    )
    try:
        yield table_name, client
    finally:
        try:
            client.delete_table(TableName=table_name)
        except Exception:
            pass


def _make_repo_and_handler(ddb_table):
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    handler = create_handler(repo=repo, now_fn=lambda: FIXED_NOW)
    return repo, handler


def _stock_dict(state) -> dict[str, int]:
    return validate_invariants(state)


@pytest.mark.integration
def test_dynamodb_local_hygiene_kit_lifecycle(ddb_table) -> None:
    _, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler, mode="design_v3_kits")
    round_path = f"/rounds/{round_id}"

    def request(method, suffix, body=None, *, role="coordinator", expected=200):
        status, response = invoke_http(
            handler, method, f"{round_path}{suffix}", body,
            token=tokens[role], idem_key=str(uuid.uuid4()) if body is not None else None,
        )
        assert status == expected, response
        return response

    request("PUT", "/needs/A", {"version": 1, "need": 18})
    proposal = request("POST", "/proposals", {"version": 2})
    changes = {change["site"]: change for change in proposal["changes"]}
    assert changes["A"]["after"] == 15
    assert changes["A"]["remaining"] == 3
    assert changes["A"]["reason"] == "RELEASE"
    assert changes["B"]["after"] == 15
    request("POST", f"/proposals/{proposal['proposalId']}/approve", {"version": 2})

    approved = request("GET", "")
    assert approved["stock"] == {
        "received": 40, "available": 10, "reserved": 30, "inTransit": 0, "delivered": 0,
    }
    load = next(load for load in approved["loads"] if load["site"] == "B")
    load_path = f"/loads/{load['loadId']}"
    request("POST", f"{load_path}/claim", {"revision": load["revision"]}, role="v1")
    request("POST", f"{load_path}/pickup", {"revision": load["revision"] + 1}, role="v1")
    assert request("GET", "")["stock"] == {
        "received": 40, "available": 10, "reserved": 15, "inTransit": 15, "delivered": 0,
    }
    request("POST", f"{load_path}/deliver", {"revision": load["revision"] + 2}, role="v1")

    fresh_repo, _ = _make_repo_and_handler(ddb_table)
    saved = fresh_repo.get_state(round_id)
    assert saved is not None
    assert (saved.resource_type, saved.pack_size) == ("hygiene_kits", 5)
    assert saved.sites["B"].delivered == 15
    assert _stock_dict(saved) == {
        "received": 40, "available": 10, "reserved": 15, "inTransit": 0, "delivered": 15,
    }
    events, _ = fresh_repo.list_events(round_id, None, limit=100)
    assert [event.kind for event in sorted(events, key=lambda event: event.version)] == [
        "CREATE", "EDIT", "APPROVE", "CLAIM", "PICKUP", "DELIVER",
    ]


@pytest.mark.integration
def test_dynamodb_local_50_claim_race(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler)

    status, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    assert status == 200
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
    busies = [r for r in results if r[0] == 503]
    others = [r for r in results if r[0] not in (200, 409, 503)]

    assert len(others) == 0, f"Unexpected status codes: {others}"
    assert len(successes) == 1, f"Expected 1 winner, got {len(successes)} (busies={len(busies)})"
    assert len(conflicts) == 49, f"Expected 49 logical conflicts, got {len(conflicts)} (busies={len(busies)})"
    assert all(r[1]["code"] == "ALREADY_CLAIMED" for r in conflicts)

    events, _ = repo.list_events(round_id, None, limit=100)
    claim_events = [e for e in events if e.kind == "CLAIM"]
    assert len(claim_events) == 1

    state = repo.get_state(round_id)
    assert state is not None
    assert _stock_dict(state) == {
        "received": 30,
        "available": 10,
        "reserved": 20,
        "inTransit": 0,
        "delivered": 0,
    }


@pytest.mark.integration
def test_dynamodb_local_approval_conflicts(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler)

    s, _ = invoke_http(
        handler,
        "PUT",
        f"/rounds/{round_id}/needs/A",
        {"version": 1, "need": 8},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s == 200

    s1, p1 = invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals",
        {"version": 2},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    s2, p2 = invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals",
        {"version": 2},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s1 == 200 and s2 == 200

    barrier = threading.Barrier(2)

    def approve(prop_id: str) -> tuple[str, int, dict | None]:
        barrier.wait()
        code, body = invoke_http(
            handler,
            "POST",
            f"/rounds/{round_id}/proposals/{prop_id}/approve",
            {"version": 2},
            token=tokens["coordinator"],
            idem_key=str(uuid.uuid4()),
        )
        return prop_id, code, body

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(approve, [p1["proposalId"], p2["proposalId"]]))

    winners = [r for r in results if r[1] == 200]
    losers = [r for r in results if r[1] == 409]
    assert len(winners) == 1, f"Expected 1 approval winner, got {results}"
    assert len(losers) == 1, f"Expected 1 approval conflict, got {results}"
    assert losers[0][2]["code"] in ("STALE_PROPOSAL", "CONFLICT")

    winner_id = winners[0][0]
    loser_id = losers[0][0]

    # Fresh-key re-approval of winner -> ALREADY_APPROVED
    s_dup, b_dup = invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals/{winner_id}/approve",
        {"version": 3},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_dup == 409
    assert b_dup["code"] == "ALREADY_APPROVED"

    # Fresh-key approval of loser -> STALE_PROPOSAL
    s_stale, b_stale = invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals/{loser_id}/approve",
        {"version": 3},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_stale == 409
    assert b_stale["code"] == "STALE_PROPOSAL"

    events, _ = repo.list_events(round_id, None, limit=100)
    assert len([e for e in events if e.kind == "APPROVE"]) == 1

    state = repo.get_state(round_id)
    assert state is not None
    assert _stock_dict(state) == {
        "received": 30,
        "available": 7,
        "reserved": 23,
        "inTransit": 0,
        "delivered": 0,
    }


@pytest.mark.integration
def test_dynamodb_local_response_loss_replay_and_golden_trip(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler)

    # Edit A to 8, preview, approve
    assert invoke_http(
        handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8},
        token=tokens["coordinator"], idem_key=str(uuid.uuid4()),
    )[0] == 200
    s_p, p = invoke_http(
        handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2},
        token=tokens["coordinator"], idem_key=str(uuid.uuid4()),
    )
    assert s_p == 200
    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/proposals/{p['proposalId']}/approve", {"version": 2},
        token=tokens["coordinator"], idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Claim and pickup A by v1
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_a_id = next(ld["loadId"] for ld in snap["loads"] if ld["site"] == "A")

    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/claim", {"revision": 3},
        token=tokens["v1"], idem_key=str(uuid.uuid4()),
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/pickup", {"revision": 4},
        token=tokens["v1"], idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Edit A to 5 while in transit -> revision 6
    assert invoke_http(
        handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 5},
        token=tokens["coordinator"], idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Deliver 5 with dropped response -> replay identical key
    deliver_key = str(uuid.uuid4())
    s_d1, b_d1 = invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 6},
        token=tokens["v1"], idem_key=deliver_key,
    )
    s_d2, b_d2 = invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 6},
        token=tokens["v1"], idem_key=deliver_key,
    )
    assert s_d1 == 200 and s_d2 == 200
    assert b_d1 == b_d2

    # Same key with different body -> KEY_REUSED
    s_reuse, b_reuse = invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/deliver", {"revision": 999},
        token=tokens["v1"], idem_key=deliver_key,
    )
    assert s_reuse == 409
    assert b_reuse["code"] == "KEY_REUSED"

    # Return 3 with dropped response -> replay identical key
    return_key = str(uuid.uuid4())
    s_r1, b_r1 = invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/return", {"revision": 7},
        token=tokens["v1"], idem_key=return_key,
    )
    s_r2, b_r2 = invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/return", {"revision": 7},
        token=tokens["v1"], idem_key=return_key,
    )
    assert s_r1 == 200 and s_r2 == 200
    assert b_r1 == b_r2

    events, _ = repo.list_events(round_id, None, limit=100)
    assert len([e for e in events if e.kind == "DELIVER"]) == 1
    assert len([e for e in events if e.kind == "RETURN"]) == 1

    state = repo.get_state(round_id)
    assert state is not None
    assert _stock_dict(state) == {
        "received": 30,
        "available": 10,
        "reserved": 15,
        "inTransit": 0,
        "delivered": 5,
    }


@pytest.mark.integration
def test_dynamodb_local_no_partial_transactions(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, _ = create_demo_round(handler)

    state = repo.get_state(round_id)
    assert state is not None
    assert state.version == 1

    now_epoch = int(FIXED_NOW.timestamp())
    stale_version = 999

    # 1. Failed save_proposal must not write PLAN or REQ
    bad_plan_id = f"plan-{uuid.uuid4()}"
    bad_req_key = f"req-{uuid.uuid4()}"
    bad_proposal = ProposalState(
        proposal_id=bad_plan_id,
        round_id=round_id,
        base_version=1,
        available_after=10,
        changes=[],
        status="PENDING",
        expires_at=state.expires_at,
        ttl_epoch=state.ttl_epoch,
    )
    bad_req = IdempotencyRecord(
        round_id=round_id,
        actor="coordinator",
        key=bad_req_key,
        fingerprint="fp",
        status_code=200,
        body={"ok": True},
        ttl_epoch=state.ttl_epoch,
    )
    with pytest.raises(TransactionConflictError):
        repo.save_proposal(round_id, stale_version, now_epoch, bad_proposal, bad_req)

    assert repo.get_proposal(round_id, bad_plan_id) is None
    assert repo.get_idempotency(round_id, "coordinator", bad_req_key) is None

    # 2. Failed commit_transition must not write STATE, EVT, or REQ
    bad_state = deepcopy(state)
    bad_state.version = 2
    bad_evt = EventRecord(
        event_id=f"evt-{uuid.uuid4()}",
        version=2,
        at=FIXED_NOW.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        actor="coordinator",
        kind="EDIT",
        subject="A",
        details="stale test",
        stock={"received": 30, "available": 10, "reserved": 20, "inTransit": 0, "delivered": 0},
    )
    bad_req_2 = IdempotencyRecord(
        round_id=round_id,
        actor="coordinator",
        key=f"req-{uuid.uuid4()}",
        fingerprint="fp2",
        status_code=200,
        body={"ok": True},
        ttl_epoch=state.ttl_epoch,
    )
    with pytest.raises(TransactionConflictError):
        repo.commit_transition(stale_version, now_epoch, bad_state, bad_evt, req_record=bad_req_2)

    current_state = repo.get_state(round_id)
    assert current_state is not None and current_state.version == 1
    events, _ = repo.list_events(round_id, None, limit=100)
    assert len(events) == 1
    assert repo.get_idempotency(round_id, "coordinator", bad_req_2.key) is None


@pytest.mark.integration
def test_dynamodb_local_v2_policy_capacity_subsequent_trip(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id = str(uuid.uuid4())
    tokens = {
        "coordinator": f"coord-{uuid.uuid4()}",
        "v1": f"v1-{uuid.uuid4()}",
        "v2": f"v2-{uuid.uuid4()}",
    }
    s_create, created = invoke_http(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": {k: sha256_hex(v) for k, v in tokens.items()},
            "initial": {
                "mode": "custom",
                "received": 6,
                "policy": {"capacity": 4, "weights": {"1": 10, "2": 20, "3": 5}},
                "sites": [
                    {"site": "A", "need": 6, "minimum": 1, "priority": 1},
                    {"site": "B", "need": 6, "minimum": 1, "priority": 2},
                ],
            },
        },
    )
    assert s_create == 201
    s_snap0, snap0 = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    assert s_snap0 == 200
    assert snap0["policy"] == {"capacity": 4, "weights": {"1": 10, "2": 20, "3": 5}}

    # Preview & approve: B (weight 20) gets 4 (CAPACITY), A (weight 10) gets 2 (LOW_STOCK)
    s_p1, p1 = invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals",
        {"version": 1},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_p1 == 200
    changes_by_site = {c["site"]: c for c in p1["changes"]}
    assert changes_by_site["B"]["after"] == 4
    assert "CAPACITY" in changes_by_site["B"]["blockers"]
    assert changes_by_site["A"]["after"] == 2
    assert "LOW_STOCK" in changes_by_site["A"]["blockers"]

    assert invoke_http(
        handler,
        "POST",
        f"/rounds/{round_id}/proposals/{p1['proposalId']}/approve",
        {"version": 1},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Complete trip for B (4 units)
    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_b = next(ld for ld in snap["loads"] if ld["site"] == "B")
    load_b_id = load_b["loadId"]
    rev = load_b["revision"]
    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_b_id}/claim", {"revision": rev},
        token=tokens["v1"], idem_key=str(uuid.uuid4()),
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_b_id}/pickup", {"revision": rev + 1},
        token=tokens["v1"], idem_key=str(uuid.uuid4()),
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/rounds/{round_id}/loads/{load_b_id}/deliver", {"revision": rev + 2},
        token=tokens["v1"], idem_key=str(uuid.uuid4()),
    )[0] == 200

    # Subsequent trip check: B has 4 delivered, 2 remaining, 0 available
    state = repo.get_state(round_id)
    assert state is not None
    assert state.policy.capacity == 4
    assert state.policy.weights == {"1": 10, "2": 20, "3": 5}
    assert _stock_dict(state) == {
        "received": 6,
        "available": 0,
        "reserved": 2,
        "inTransit": 0,
        "delivered": 4,
    }


@pytest.mark.integration
def test_dynamodb_local_expiry_boundary(ddb_table) -> None:
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    base_now = datetime.now(timezone.utc).replace(microsecond=0)
    t_frac = base_now + timedelta(microseconds=400000)
    clock = {"now": t_frac}
    handler = create_handler(repo=repo, now_fn=lambda: clock["now"])
    round_id, tokens = create_demo_round(handler)

    state = repo.get_state(round_id)
    assert state is not None
    # Ceiling whole second: base_now + 0.400s -> base_now + 1s + TTL_HOURS (8h)
    expected_ttl_epoch = int((base_now + timedelta(seconds=1, hours=8)).timestamp())
    assert state.ttl_epoch == expected_ttl_epoch

    # 1 second before expiry: edit succeeds
    clock["now"] = datetime.fromtimestamp(expected_ttl_epoch - 1, tz=timezone.utc)
    s_ok, _ = invoke_http(
        handler,
        "PUT",
        f"/rounds/{round_id}/needs/A",
        {"version": 1, "need": 8},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_ok == 200

    # At exact expiry boundary: mutation is rejected with 410
    clock["now"] = datetime.fromtimestamp(expected_ttl_epoch, tz=timezone.utc)
    s_exp, b_exp = invoke_http(
        handler,
        "PUT",
        f"/rounds/{round_id}/needs/A",
        {"version": 2, "need": 7},
        token=tokens["coordinator"],
        idem_key=str(uuid.uuid4()),
    )
    assert s_exp == 410
    assert b_exp["code"] in ("EXPIRED", "ROUND_EXPIRED")


@pytest.mark.integration
def test_dynamodb_local_boto3_timeout_config_and_replay(ddb_table, monkeypatch: pytest.MonkeyPatch) -> None:
    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.connect_timeout == 1.5
    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.read_timeout == 2.0
    assert DynamoDBRepository.DEFAULT_BOTO_CONFIG.retries == {"max_attempts": 1, "mode": "standard"}

    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler)

    real_transact = repo._client.transact_write_items
    calls = {"n": 0}

    def flaky_transact(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ReadTimeoutError(endpoint_url=DYNAMODB_LOCAL_ENDPOINT)
        return real_transact(*args, **kwargs)

    monkeypatch.setattr(repo._client, "transact_write_items", flaky_transact)

    idem_key = str(uuid.uuid4())
    s_err, b_err = invoke_http(
        handler,
        "PUT",
        f"/rounds/{round_id}/needs/A",
        {"version": 1, "need": 8},
        token=tokens["coordinator"],
        idem_key=idem_key,
    )
    assert s_err == 500
    assert b_err["code"] == "INTERNAL"

    # Same-key retry succeeds cleanly once connectivity recovers
    s_retry, b_retry = invoke_http(
        handler,
        "PUT",
        f"/rounds/{round_id}/needs/A",
        {"version": 1, "need": 8},
        token=tokens["coordinator"],
        idem_key=idem_key,
    )
    assert s_retry == 200
    assert b_retry["version"] == 2


@pytest.mark.integration
def test_dynamodb_local_ledger_before_version_pagination_and_round_replay(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)

    # 1. POST /rounds replay and 409 ROUND_EXISTS
    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "c-ddb-rep", "v1-ddb-rep", "v2-ddb-rep"
    payload = {
        "roundId": round_id,
        "tokenHashes": {
            "coordinator": sha256_hex(c_tok),
            "v1": sha256_hex(v1_tok),
            "v2": sha256_hex(v2_tok),
        },
        "initial": {
            "mode": "custom",
            "received": 30,
            "sites": [{"site": "A", "need": 10, "minimum": 1, "priority": 1}],
        },
    }
    s1, b1 = invoke_http(handler, "POST", "/rounds", payload)
    assert s1 == 201
    s2, b2 = invoke_http(handler, "POST", "/rounds", payload)
    assert s2 == 201 and b2 == b1

    diff_payload = {**payload, "initial": {**payload["initial"], "received": 99}}
    s_conflict, b_conflict = invoke_http(handler, "POST", "/rounds", diff_payload)
    assert s_conflict == 409 and b_conflict["code"] == "ROUND_EXISTS"

    # 2. Generate >25 events (1 CREATE + 27 EDITs = 28 events) and paginate via beforeVersion
    for i in range(1, 28):
        s_edit, _ = invoke_http(
            handler,
            "PUT",
            f"/rounds/{round_id}/needs/A",
            {"version": i, "need": 10 + i},
            token=c_tok,
            idem_key=str(uuid.uuid4()),
        )
        assert s_edit == 200

    s_p1, p1 = invoke_http(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok)
    assert s_p1 == 200
    assert len(p1["events"]) == 25
    assert p1["nextBeforeVersion"] is not None

    s_p2, p2 = invoke_http(
        handler,
        "GET",
        f"/rounds/{round_id}/ledger",
        token=c_tok,
        query={"beforeVersion": str(p1["nextBeforeVersion"])},
    )
    assert s_p2 == 200
    assert len(p2["events"]) == 3
    assert p2.get("nextBeforeVersion") is None

    all_versions = [e["version"] for e in p1["events"]] + [e["version"] for e in p2["events"]]
    assert all_versions == list(range(28, 0, -1))


@pytest.mark.integration
def test_dynamodb_local_acknowledge_persistence_and_replay(ddb_table) -> None:
    repo, handler = _make_repo_and_handler(ddb_table)
    round_id, tokens = create_demo_round(handler)

    _, snap = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["v1"])
    load_id = snap["loads"][0]["loadId"]

    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/claim", {"revision": 1}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/pickup", {"revision": 2}, token=tokens["v1"], idem_key=str(uuid.uuid4()))[0] == 200
    assert invoke_http(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 10}, token=tokens["coordinator"], idem_key=str(uuid.uuid4()))[0] == 200

    ack_key = str(uuid.uuid4())
    s1, r1 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/acknowledge", {"revision": 4}, token=tokens["v1"], idem_key=ack_key)
    s2, r2 = invoke_http(handler, "POST", f"/rounds/{round_id}/loads/{load_id}/acknowledge", {"revision": 4}, token=tokens["v1"], idem_key=ack_key)
    assert s1 == 200 and s2 == 200 and r1 == r2

    _, snap_after = invoke_http(handler, "GET", f"/rounds/{round_id}", token=tokens["coordinator"])
    ld = snap_after["loads"][0]
    assert ld["instructionRevision"] == 4
    assert ld["acknowledgedRevision"] == 4
    assert ld["acknowledgedBy"] == "v1"


@pytest.mark.integration
def test_dynamodb_local_org_workspace_invite_and_removal(
    ddb_table, monkeypatch
) -> None:
    from org_auth import issue_test_token
    from org_repository import DynamoDBOrgRepository

    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "ddb-org-test-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    clk = lambda: FIXED_NOW
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    org_repo = DynamoDBOrgRepository(table_name=table_name, client=client)
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)
    now_epoch = int(clk().timestamp())

    org_tok = issue_test_token("uid-ddb-org", "org@ddb.test", exp=now_epoch + 3600)
    vol_tok = issue_test_token("uid-ddb-vol", "vol@ddb.test", exp=now_epoch + 3600)

    s_ws, b_ws = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "DDB Org"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_ws == 201
    org_id = b_ws["workspace"]["orgId"]

    s_inv, b_inv = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "vol@ddb.test", "role": "volunteer"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_inv == 201
    invite_token = b_inv["inviteToken"]

    s_acc, b_acc = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_acc == 200
    assert b_acc["member"]["role"] == "volunteer"

    # Atomic invite replay check
    s_rep, b_rep = invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": invite_token},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_rep == 409
    assert b_rep["code"] == "INVITE_USED"

    # Admins can edit their own member record without targeting it twice in one transaction.
    self_update_status, self_update = invoke_http(
        handler,
        "PATCH",
        f"/org/workspaces/{org_id}/members/uid-ddb-org",
        {"status": "ACTIVE"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert self_update_status == 200, self_update
    assert self_update["member"]["status"] == "ACTIVE"

    # Remove volunteer and verify 403
    s_rem, _ = invoke_http(
        handler,
        "PATCH",
        f"/org/workspaces/{org_id}/members/uid-ddb-vol",
        {"status": "REMOVED"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_rem == 200

    s_denied, b_denied = invoke_http(
        handler,
        "GET",
        f"/org/workspaces/{org_id}/members",
        token=vol_tok,
    )
    assert s_denied == 403
    assert b_denied["code"] == "FORBIDDEN"

    other_token = issue_test_token("uid-ddb-alt", "alt@ddb.test", exp=now_epoch + 3600)
    status, invite = invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/invites",
        {"email": "alt@ddb.test", "role": "organizer"},
        token=org_tok, idem_key=str(uuid.uuid4()),
    )
    assert status == 201
    status, _ = invoke_http(
        handler, "POST", "/org/invites/accept", {"inviteToken": invite["inviteToken"]},
        token=other_token, idem_key=str(uuid.uuid4()),
    )
    assert status == 200

    # Both requests see the same membership before either transaction starts.
    list_members = org_repo.list_members
    barrier = threading.Barrier(2)

    def synchronized_list_members(workspace_id):
        members = list_members(workspace_id)
        barrier.wait(timeout=5)
        return members

    monkeypatch.setattr(org_repo, "list_members", synchronized_list_members)

    def remove_self(identity):
        uid, token = identity
        return invoke_http(
            handler, "PATCH", f"/org/workspaces/{org_id}/members/{uid}",
            {"status": "REMOVED"}, token=token, idem_key=str(uuid.uuid4()),
        )[0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(remove_self, [("uid-ddb-org", org_tok), ("uid-ddb-alt", other_token)]))
    assert sorted(statuses) == [200, 409]
    assert sum(member.role == "organizer" and member.status == "ACTIVE" for member in list_members(org_id)) == 1


@pytest.mark.integration
def test_dynamodb_local_org_shared_jacket_race_and_mixed_trip_cancel(
    ddb_table, monkeypatch
) -> None:
    from org_auth import issue_test_token
    from org_repository import DynamoDBOrgRepository

    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "ddb-org-gate2-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    clk = lambda: FIXED_NOW
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    org_repo = DynamoDBOrgRepository(table_name=table_name, client=client)
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)
    now_epoch = int(clk().timestamp())

    org_tok = issue_test_token("uid-ddb-g2-org", "org2@ddb.test", exp=now_epoch + 3600)
    _, b_ws = invoke_http(
        handler,
        "POST",
        "/org/workspaces",
        {"name": "DDB Gate 2 Org"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    org_id = b_ws["workspace"]["orgId"]

    _, b_hub = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB Hub", "type": "hub", "openHours": "08-20"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    hub_id = b_hub["location"]["locationId"]

    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB Shelter", "type": "shelter", "openHours": "24/7"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    sh_id = b_sh["location"]["locationId"]

    assert (
        invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/locations/{hub_id}/intake",
            {"variant": "jacket:M", "quantity": 6, "condition": "new"},
            token=org_tok,
            idem_key=str(uuid.uuid4()),
        )[0]
        == 201
    )

    def _reserve():
        return invoke_http(
            handler,
            "POST",
            f"/org/workspaces/{org_id}/trips",
            {
                "hubId": hub_id,
                "shelterId": sh_id,
                "lines": [{"variant": "jacket:M", "quantity": 4}],
            },
            token=org_tok,
            idem_key=str(uuid.uuid4()),
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_reserve)
        f2 = pool.submit(_reserve)
        r1, r2 = f1.result(), f2.result()

    assert sorted([r1[0], r2[0]]) == [201, 409]
    winner = r1 if r1[0] == 201 else r2
    trip_id = winner[1]["trip"]["tripId"]

    s_can, b_can = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/cancel",
        {},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_can == 200
    assert b_can["trip"]["status"] == "CANCELLED"

    _, b_inv = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/inventory", token=org_tok
    )
    jm = next(b for b in b_inv["balances"] if b["variant"] == "jacket:M")
    assert jm["usable"] == 6 and jm["reserved"] == 0


@pytest.mark.integration
def test_dynamodb_local_org_claim_expiry_and_mid_route_ack(
    ddb_table, monkeypatch
) -> None:
    from org_auth import issue_test_token
    from org_repository import DynamoDBOrgRepository

    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "ddb-org-gate3-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    now_box = [FIXED_NOW]
    clk = lambda: now_box[0]
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    org_repo = DynamoDBOrgRepository(table_name=table_name, client=client)
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)
    now_epoch = int(FIXED_NOW.timestamp())

    org_tok = issue_test_token("uid-ddb-g3-org", "org3@ddb.test", exp=now_epoch + 86400)
    vol_tok = issue_test_token("uid-ddb-g3-vol", "vol3@ddb.test", exp=now_epoch + 86400)

    _, b_ws = invoke_http(
        handler, "POST", "/org/workspaces", {"name": "DDB Gate 3"}, token=org_tok, idem_key=str(uuid.uuid4())
    )
    org_id = b_ws["workspace"]["orgId"]

    _, b_inv_m = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "vol3@ddb.test", "role": "volunteer"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": b_inv_m["inviteToken"]},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )

    _, b_hub = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB G3 Hub", "type": "hub", "openHours": "24/7"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB G3 Shelter", "type": "shelter", "openHours": "24/7"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    hub_id = b_hub["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{hub_id}/intake",
        {"variant": "blanket", "quantity": 10, "condition": "new"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    _, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {"hubId": hub_id, "shelterId": sh_id, "lines": [{"variant": "blanket", "quantity": 8}]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    trip_id = b_trip["trip"]["tripId"]

    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/claim", {"claimTtlMinutes": 10}, token=vol_tok, idem_key=str(uuid.uuid4())
    )[0] == 200

    now_box[0] = FIXED_NOW + timedelta(minutes=11)
    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/pickup", {}, token=vol_tok, idem_key=str(uuid.uuid4())
    )[0] == 409
    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/release-expired", {}, token=org_tok, idem_key=str(uuid.uuid4())
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/claim", {"claimTtlMinutes": 30}, token=vol_tok, idem_key=str(uuid.uuid4())
    )[0] == 200
    assert invoke_http(
        handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/pickup", {}, token=vol_tok, idem_key=str(uuid.uuid4())
    )[0] == 200

    s_rev, b_rev = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/revise",
        {"lines": [{"variant": "blanket", "toDeliver": 5}]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_rev == 200
    irev = b_rev["trip"]["instructionRevision"]
    s_ack, b_ack = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/acknowledge",
        {"revision": irev},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )
    assert s_ack == 200 and b_ack["trip"]["acknowledgedRevision"] == irev


@pytest.mark.integration
def test_dynamodb_local_org_receipt_reconcile_and_handover(
    ddb_table, monkeypatch
) -> None:
    from org_auth import issue_test_token
    from org_repository import DynamoDBOrgRepository

    monkeypatch.setenv("NIYOJAN_AUTH_MODE", "test")
    monkeypatch.setenv("NIYOJAN_TEST_AUTH_SECRET", "ddb-org-gate45-secret")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("NIYOJAN_ALLOW_TEST_AUTH", raising=False)

    clk = lambda: FIXED_NOW
    table_name, client = ddb_table
    repo = DynamoDBRepository(table_name=table_name, client=client)
    org_repo = DynamoDBOrgRepository(table_name=table_name, client=client)
    handler = create_handler(repo=repo, org_repo=org_repo, now_fn=clk)
    now_epoch = int(FIXED_NOW.timestamp())

    org_tok = issue_test_token("uid-ddb-g45-org", "org45@ddb.test", exp=now_epoch + 86400)
    vol_tok = issue_test_token("uid-ddb-g45-vol", "vol45@ddb.test", exp=now_epoch + 86400)

    _, b_ws = invoke_http(
        handler, "POST", "/org/workspaces", {"name": "DDB Gate 45"}, token=org_tok, idem_key=str(uuid.uuid4())
    )
    org_id = b_ws["workspace"]["orgId"]

    _, b_inv_m = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/invites",
        {"email": "vol45@ddb.test", "role": "volunteer"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    invoke_http(
        handler,
        "POST",
        "/org/invites/accept",
        {"inviteToken": b_inv_m["inviteToken"]},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )

    _, b_hub = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB G45 Hub", "type": "hub", "openHours": "24/7"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    _, b_sh = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations",
        {"name": "DDB G45 Shelter", "type": "shelter", "openHours": "24/7"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    hub_id = b_hub["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/locations/{hub_id}/intake",
        {"variant": "jacket:M", "quantity": 6, "condition": "new"},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    _, b_trip = invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips",
        {"hubId": hub_id, "shelterId": sh_id, "lines": [{"variant": "jacket:M", "quantity": 4}]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )
    trip_id = b_trip["trip"]["tripId"]

    assert invoke_http(handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/claim", {}, token=vol_tok, idem_key=str(uuid.uuid4()))[0] == 200
    _, b_pk = invoke_http(handler, "POST", f"/org/workspaces/{org_id}/trips/{trip_id}/pickup", {}, token=vol_tok, idem_key=str(uuid.uuid4()))
    rev = b_pk["trip"]["revision"]

    assert invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/deliver",
        {"revision": rev, "lines": [{"variant": "jacket:M", "delivered": 4, "returned": 0, "damaged": 0}]},
        token=vol_tok,
        idem_key=str(uuid.uuid4()),
    )[0] == 200
    assert invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/receipt",
        {"lines": [{"variant": "jacket:M", "accepted": 3, "damaged": 1, "refused": 0}]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )[0] == 200
    assert invoke_http(
        handler,
        "POST",
        f"/org/workspaces/{org_id}/trips/{trip_id}/reconcile",
        {"lines": [{"variant": "jacket:M", "returnedUsable": 0, "quarantined": 1, "writtenOff": 0}]},
        token=org_tok,
        idem_key=str(uuid.uuid4()),
    )[0] == 200

    s_exp, b_exp = invoke_http(
        handler, "GET", f"/org/workspaces/{org_id}/handover-export", token=org_tok
    )
    assert s_exp == 200 and b_exp["reportSchemaVersion"] == 1
    jm = b_exp["balances"][0]
    assert jm["usable"] == 2 and jm["quarantined"] == 1 and jm["inTransit"] == 0
