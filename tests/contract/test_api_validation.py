"""API contract validation tests covering every operation and negative input/auth cases."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import uuid

from jsonschema import Draft202012Validator, FormatChecker
import pytest

from handler import create_handler
from repository import InMemoryRepository


def _sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode("ascii")).hexdigest()


def _invoke(handler, method: str, path: str, body=None, token: str | None = None, idem_key: str | None = None, content_type: str = "application/json", query: dict | None = None):
    headers = {}
    if body is not None and content_type:
        headers["Content-Type"] = content_type
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if idem_key is not None:
        headers["Idempotency-Key"] = idem_key
    event = {
        "version": "2.0",
        "rawPath": f"/v1{path}",
        "rawQueryString": "",
        "headers": headers,
        "queryStringParameters": query or {},
        "requestContext": {
            "http": {"method": method, "path": f"/v1{path}"},
            "stage": "$default",
        },
        "body": json.dumps(body) if isinstance(body, (dict, list)) else body,
        "isBase64Encoded": False,
    }
    resp = handler(event, None)
    parsed = json.loads(resp["body"]) if resp["body"] else None
    return resp["statusCode"], parsed, resp["headers"]


def _validate_response(spec: dict, schema_name: str, data: dict) -> None:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": f"#/components/schemas/{schema_name}",
        "components": spec["components"],
    }
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(data)


@pytest.fixture
def spec() -> dict:
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent.parent
    return json.loads((root / "Niyojan.openapi.json").read_text(encoding="utf-8"))


@pytest.mark.contract
def test_all_operations_match_openapi_responses(spec: dict) -> None:
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)

    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "coord-secret-token", "v1-secret-token", "v2-secret-token"
    create_body = {
        "roundId": round_id,
        "tokenHashes": {
            "coordinator": _sha256_hex(c_tok),
            "v1": _sha256_hex(v1_tok),
            "v2": _sha256_hex(v2_tok),
        },
        "initial": {"mode": "demo"},
    }
    status, data, headers = _invoke(handler, "POST", "/rounds", create_body)
    assert status == 201
    assert headers["Cache-Control"] == "no-store"
    _validate_response(spec, "Created", data)

    # Snapshot
    status, snap, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    assert status == 200
    _validate_response(spec, "Snapshot", snap)

    # EditNeed
    status, rec, _ = _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # Preview
    status, prop, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Proposal", prop)

    # Approve
    status, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals/{prop['proposalId']}/approve", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # Get loadId for A
    _, snap, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=v1_tok)
    load_a = next(l for l in snap["loads"] if l["site"] == "A")

    # Claim
    status, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a['loadId']}/claim", {"revision": load_a["revision"]}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # Pickup
    status, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a['loadId']}/pickup", {"revision": load_a["revision"] + 1}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # Edit A to 5 -> RETURN_DUE after deliver
    status, rec, _ = _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 5, "need": 5}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert status == 200

    # Deliver
    status, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a['loadId']}/deliver", {"revision": load_a["revision"] + 3}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # ReturnLoad
    status, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a['loadId']}/return", {"revision": load_a["revision"] + 4}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert status == 200
    _validate_response(spec, "Receipt", rec)

    # Ledger
    status, events, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok)
    assert status == 200
    _validate_response(spec, "Events", events)
    assert len(events["events"]) == 8


@pytest.mark.contract
def test_negative_validation_auth_size_and_expiry(spec: dict) -> None:
    current_time = [datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)]
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: current_time[0])

    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "coord-secret-token", "v1-secret-token", "v2-secret-token"
    _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": {"coordinator": _sha256_hex(c_tok), "v1": _sha256_hex(v1_tok), "v2": _sha256_hex(v2_tok)},
            "initial": {"mode": "demo"},
        },
    )

    # Bad UUID in path
    s, err, _ = _invoke(handler, "GET", "/rounds/not-a-uuid", token=c_tok)
    assert s == 400 and err["code"] == "BAD_REQUEST"
    _validate_response(spec, "Error", err)

    # Wrong JSON type (bool as int, float as int)
    s, err, _ = _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": True, "need": 8}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s == 422 and err["code"] == "INVALID_INPUT"
    s, err, _ = _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8.5}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s == 422 and err["code"] == "INVALID_INPUT"

    # Unknown field
    s, err, _ = _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8, "extra": 1}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s == 422 and err["code"] == "INVALID_INPUT"

    # Oversized input (>16 KiB)
    big_body = json.dumps({"roundId": round_id, "pad": "x" * (17 * 1024)})
    s, err, _ = _invoke(handler, "POST", "/rounds", big_body)
    assert s == 413 and err["code"] == "TOO_LARGE"
    _validate_response(spec, "Error", err)

    # Malformed auth
    s, err, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=None)
    assert s == 401 and err["code"] == "UNAUTHENTICATED"
    s, err, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token="   ")
    assert s == 401 and err["code"] == "UNAUTHENTICATED"

    # Wrong round & wrong token give same 404
    s1, err1, _ = _invoke(handler, "GET", f"/rounds/{uuid.uuid4()}", token=c_tok)
    s2, err2, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token="wrong-token")
    assert s1 == 404 and err1["code"] == "NOT_FOUND"
    assert s2 == 404 and err2["code"] == "NOT_FOUND"

    # Role forbidden (volunteer calling ledger)
    s, err, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=v1_tok)
    assert s == 403 and err["code"] == "FORBIDDEN"

    # Expired session -> 410
    current_time[0] = current_time[0] + timedelta(hours=8, seconds=1)
    s, err, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    assert s == 410 and err["code"] == "EXPIRED"
    _validate_response(spec, "Error", err)


@pytest.mark.contract
def test_v2_custom_policy_and_error_contracts(spec: dict) -> None:
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)

    c_tok, v1_tok, v2_tok = "coord-v2", "v1-v2", "v2-v2"
    token_hashes = {
        "coordinator": _sha256_hex(c_tok),
        "v1": _sha256_hex(v1_tok),
        "v2": _sha256_hex(v2_tok),
    }

    # PolicyInput.weights: null must be rejected (422 INVALID_INPUT) per OpenAPI
    s_null_w, err_null_w, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": str(uuid.uuid4()),
            "tokenHashes": token_hashes,
            "initial": {
                "mode": "custom",
                "received": 10,
                "sites": [{"site": "A", "need": 6, "minimum": 1, "priority": 1}],
                "policy": {"capacity": 4, "weights": None},
            },
        },
    )
    assert s_null_w == 422 and err_null_w["code"] == "INVALID_INPUT"
    _validate_response(spec, "Error", err_null_w)

    # 415 Unsupported Media Type (JSON_REQUIRED)
    s_415, err_415, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {"roundId": str(uuid.uuid4()), "tokenHashes": token_hashes, "initial": {"mode": "demo"}},
        content_type="text/plain",
    )
    assert s_415 == 415 and err_415["code"] == "JSON_REQUIRED"
    _validate_response(spec, "Error", err_415)

    # Custom V2 round with policy
    round_id = str(uuid.uuid4())
    s_create, created, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": token_hashes,
            "initial": {
                "mode": "custom",
                "received": 6,
                "sites": [
                    {"site": "A", "need": 6, "minimum": 1, "priority": 1},
                    {"site": "B", "need": 6, "minimum": 1, "priority": 2},
                ],
                "policy": {"capacity": 4, "weights": {"1": 10, "2": 20, "3": 5}},
            },
        },
    )
    assert s_create == 201
    _validate_response(spec, "Created", created)

    s_snap, snap, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    assert s_snap == 200
    _validate_response(spec, "Snapshot", snap)
    assert snap["policy"] == {"capacity": 4, "weights": {"1": 10, "2": 20, "3": 5}}

    # MISSING_KEY when Idempotency-Key header is omitted on mutation
    s_mk, err_mk, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 1}, token=c_tok, idem_key=None)
    assert s_mk == 400 and err_mk["code"] == "MISSING_KEY"
    _validate_response(spec, "Error", err_mk)

    # Preview & Approve V2 proposal
    prop_key = str(uuid.uuid4())
    s_prop, prop, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 1}, token=c_tok, idem_key=prop_key)
    assert s_prop == 200
    _validate_response(spec, "Proposal", prop)

    # KEY_REUSED when same Idempotency-Key is sent with different body
    s_kr, err_kr, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 99}, token=c_tok, idem_key=prop_key)
    assert s_kr == 409 and err_kr["code"] == "KEY_REUSED"
    _validate_response(spec, "Error", err_kr)

    s_app, rec, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals/{prop['proposalId']}/approve", {"version": 1}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s_app == 200
    _validate_response(spec, "Receipt", rec)

    # Preview & Approve when no allocation changes exist -> 409 NO_CHANGES
    s_prop2, prop2, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s_prop2 == 200
    _validate_response(spec, "Proposal", prop2)
    assert all(c["before"] == c["after"] for c in prop2["changes"])
    s_nc, err_nc, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals/{prop2['proposalId']}/approve", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s_nc == 409 and err_nc["code"] == "NO_CHANGES"
    _validate_response(spec, "Error", err_nc)

    # Ledger auth & beforeVersion contract checks
    s_v2_led, err_v2_led, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=v2_tok)
    assert s_v2_led == 403 and err_v2_led["code"] == "FORBIDDEN"
    _validate_response(spec, "Error", err_v2_led)

    s_xr_led, err_xr_led, _ = _invoke(handler, "GET", f"/rounds/{uuid.uuid4()}/ledger", token=c_tok)
    assert s_xr_led == 404 and err_xr_led["code"] == "NOT_FOUND"
    _validate_response(spec, "Error", err_xr_led)

    s_bv0, p_bv0, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok, query={"beforeVersion": "0"})
    assert s_bv0 == 200 and p_bv0["events"] == [] and "nextBeforeVersion" not in p_bv0
    _validate_response(spec, "Events", p_bv0)

    s_bmax, p_bmax, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok, query={"beforeVersion": "2147483647"})
    assert s_bmax == 200
    _validate_response(spec, "Events", p_bmax)

    for bad_bv in ("2147483648", "-1"):
        s_bad_bv, err_bad_bv, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok, query={"beforeVersion": bad_bv})
        assert s_bad_bv == 400 and err_bad_bv["code"] == "BAD_REQUEST"
        _validate_response(spec, "Error", err_bad_bv)


@pytest.mark.contract
def test_design_v1_fixture_and_approve_movements(spec: dict) -> None:
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)

    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "c-dv1", "v1-dv1", "v2-dv1"
    s_create, created, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": round_id,
            "tokenHashes": {
                "coordinator": _sha256_hex(c_tok),
                "v1": _sha256_hex(v1_tok),
                "v2": _sha256_hex(v2_tok),
            },
            "initial": {"mode": "design_v1"},
        },
    )
    assert s_create == 201
    _validate_response(spec, "Created", created)

    s_snap, snap, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    assert s_snap == 200
    _validate_response(spec, "Snapshot", snap)
    assert snap["stock"] == {"received": 30, "available": 10, "reserved": 20, "inTransit": 0, "delivered": 0}
    assert [(s["site"], s["need"], s["minimum"]) for s in snap["sites"]] == [("A", 20, 5), ("B", 15, 15)]

    # Edit A to 8, preview, approve -> RELEASE 12 (available 22), RESERVE 15 (available 7)
    assert _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 1, "need": 8}, token=c_tok, idem_key=str(uuid.uuid4()))[0] == 200
    _, prop, _ = _invoke(handler, "POST", f"/rounds/{round_id}/proposals", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert _invoke(handler, "POST", f"/rounds/{round_id}/proposals/{prop['proposalId']}/approve", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))[0] == 200

    s_led, events, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok)
    assert s_led == 200
    _validate_response(spec, "Events", events)
    approve_evt = next(e for e in events["events"] if e["kind"] == "APPROVE")
    assert approve_evt["movements"] == [
        {"action": "RELEASE", "site": "A", "units": 12, "availableAfter": 22},
        {"action": "RESERVE", "site": "B", "units": 15, "availableAfter": 7},
    ]
    create_evt = next(e for e in events["events"] if e["kind"] == "CREATE")
    assert "movements" not in create_evt


@pytest.mark.contract
def test_design_v3_kits_fixture_and_resource_type_contract(spec: dict) -> None:
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)

    c_tok, v1_tok, v2_tok = "c-kits", "v1-kits", "v2-kits"
    token_hashes = {
        "coordinator": _sha256_hex(c_tok),
        "v1": _sha256_hex(v1_tok),
        "v2": _sha256_hex(v2_tok),
    }

    # Explicit resourceType: null must be rejected (422 INVALID_INPUT)
    s_null, err_null, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": str(uuid.uuid4()),
            "tokenHashes": token_hashes,
            "initial": {
                "mode": "custom",
                "received": 10,
                "sites": [{"site": "A", "need": 5, "minimum": 1, "priority": 1}],
                "resourceType": None,
            },
        },
    )
    assert s_null == 422 and err_null["code"] == "INVALID_INPUT"
    _validate_response(spec, "Error", err_null)

    # Custom omitting resourceType defaults to blankets / packSize 1
    r_def = str(uuid.uuid4())
    assert (
        _invoke(
            handler,
            "POST",
            "/rounds",
            {
                "roundId": r_def,
                "tokenHashes": token_hashes,
                "initial": {
                    "mode": "custom",
                    "received": 10,
                    "sites": [{"site": "A", "need": 5, "minimum": 1, "priority": 1}],
                },
            },
        )[0]
        == 201
    )
    _, snap_def, _ = _invoke(handler, "GET", f"/rounds/{r_def}", token=c_tok)
    _validate_response(spec, "Snapshot", snap_def)
    assert snap_def["resourceType"] == "blankets" and snap_def["packSize"] == 1

    # design_v3_kits: 40 kits, packSize=5, A OPEN 20, B needs 15, 20 available
    r_kits = str(uuid.uuid4())
    s_c, created, _ = _invoke(
        handler,
        "POST",
        "/rounds",
        {
            "roundId": r_kits,
            "tokenHashes": token_hashes,
            "initial": {"mode": "design_v3_kits"},
        },
    )
    assert s_c == 201
    _validate_response(spec, "Created", created)

    s_snap, snap, _ = _invoke(handler, "GET", f"/rounds/{r_kits}", token=c_tok)
    assert s_snap == 200
    _validate_response(spec, "Snapshot", snap)
    assert snap["resourceType"] == "hygiene_kits"
    assert snap["packSize"] == 5
    assert snap["stock"] == {"received": 40, "available": 20, "reserved": 20, "inTransit": 0, "delivered": 0}

    # Edit B to 16 (min 15, packSize 5) -> preview allocates 15, remaining 1, blocker PACK_SIZE_PREVENTS_ALLOCATION
    assert _invoke(handler, "PUT", f"/rounds/{r_kits}/needs/B", {"version": 1, "need": 16}, token=c_tok, idem_key=str(uuid.uuid4()))[0] == 200
    s_prop, prop, _ = _invoke(handler, "POST", f"/rounds/{r_kits}/proposals", {"version": 2}, token=c_tok, idem_key=str(uuid.uuid4()))
    assert s_prop == 200
    _validate_response(spec, "Proposal", prop)
    change_b = next(c for c in prop["changes"] if c["site"] == "B")
    assert change_b["after"] == 15 and change_b["remaining"] == 1
    assert change_b["blockers"] == ["PACK_SIZE_PREVENTS_ALLOCATION"]


@pytest.mark.contract
def test_acknowledge_load_contract_and_errors(spec: dict) -> None:
    now = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)
    repo = InMemoryRepository()
    handler = create_handler(repo=repo, now_fn=lambda: now)

    round_id = str(uuid.uuid4())
    c_tok, v1_tok, v2_tok = "c-ack", "v1-ack", "v2-ack"
    assert (
        _invoke(
            handler,
            "POST",
            "/rounds",
            {
                "roundId": round_id,
                "tokenHashes": {
                    "coordinator": _sha256_hex(c_tok),
                    "v1": _sha256_hex(v1_tok),
                    "v2": _sha256_hex(v2_tok),
                },
                "initial": {"mode": "design_v1"},
            },
        )[0]
        == 201
    )

    _, snap, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=v1_tok)
    load_a_id = snap["loads"][0]["loadId"]

    # Claim & pickup (no revised instruction yet -> 409 INVALID_STATE on acknowledge)
    assert _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/claim", {"revision": 1}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200
    assert _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/pickup", {"revision": 2}, token=v1_tok, idem_key=str(uuid.uuid4()))[0] == 200
    s_inv, err_inv, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 3}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert s_inv == 409 and err_inv["code"] == "INVALID_STATE"
    _validate_response(spec, "Error", err_inv)

    # Coordinator edits A need -> 12 (load rev 4, instructionRevision 4)
    assert _invoke(handler, "PUT", f"/rounds/{round_id}/needs/A", {"version": 3, "need": 12}, token=c_tok, idem_key=str(uuid.uuid4()))[0] == 200

    # Coordinator or wrong volunteer cannot acknowledge -> 403 FORBIDDEN
    for bad_tok in (c_tok, v2_tok):
        s_403, err_403, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 4}, token=bad_tok, idem_key=str(uuid.uuid4()))
        assert s_403 == 403 and err_403["code"] == "FORBIDDEN"
        _validate_response(spec, "Error", err_403)

    # Stale revision -> 409 STALE_INSTRUCTION
    s_stale, err_stale, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 3}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert s_stale == 409 and err_stale["code"] == "STALE_INSTRUCTION"
    _validate_response(spec, "Error", err_stale)

    # Valid acknowledge -> 200 ReceiptResponse, Snapshot & Ledger match OpenAPI
    ack_key = str(uuid.uuid4())
    s_ack, rec_ack, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 4}, token=v1_tok, idem_key=ack_key)
    assert s_ack == 200
    _validate_response(spec, "Receipt", rec_ack)

    # Same key with different revision -> 409 KEY_REUSED; unknown loadId or roundId -> 404 NOT_FOUND
    s_kr, err_kr, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 99}, token=v1_tok, idem_key=ack_key)
    assert s_kr == 409 and err_kr["code"] == "KEY_REUSED"
    s_nf1, err_nf1, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{uuid.uuid4()}/acknowledge", {"revision": 4}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert s_nf1 == 404 and err_nf1["code"] == "NOT_FOUND"
    s_nf2, err_nf2, _ = _invoke(handler, "POST", f"/rounds/{uuid.uuid4()}/loads/{load_a_id}/acknowledge", {"revision": 4}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert s_nf2 == 404 and err_nf2["code"] == "NOT_FOUND"

    # Fresh key on already acknowledged -> 409 ALREADY_ACKNOWLEDGED
    s_dup, err_dup, _ = _invoke(handler, "POST", f"/rounds/{round_id}/loads/{load_a_id}/acknowledge", {"revision": 4}, token=v1_tok, idem_key=str(uuid.uuid4()))
    assert s_dup == 409 and err_dup["code"] == "ALREADY_ACKNOWLEDGED"
    _validate_response(spec, "Error", err_dup)

    _, snap_after, _ = _invoke(handler, "GET", f"/rounds/{round_id}", token=c_tok)
    _validate_response(spec, "Snapshot", snap_after)
    ld = snap_after["loads"][0]
    assert ld["instructionRevision"] == 4
    assert ld["acknowledgedRevision"] == 4
    assert ld["acknowledgedBy"] == "v1"
    assert ld["acknowledgedAt"] == "2026-12-16T18:00:00.000Z"

    _, led, _ = _invoke(handler, "GET", f"/rounds/{round_id}/ledger", token=c_tok)
    _validate_response(spec, "Events", led)
    assert led["events"][0]["kind"] == "ACK_INSTRUCTION"
