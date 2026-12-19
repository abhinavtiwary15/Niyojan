"""AWS Lambda HTTP API v2 handler for Niyojan Night Round."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import ValidationError

from auth import authenticate_round_actor, extract_bearer_token, hash_token
from domain.fixture import ROUND_TTL_HOURS, initialize_round
from domain.invariants import (
    DomainError,
    InvariantViolation,
    RoundState,
    compute_stock,
)
from domain.transitions import (
    acknowledge_load,
    approve_proposal,
    claim_load,
    deliver_load,
    edit_need,
    pickup_load,
    preview_proposal,
    return_load,
)
from models import (
    ActionRequest,
    CreateRequest,
    CreatedResponse,
    EditRequest,
    ErrorResponse,
    EventModel,
    EventsResponse,
    InitialCustom,
    MovementModel,
    LoadModel,
    PolicyModel,
    PolicyWeights,
    ProposalChange,
    ProposalResponse,
    ReceiptResponse,
    SnapshotResponse,
    SnapshotSite,
    StockModel,
    VersionRequest,
    validate_site_code,
    validate_uuid4,
)
from org_handler import handle_org_route
from org_repository import DynamoDBOrgRepository, InMemoryOrgRepository, OrgRepository
from repository import (
    DynamoDBRepository,
    IdempotencyRecord,
    InMemoryRepository,
    RoundRepository,
    TransactionConflictError,
)

MAX_BODY_BYTES = 16 * 1024  # 16 KiB cap

logger = logging.getLogger("niyojan")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())

_ROUTE_PATTERNS = [
    ("POST", re.compile(r"^/v1/rounds$"), "create"),
    ("GET", re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)$"), "snapshot"),
    ("GET", re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/ledger$"), "ledger"),
    ("PUT", re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/needs/(?P<site>[^/]+)$"), "editNeed"),
    ("POST", re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/proposals$"), "preview"),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/proposals/(?P<proposalId>[^/]+)/approve$"),
        "approve",
    ),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/loads/(?P<loadId>[^/]+)/claim$"),
        "claim",
    ),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/loads/(?P<loadId>[^/]+)/pickup$"),
        "pickup",
    ),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/loads/(?P<loadId>[^/]+)/deliver$"),
        "deliver",
    ),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/loads/(?P<loadId>[^/]+)/return$"),
        "returnLoad",
    ),
    (
        "POST",
        re.compile(r"^/v1/rounds/(?P<roundId>[^/]+)/loads/(?P<loadId>[^/]+)/acknowledge$"),
        "acknowledge",
    ),
    ("GET", re.compile(r"^/v1/org/workspaces$"), "org_list_workspaces"),
    ("POST", re.compile(r"^/v1/org/workspaces$"), "org_create_workspace"),
    ("POST", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/invites$"), "org_create_invite"),
    ("POST", re.compile(r"^/v1/org/invites/accept$"), "org_accept_invite"),
    ("GET", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/members$"), "org_list_members"),
    ("PATCH", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/members/(?P<uid>[^/]+)$"), "org_update_member"),
    ("GET", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/locations$"), "org_list_locations"),
    ("POST", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/locations$"), "org_create_location"),
    ("GET", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/inventory$"), "org_list_inventory"),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/locations/(?P<locationId>[^/]+)/intake$"),
        "org_record_intake",
    ),
    ("GET", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/requests$"), "org_list_requests"),
    ("POST", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/requests$"), "org_create_request"),
    (
        "PUT",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/requests/(?P<requestId>[^/]+)$"),
        "org_update_request",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/requests/(?P<requestId>[^/]+)/close$"),
        "org_close_request",
    ),
    ("GET", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips$"), "org_list_trips"),
    ("POST", re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips$"), "org_create_trip"),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/cancel$"),
        "org_cancel_trip",
    ),
    (
        "GET",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/requests/(?P<requestId>[^/]+)/matches$"),
        "org_match_request",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/claim$"),
        "org_claim_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/pickup$"),
        "org_pickup_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/release-expired$"),
        "org_release_expired_claim",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/revise$"),
        "org_revise_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/acknowledge$"),
        "org_acknowledge_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/deliver$"),
        "org_deliver_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/receipt$"),
        "org_receipt_trip",
    ),
    (
        "POST",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/trips/(?P<tripId>[^/]+)/reconcile$"),
        "org_reconcile_trip",
    ),
    (
        "GET",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/exceptions$"),
        "org_list_exceptions",
    ),
    (
        "GET",
        re.compile(r"^/v1/org/workspaces/(?P<orgId>[^/]+)/handover-export$"),
        "org_handover_export",
    ),
]


def _default_now() -> datetime:
    return datetime.now(timezone.utc)


def _default_uuid() -> str:
    return str(uuid.uuid4())


def _canonical_fingerprint(method: str, path: str, body_dict: dict[str, Any]) -> str:
    payload = json.dumps(
        {"method": method, "path": path, "body": body_dict},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _normalize_path(event: dict[str, Any]) -> str:
    raw_path = event.get("rawPath") or event.get("requestContext", {}).get("http", {}).get("path", "")
    stage = event.get("requestContext", {}).get("stage")
    if stage and stage != "$default" and raw_path.startswith(f"/{stage}/"):
        raw_path = raw_path[len(stage) + 1 :]
    if len(raw_path) > 1 and raw_path.endswith("/"):
        raw_path = raw_path[:-1]
    return raw_path


def _security_headers(allowed_origin: str) -> dict[str, str]:
    return {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Access-Control-Allow-Origin": allowed_origin,
        "Access-Control-Allow-Methods": "GET, PUT, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Authorization, Content-Type, Idempotency-Key",
    }


def _json_response(
    status: int, body: dict[str, Any] | None, allowed_origin: str
) -> dict[str, Any]:
    headers = _security_headers(allowed_origin)
    if body is None:
        return {"statusCode": status, "headers": headers, "body": ""}
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(body, separators=(",", ":")),
    }


def _error_response(
    status: int, code: str, message: str, request_id: str, allowed_origin: str
) -> dict[str, Any]:
    err = ErrorResponse(code=code, message=message, requestId=request_id)
    return _json_response(status, err.model_dump(), allowed_origin)


def _parse_json_body(event: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
    raw_body = event.get("body")
    if raw_body is None or raw_body == "":
        raise DomainError(400, "BAD_REQUEST", "Request body is required.")

    if event.get("isBase64Encoded"):
        try:
            raw_bytes = base64.b64decode(raw_body, validate=True)
        except Exception as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid base64 body.") from exc
    else:
        raw_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else bytes(raw_body)

    if len(raw_bytes) > MAX_BODY_BYTES:
        raise DomainError(413, "TOO_LARGE", "Request body exceeds 16 KiB limit.")

    content_type = headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise DomainError(415, "JSON_REQUIRED", "Content-Type must be application/json.")

    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise DomainError(400, "BAD_REQUEST", "Malformed JSON body.") from exc

    if not isinstance(parsed, dict):
        raise DomainError(422, "INVALID_INPUT", "JSON body must be an object.")
    return parsed


def _require_idempotency_key(headers: dict[str, str]) -> str:
    key = headers.get("idempotency-key")
    if not key:
        raise DomainError(400, "MISSING_KEY", "Idempotency-Key header is required.")
    try:
        return validate_uuid4(key.strip())
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", "Idempotency-Key must be a valid UUID v4.") from exc


def _validate_uuid_param(value: str, name: str) -> str:
    try:
        return validate_uuid4(value)
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", f"Invalid {name} UUID.") from exc


def _snapshot_from_state(state: RoundState, actor: str) -> dict[str, Any]:
    stock = compute_stock(state)
    sites = [
        SnapshotSite(
            site=s.site,
            need=s.need,
            minimum=s.minimum,
            priority=s.priority,
            confirmedAt=s.confirmed_at,
            delivered=s.delivered,
        )
        for s in sorted(state.sites.values(), key=lambda x: x.site)
    ]
    loads = [
        LoadModel(
            loadId=ld.load_id,
            site=ld.site,
            status=ld.status,  # type: ignore[arg-type]
            owner=ld.owner,  # type: ignore[arg-type]
            revision=ld.revision,
            units=ld.units,
            toDeliver=ld.to_deliver,
            toReturn=ld.to_return,
            instructionRevision=ld.instruction_revision,
            acknowledgedRevision=ld.acknowledged_revision,
            acknowledgedBy=ld.acknowledged_by,  # type: ignore[arg-type]
            acknowledgedAt=ld.acknowledged_at,
        )
        for ld in sorted(state.loads.values(), key=lambda x: (x.site, x.load_id))
    ]
    snap = SnapshotResponse(
        roundId=state.round_id,
        actor=actor,  # type: ignore[arg-type]
        version=state.version,
        expiresAt=state.expires_at,
        simulated=True,
        stock=StockModel(**stock),
        sites=sites,
        loads=loads,
        policy=PolicyModel(
            capacity=state.policy.capacity,
            weights=PolicyWeights(**state.policy.weights),
        ),
        resourceType=state.resource_type,  # type: ignore[arg-type]
        packSize=state.pack_size,  # type: ignore[arg-type]
    )
    out = snap.model_dump(by_alias=True)
    for load_dict in out["loads"]:
        for opt_key in ("instructionRevision", "acknowledgedRevision", "acknowledgedBy", "acknowledgedAt"):
            if load_dict.get(opt_key) is None:
                load_dict.pop(opt_key, None)
    return out


def _proposal_to_response(plan: Any) -> dict[str, Any]:
    resp = ProposalResponse(
        proposalId=plan.proposal_id,
        baseVersion=plan.base_version,
        availableAfter=plan.available_after,
        changes=[
            ProposalChange(
                site=c.site,
                before=c.before,
                after=c.after,
                remaining=c.remaining,
                shortBy=c.short_by,
                reason=c.reason,  # type: ignore[arg-type]
                blockers=list(c.blockers),  # type: ignore[arg-type]
            )
            for c in plan.changes
        ],
    )
    return resp.model_dump()


def create_handler(
    repo: RoundRepository | None = None,
    now_fn: Callable[[], datetime] = _default_now,
    uuid_fn: Callable[[], str] = _default_uuid,
    creation_enabled: bool | None = None,
    allowed_origin: str | None = None,
    org_repo: OrgRepository | None = None,
    jwks_fetcher: Any = None,
) -> Callable[[dict[str, Any], Any], dict[str, Any]]:
    """Build an HTTP API v2 Lambda handler with injected dependencies."""
    ttl_hours = int(os.environ.get("TTL_HOURS", str(ROUND_TTL_HOURS)))
    if not 1 <= ttl_hours <= 168:
        raise ValueError("TTL_HOURS must be an integer between 1 and 168")

    fallback_org_repo = InMemoryOrgRepository()

    def handle(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
        start_ns = time.monotonic_ns()
        active_origin = (
            allowed_origin
            if allowed_origin is not None
            else os.environ.get("ALLOWED_ORIGIN", "http://localhost:5173")
        )
        active_creation = (
            creation_enabled
            if creation_enabled is not None
            else os.environ.get("CREATION_ENABLED", "true").lower() == "true"
        )
        active_repo = repo
        if active_repo is None:
            table_name = os.environ.get("TABLE_NAME")
            active_repo = (
                _get_default_dynamo_repo(table_name) if table_name else _get_default_memory_repo()
            )

        request_id = (
            event.get("requestContext", {}).get("requestId") or uuid_fn()
        )
        method = (
            event.get("requestContext", {}).get("http", {}).get("method", "").upper()
        )
        path = _normalize_path(event)
        headers = {
            k.lower(): v
            for k, v in (event.get("headers") or {}).items()
            if isinstance(k, str) and isinstance(v, str)
        }

        log_meta: dict[str, Any] = {
            "requestId": request_id,
            "route": f"{method} {path}",
        }

        def finish(status: int, body: dict[str, Any] | None, code: str = "OK") -> dict[str, Any]:
            duration_ms = round((time.monotonic_ns() - start_ns) / 1_000_000, 2)
            log_meta["status"] = status
            log_meta["code"] = code
            log_meta["durationMs"] = duration_ms
            logger.info(json.dumps(log_meta, separators=(",", ":")))
            return _json_response(status, body, active_origin)

        def finish_err(status: int, code: str, message: str) -> dict[str, Any]:
            duration_ms = round((time.monotonic_ns() - start_ns) / 1_000_000, 2)
            log_meta["status"] = status
            log_meta["code"] = code
            log_meta["durationMs"] = duration_ms
            logger.info(json.dumps(log_meta, separators=(",", ":")))
            return _error_response(status, code, message, request_id, active_origin)

        if method == "OPTIONS":
            return finish(204, None, "PREFLIGHT")

        matched_op: str | None = None
        path_params: dict[str, str] = {}
        for route_method, pattern, op_name in _ROUTE_PATTERNS:
            if method == route_method:
                m = pattern.match(path)
                if m:
                    matched_op = op_name
                    path_params = m.groupdict()
                    break

        if matched_op is None:
            return finish_err(404, "NOT_FOUND", "Route not found.")

        try:
            # --- Organization Edition routes (/v1/org/*) ---
            if matched_op.startswith("org_"):
                if org_repo is not None:
                    active_org_repo: OrgRepository = org_repo
                elif isinstance(active_repo, DynamoDBRepository):
                    active_org_repo = DynamoDBOrgRepository(
                        active_repo._table_name, active_repo._client
                    )
                else:
                    active_org_repo = fallback_org_repo
                return handle_org_route(
                    matched_op=matched_op,
                    method=method,
                    path=path,
                    path_params=path_params,
                    headers=headers,
                    event=event,
                    org_repo=active_org_repo,
                    now_fn=now_fn,
                    uuid_fn=uuid_fn,
                    parse_json_body=_parse_json_body,
                    require_idempotency_key=_require_idempotency_key,
                    finish=finish,
                    log_meta=log_meta,
                    jwks_fetcher=jwks_fetcher,
                )

            # --- Public creation endpoint ---
            if matched_op == "create":
                if not active_creation:
                    raise DomainError(
                        503,
                        "CREATION_PAUSED",
                        "New round creation is temporarily paused.",
                    )
                raw_dict = _parse_json_body(event, headers)
                try:
                    req = CreateRequest.model_validate(raw_dict)
                except ValidationError as exc:
                    raise DomainError(422, "INVALID_INPUT", "Invalid create payload.") from exc

                log_meta["roundId"] = req.roundId
                fp_payload = req.model_dump(by_alias=True)
                if isinstance(req.initial, InitialCustom):
                    if req.initial.policy is None:
                        fp_payload["initial"].pop("policy", None)
                    if req.initial.resourceType is None:
                        fp_payload["initial"].pop("resourceType", None)
                fp = _canonical_fingerprint(method, path, fp_payload)
                state, evt = initialize_round(req, fp, now_fn, uuid_fn, ttl_hours=ttl_hours)
                created, stored = active_repo.create_round(state, evt)
                if not created:
                    if stored.creation_fingerprint != fp:
                        raise DomainError(
                            409,
                            "ROUND_EXISTS",
                            "Round ID already exists with different parameters.",
                        )
                    resp = CreatedResponse(roundId=stored.round_id, expiresAt=stored.expires_at)
                    log_meta["version"] = stored.version
                    return finish(201, resp.model_dump(), "REPLAYED")

                resp = CreatedResponse(roundId=stored.round_id, expiresAt=stored.expires_at)
                log_meta["version"] = stored.version
                log_meta["eventId"] = evt.event_id
                return finish(201, resp.model_dump(), "CREATED")

            # --- All other routes require bearer auth & valid roundId ---
            round_id = _validate_uuid_param(path_params["roundId"], "roundId")
            log_meta["roundId"] = round_id

            token = extract_bearer_token(headers)
            token_digest = hash_token(token)

            allowed_actors = (
                ("coordinator", "v1", "v2")
                if matched_op == "snapshot"
                else ("coordinator",)
                if matched_op in ("ledger", "editNeed", "preview", "approve")
                else ("v1", "v2")
            )

            # --- Read routes ---
            if matched_op in ("snapshot", "ledger"):
                state = active_repo.get_state(round_id)
                actor = authenticate_round_actor(
                    state, token_digest, now_fn(), allowed_actors
                )
                assert state is not None
                log_meta["actor"] = actor
                log_meta["version"] = state.version

                if matched_op == "snapshot":
                    return finish(200, _snapshot_from_state(state, actor))

                query_params = event.get("queryStringParameters") or {}
                before_version: int | None = None
                if "beforeVersion" in query_params and query_params["beforeVersion"] not in (None, ""):
                    raw_bv = query_params["beforeVersion"]
                    try:
                        bv = int(raw_bv)
                        if str(bv) != str(raw_bv).strip() or bv < 0 or bv > 2147483647:
                            raise ValueError("out of range")
                        before_version = bv
                    except ValueError as exc:
                        raise DomainError(
                            400, "BAD_REQUEST", "Invalid beforeVersion query parameter."
                        ) from exc

                events, next_cursor = active_repo.list_events(
                    round_id, before_version, limit=25
                )
                ev_resp = EventsResponse(
                    events=[
                        EventModel(
                            eventId=e.event_id,
                            version=e.version,
                            at=e.at,
                            actor=e.actor,  # type: ignore[arg-type]
                            kind=e.kind,  # type: ignore[arg-type]
                            subject=e.subject,
                            details=e.details,
                            stock=StockModel(**e.stock),
                            movements=[MovementModel(**m) for m in e.movements] if e.movements is not None else None,
                        )
                        for e in events
                    ],
                    nextBeforeVersion=next_cursor,
                )
                return finish(200, ev_resp.model_dump(exclude_none=True))

            # --- Protected write routes ---
            idem_key = _require_idempotency_key(headers)
            raw_dict = _parse_json_body(event, headers)

            # Parse route-specific params & body before state read
            site_code = ""
            proposal_id = ""
            load_id = ""
            parsed_body: Any = None

            if matched_op == "editNeed":
                try:
                    site_code = validate_site_code(path_params["site"])
                except ValueError as exc:
                    raise DomainError(400, "BAD_REQUEST", "Invalid site code.") from exc
                try:
                    parsed_body = EditRequest.model_validate(raw_dict)
                except ValidationError as exc:
                    raise DomainError(422, "INVALID_INPUT", "Invalid edit payload.") from exc
            elif matched_op == "preview":
                try:
                    parsed_body = VersionRequest.model_validate(raw_dict)
                except ValidationError as exc:
                    raise DomainError(422, "INVALID_INPUT", "Invalid version payload.") from exc
            elif matched_op == "approve":
                proposal_id = _validate_uuid_param(path_params["proposalId"], "proposalId")
                try:
                    parsed_body = VersionRequest.model_validate(raw_dict)
                except ValidationError as exc:
                    raise DomainError(422, "INVALID_INPUT", "Invalid version payload.") from exc
            else:
                load_id = _validate_uuid_param(path_params["loadId"], "loadId")
                try:
                    parsed_body = ActionRequest.model_validate(raw_dict)
                except ValidationError as exc:
                    raise DomainError(422, "INVALID_INPUT", "Invalid action payload.") from exc

            state = active_repo.get_state(round_id)
            actor = authenticate_round_actor(
                state, token_digest, now_fn(), allowed_actors
            )
            assert state is not None
            log_meta["actor"] = actor

            fp = _canonical_fingerprint(method, path, parsed_body.model_dump())
            existing_req = active_repo.get_idempotency(round_id, actor, idem_key)
            if existing_req is not None:
                if existing_req.fingerprint != fp:
                    raise DomainError(
                        409,
                        "KEY_REUSED",
                        "Idempotency-Key was already used with a different request.",
                    )
                return finish(existing_req.status_code, existing_req.body, "REPLAYED")

            # Execute mutation with bounded conflict re-evaluation for unrelated load writes
            max_attempts = 3 if matched_op in ("claim", "pickup", "deliver", "returnLoad", "acknowledge") else 1
            for attempt in range(max_attempts):
                now_dt = now_fn()
                now_epoch = int(now_dt.timestamp())

                if matched_op == "preview":
                    proposal = preview_proposal(state, parsed_body.version, uuid_fn)
                    resp_body = _proposal_to_response(proposal)
                    req_rec = IdempotencyRecord(
                        round_id=round_id,
                        actor=actor,
                        key=idem_key,
                        fingerprint=fp,
                        status_code=200,
                        body=resp_body,
                        ttl_epoch=state.ttl_epoch,
                    )
                    try:
                        active_repo.save_proposal(
                            round_id, state.version, now_epoch, proposal, req_rec
                        )
                        log_meta["version"] = state.version
                        return finish(200, resp_body)
                    except TransactionConflictError:
                        pass
                else:
                    updated_plan = None
                    if matched_op == "editNeed":
                        new_state, evt = edit_need(
                            state, site_code, parsed_body.version, parsed_body.need, now_fn, uuid_fn
                        )
                    elif matched_op == "approve":
                        plan = active_repo.get_proposal(round_id, proposal_id)
                        new_state, updated_plan, evt = approve_proposal(
                            state, plan, parsed_body.version, now_fn, uuid_fn
                        )
                    elif matched_op == "claim":
                        new_state, evt = claim_load(
                            state, load_id, actor, parsed_body.revision, now_fn, uuid_fn
                        )
                    elif matched_op == "pickup":
                        new_state, evt = pickup_load(
                            state, load_id, actor, parsed_body.revision, now_fn, uuid_fn
                        )
                    elif matched_op == "deliver":
                        new_state, evt = deliver_load(
                            state, load_id, actor, parsed_body.revision, now_fn, uuid_fn
                        )
                    elif matched_op == "acknowledge":
                        new_state, evt = acknowledge_load(
                            state, load_id, actor, parsed_body.revision, now_fn, uuid_fn
                        )
                    else:  # returnLoad
                        new_state, evt = return_load(
                            state, load_id, actor, parsed_body.revision, now_fn, uuid_fn
                        )

                    receipt = ReceiptResponse(eventId=evt.event_id, version=evt.version)
                    resp_body = receipt.model_dump()
                    req_rec = IdempotencyRecord(
                        round_id=round_id,
                        actor=actor,
                        key=idem_key,
                        fingerprint=fp,
                        status_code=200,
                        body=resp_body,
                        ttl_epoch=new_state.ttl_epoch,
                    )
                    try:
                        active_repo.commit_transition(
                            expected_version=state.version,
                            now_epoch=now_epoch,
                            new_state=new_state,
                            event=evt,
                            req_record=req_rec,
                            updated_plan=updated_plan,
                        )
                        log_meta["version"] = evt.version
                        log_meta["eventId"] = evt.event_id
                        return finish(200, resp_body)
                    except TransactionConflictError:
                        pass

                # Conflict occurred: check idempotency replay first, then re-read state
                replay = active_repo.get_idempotency(round_id, actor, idem_key)
                if replay is not None:
                    if replay.fingerprint != fp:
                        raise DomainError(
                            409,
                            "KEY_REUSED",
                            "Idempotency-Key was already used with a different request.",
                        )
                    return finish(replay.status_code, replay.body, "REPLAYED")

                state = active_repo.get_state(round_id)
                actor = authenticate_round_actor(
                    state, token_digest, now_fn(), allowed_actors
                )
                assert state is not None

                # For non-load mutations, re-running domain logic will raise the exact
                # STALE_ROUND / STALE_PROPOSAL / ALREADY_APPROVED error on the next loop,
                # or if we're out of attempts, raise BUSY.
                if attempt == max_attempts - 1:
                    if matched_op == "editNeed":
                        edit_need(state, site_code, parsed_body.version, parsed_body.need, now_fn, uuid_fn)
                    elif matched_op == "preview":
                        preview_proposal(state, parsed_body.version, uuid_fn)
                    elif matched_op == "approve":
                        plan = active_repo.get_proposal(round_id, proposal_id)
                        approve_proposal(state, plan, parsed_body.version, now_fn, uuid_fn)
                    elif matched_op == "claim":
                        claim_load(state, load_id, actor, parsed_body.revision, now_fn, uuid_fn)
                    elif matched_op == "pickup":
                        pickup_load(state, load_id, actor, parsed_body.revision, now_fn, uuid_fn)
                    elif matched_op == "deliver":
                        deliver_load(state, load_id, actor, parsed_body.revision, now_fn, uuid_fn)
                    else:
                        return_load(state, load_id, actor, parsed_body.revision, now_fn, uuid_fn)
                    raise DomainError(
                        503,
                        "BUSY",
                        "Concurrent update conflict. Please retry with the same key.",
                    )

        except DomainError as exc:
            return finish_err(exc.status, exc.code, exc.message)
        except InvariantViolation:
            logger.error(
                json.dumps(
                    {
                        "requestId": request_id,
                        "route": f"{method} {path}",
                        "code": "INTERNAL_INVARIANT",
                    },
                    separators=(",", ":"),
                )
            )
            return finish_err(500, "INTERNAL", "Internal state invariant error.")
        except Exception:
            logger.exception(
                json.dumps(
                    {
                        "requestId": request_id,
                        "route": f"{method} {path}",
                        "code": "INTERNAL_ERROR",
                    },
                    separators=(",", ":"),
                )
            )
            return finish_err(500, "INTERNAL", "Internal server error.")

    return handle


_DEFAULT_MEMORY_REPO: InMemoryRepository | None = None
_DEFAULT_DYNAMO_REPOS: dict[str, DynamoDBRepository] = {}
_DEFAULT_HANDLER: Callable[[dict[str, Any], Any], dict[str, Any]] | None = None


def _get_default_memory_repo() -> InMemoryRepository:
    global _DEFAULT_MEMORY_REPO
    if _DEFAULT_MEMORY_REPO is None:
        _DEFAULT_MEMORY_REPO = InMemoryRepository()
    return _DEFAULT_MEMORY_REPO


def _get_default_dynamo_repo(table_name: str) -> DynamoDBRepository:
    repo = _DEFAULT_DYNAMO_REPOS.get(table_name)
    if repo is None:
        repo = DynamoDBRepository(table_name)
        _DEFAULT_DYNAMO_REPOS[table_name] = repo
    return repo


def lambda_handler(event: dict[str, Any], context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint for HTTP API v2."""
    global _DEFAULT_HANDLER
    if _DEFAULT_HANDLER is None:
        _DEFAULT_HANDLER = create_handler()
    return _DEFAULT_HANDLER(event, context)


lambda_handler = create_handler()
