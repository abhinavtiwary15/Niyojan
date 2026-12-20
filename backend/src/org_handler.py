"""HTTP route handler for /v1/org/* organization identity, workspaces, and invites."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from typing import Any, Callable

from pydantic import ValidationError

from auth import extract_bearer_token
from domain.fixture import format_utc_ms
from domain.invariants import DomainError
from models import (
    AcceptOrgInviteRequest,
    CreateOrgInviteRequest,
    CreateOrgWorkspaceRequest,
    UpdateOrgMemberRequest,
    validate_uuid4,
)
from org_auth import authenticate_org_bearer
from org_dispatch_handler import handle_org_dispatch_route
from org_ops_handler import handle_org_ops_route
from org_receipt_handler import handle_org_receipt_route
from org_repository import (
    OrgIdempotencyRecord,
    OrgInviteRecord,
    OrgMemberRecord,
    OrgRepository,
    OrgWorkspaceRecord,
)
from repository import TransactionConflictError

INVITE_TTL_HOURS = 72
IDEMPOTENCY_TTL_SECONDS = 86400


def _hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _canonical_org_fp(method: str, path: str, body_dict: dict[str, Any]) -> str:
    payload = json.dumps(
        {"method": method, "path": path, "body": body_dict},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _require_active_member(
    org_repo: OrgRepository, org_id: str, uid: str
) -> tuple[OrgWorkspaceRecord, OrgMemberRecord]:
    ws = org_repo.get_workspace(org_id)
    if ws is None:
        raise DomainError(404, "NOT_FOUND", "Organization workspace not found.")
    mem = org_repo.get_member(org_id, uid)
    if mem is None or mem.status != "ACTIVE":
        raise DomainError(403, "FORBIDDEN", "Active organization membership is required.")
    return ws, mem


def handle_org_route(
    *,
    matched_op: str,
    method: str,
    path: str,
    path_params: dict[str, str],
    headers: dict[str, str],
    event: dict[str, Any],
    org_repo: OrgRepository,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
    parse_json_body: Callable[[dict[str, Any], dict[str, str]], dict[str, Any]],
    require_idempotency_key: Callable[[dict[str, str]], str],
    finish: Callable[[int, dict[str, Any] | None, str], dict[str, Any]],
    log_meta: dict[str, Any],
    jwks_fetcher: Any = None,
) -> dict[str, Any]:
    now_dt = now_fn().astimezone(timezone.utc)
    now_epoch = int(now_dt.timestamp())
    now_iso = format_utc_ms(now_dt)

    token = extract_bearer_token(headers)
    identity = authenticate_org_bearer(token, now_epoch, jwks_fetcher=jwks_fetcher)
    log_meta["actor"] = identity.uid

    # --- Read routes ---
    if matched_op in (
        "org_list_locations",
        "org_list_inventory",
        "org_list_requests",
        "org_list_trips",
    ):
        ops_resp = handle_org_ops_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            event=event,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict={},
            idem_key="",
            finish=finish,
            log_meta=log_meta,
        )
        if ops_resp is not None:
            return ops_resp

    if matched_op == "org_match_request":
        disp_resp = handle_org_dispatch_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            event=event,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict={},
            idem_key="",
            finish=finish,
            log_meta=log_meta,
        )
        if disp_resp is not None:
            return disp_resp

    if matched_op in ("org_list_exceptions", "org_handover_export"):
        rcpt_resp = handle_org_receipt_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict={},
            idem_key="",
            finish=finish,
            log_meta=log_meta,
        )
        if rcpt_resp is not None:
            return rcpt_resp

    if matched_op == "org_list_workspaces":
        workspaces = org_repo.list_user_workspaces(identity.uid)
        return finish(200, {"workspaces": workspaces}, "OK")

    if matched_op == "org_list_members":
        try:
            org_id = validate_uuid4(path_params["orgId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid orgId parameter.") from exc
        log_meta["roundId"] = org_id
        _require_active_member(org_repo, org_id, identity.uid)
        members = [m.to_dict() for m in org_repo.list_members(org_id)]
        return finish(200, {"members": members}, "OK")

    # --- Idempotent write routes ---
    idem_key = require_idempotency_key(headers)
    raw_dict = parse_json_body(event, headers)

    if matched_op in (
        "org_create_location",
        "org_record_intake",
        "org_create_request",
        "org_update_request",
        "org_close_request",
        "org_create_trip",
        "org_cancel_trip",
    ):
        ops_resp = handle_org_ops_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            event=event,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict=raw_dict,
            idem_key=idem_key,
            finish=finish,
            log_meta=log_meta,
        )
        if ops_resp is not None:
            return ops_resp

    if matched_op in (
        "org_claim_trip",
        "org_pickup_trip",
        "org_release_expired_claim",
        "org_revise_trip",
        "org_acknowledge_trip",
    ):
        disp_resp = handle_org_dispatch_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            event=event,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict=raw_dict,
            idem_key=idem_key,
            finish=finish,
            log_meta=log_meta,
        )
        if disp_resp is not None:
            return disp_resp

    if matched_op in ("org_deliver_trip", "org_receipt_trip", "org_reconcile_trip"):
        rcpt_resp = handle_org_receipt_route(
            matched_op=matched_op,
            method=method,
            path=path,
            path_params=path_params,
            identity=identity,
            org_repo=org_repo,
            now_dt=now_dt,
            now_epoch=now_epoch,
            now_iso=now_iso,
            uuid_fn=uuid_fn,
            raw_dict=raw_dict,
            idem_key=idem_key,
            finish=finish,
            log_meta=log_meta,
        )
        if rcpt_resp is not None:
            return rcpt_resp

    if matched_op == "org_create_workspace":
        try:
            req = CreateOrgWorkspaceRequest.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid workspace payload.") from exc
        scope_pk = "ORGGLOBAL"
        fp = _canonical_org_fp(method, path, req.model_dump())
        existing = org_repo.get_idempotency(scope_pk, identity.uid, matched_op, idem_key)
        if existing is not None:
            if existing.fingerprint != fp:
                raise DomainError(409, "KEY_REUSED", "Idempotency-Key was already used with a different request.")
            return finish(existing.status_code, existing.body, "REPLAYED")

        org_id = uuid_fn()
        ws = OrgWorkspaceRecord(
            org_id=org_id,
            name=req.name.strip(),
            created_at=now_iso,
            created_by=identity.uid,
        )
        mem = OrgMemberRecord(
            org_id=org_id,
            uid=identity.uid,
            email=identity.email,
            role="organizer",
            status="ACTIVE",
            location_ids=[],
            shelter_id=None,
            updated_at=now_iso,
        )
        resp_body = {"workspace": ws.to_dict(), "member": mem.to_dict()}
        rec = OrgIdempotencyRecord(
            scope_pk=scope_pk,
            uid=identity.uid,
            op=matched_op,
            key=idem_key,
            fingerprint=fp,
            status_code=201,
            body=resp_body,
            ttl_epoch=now_epoch + IDEMPOTENCY_TTL_SECONDS,
        )
        try:
            org_repo.create_workspace(ws, mem, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent workspace creation conflict.") from exc
        log_meta["roundId"] = org_id
        return finish(201, resp_body, "CREATED")

    if matched_op == "org_create_invite":
        try:
            org_id = validate_uuid4(path_params["orgId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid orgId parameter.") from exc
        try:
            req_inv = CreateOrgInviteRequest.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid invite payload.") from exc

        log_meta["roundId"] = org_id
        ws, actor_mem = _require_active_member(org_repo, org_id, identity.uid)
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can create invites.")
        if actor_mem.role == "coordinator" and req_inv.role == "organizer":
            raise DomainError(403, "FORBIDDEN", "Coordinators cannot invite organizers.")

        scope_pk = f"ORG#{org_id}"
        fp = _canonical_org_fp(method, path, req_inv.model_dump())
        existing = org_repo.get_idempotency(scope_pk, identity.uid, matched_op, idem_key)
        if existing is not None:
            if existing.fingerprint != fp:
                raise DomainError(409, "KEY_REUSED", "Idempotency-Key was already used with a different request.")
            return finish(existing.status_code, existing.body, "REPLAYED")

        raw_invite_token = secrets.token_urlsafe(32)
        invite_id = uuid_fn()
        exp_dt = now_dt + timedelta(hours=INVITE_TTL_HOURS)
        ttl_epoch = int(exp_dt.timestamp())
        invite = OrgInviteRecord(
            invite_id=invite_id,
            org_id=org_id,
            org_name=ws.name,
            email=req_inv.email,
            role=req_inv.role,
            location_ids=list(req_inv.locationIds),
            shelter_id=req_inv.shelterId,
            token_hash=_hash_invite_token(raw_invite_token),
            expires_at=format_utc_ms(exp_dt),
            ttl_epoch=ttl_epoch,
            created_by=identity.uid,
            created_at=now_iso,
        )
        inv_public = {
            "inviteId": invite.invite_id,
            "orgId": invite.org_id,
            "email": invite.email,
            "role": invite.role,
            "locationIds": invite.location_ids,
            "expiresAt": invite.expires_at,
            "createdBy": invite.created_by,
            "createdAt": invite.created_at,
        }
        if invite.shelter_id is not None:
            inv_public["shelterId"] = invite.shelter_id
        resp_body = {"invite": inv_public, "inviteToken": raw_invite_token}
        rec = OrgIdempotencyRecord(
            scope_pk=scope_pk,
            uid=identity.uid,
            op=matched_op,
            key=idem_key,
            fingerprint=fp,
            status_code=201,
            body=resp_body,
            ttl_epoch=now_epoch + IDEMPOTENCY_TTL_SECONDS,
        )
        try:
            org_repo.create_invite(identity.uid, invite, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent invite conflict.") from exc
        return finish(201, resp_body, "CREATED")

    if matched_op == "org_accept_invite":
        try:
            req_acc = AcceptOrgInviteRequest.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid invite acceptance payload.") from exc

        token_hash = _hash_invite_token(req_acc.inviteToken)
        scope_pk = f"INVTOK#{token_hash}"
        fp = _canonical_org_fp(method, path, req_acc.model_dump())
        existing = org_repo.get_idempotency(scope_pk, identity.uid, matched_op, idem_key)
        if existing is not None:
            if existing.fingerprint != fp:
                raise DomainError(409, "KEY_REUSED", "Idempotency-Key was already used with a different request.")
            return finish(existing.status_code, existing.body, "REPLAYED")

        invite = org_repo.get_invite_by_token_hash(token_hash)
        if invite is None:
            raise DomainError(404, "NOT_FOUND", "Invite not found.")
        if invite.ttl_epoch <= now_epoch:
            raise DomainError(410, "EXPIRED", "This invite has expired.")
        if invite.used_at is not None:
            raise DomainError(409, "INVITE_USED", "This invite has already been used.")
        if invite.email != identity.email:
            raise DomainError(403, "FORBIDDEN", "This invite is bound to a different email address.")

        ws = org_repo.get_workspace(invite.org_id)
        if ws is None:
            raise DomainError(404, "NOT_FOUND", "Organization workspace not found.")

        mem = OrgMemberRecord(
            org_id=invite.org_id,
            uid=identity.uid,
            email=identity.email,
            role=invite.role,
            status="ACTIVE",
            location_ids=list(invite.location_ids),
            shelter_id=invite.shelter_id,
            updated_at=now_iso,
        )
        resp_body = {"workspace": ws.to_dict(), "member": mem.to_dict()}
        rec = OrgIdempotencyRecord(
            scope_pk=scope_pk,
            uid=identity.uid,
            op=matched_op,
            key=idem_key,
            fingerprint=fp,
            status_code=200,
            body=resp_body,
            ttl_epoch=now_epoch + IDEMPOTENCY_TTL_SECONDS,
        )
        try:
            org_repo.accept_invite(invite, mem, now_epoch, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "INVITE_USED", "This invite could not be accepted.") from exc
        log_meta["roundId"] = invite.org_id
        return finish(200, resp_body, "OK")

    # org_update_member
    try:
        org_id = validate_uuid4(path_params["orgId"])
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", "Invalid orgId parameter.") from exc
    target_uid = path_params.get("uid", "").strip()
    if not target_uid or len(target_uid) > 128:
        raise DomainError(400, "BAD_REQUEST", "Invalid member uid parameter.")
    try:
        req_upd = UpdateOrgMemberRequest.model_validate(raw_dict)
    except ValidationError as exc:
        raise DomainError(422, "INVALID_INPUT", "Invalid member update payload.") from exc

    log_meta["roundId"] = org_id
    _, actor_mem = _require_active_member(org_repo, org_id, identity.uid)
    if actor_mem.role not in ("organizer", "coordinator"):
        raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can update members.")

    scope_pk = f"ORG#{org_id}"
    fp = _canonical_org_fp(method, path, {"uid": target_uid, **req_upd.model_dump(exclude_unset=True)})
    existing = org_repo.get_idempotency(scope_pk, identity.uid, matched_op, idem_key)
    if existing is not None:
        if existing.fingerprint != fp:
            raise DomainError(409, "KEY_REUSED", "Idempotency-Key was already used with a different request.")
        return finish(existing.status_code, existing.body, "REPLAYED")

    target_mem = org_repo.get_member(org_id, target_uid)
    if target_mem is None:
        raise DomainError(404, "NOT_FOUND", "Organization member not found.")

    if actor_mem.role == "coordinator":
        if target_mem.role == "organizer" or req_upd.role == "organizer":
            raise DomainError(403, "FORBIDDEN", "Coordinators cannot modify or assign organizer roles.")

    new_role = req_upd.role if req_upd.role is not None else target_mem.role
    new_status = req_upd.status if req_upd.status is not None else target_mem.status
    new_locs = list(req_upd.locationIds) if req_upd.locationIds is not None else list(target_mem.location_ids)
    new_shelter = req_upd.shelterId if "shelterId" in req_upd.model_fields_set else target_mem.shelter_id

    remaining_organizer_uid = None
    if target_mem.role == "organizer" and target_mem.status == "ACTIVE" and (
        new_role != "organizer" or new_status != "ACTIVE"
    ):
        remaining_organizer_uid = next(
            (
                member.uid
                for member in org_repo.list_members(org_id)
                if member.uid != target_uid and member.role == "organizer" and member.status == "ACTIVE"
            ),
            None,
        )
        if remaining_organizer_uid is None:
            raise DomainError(409, "LAST_ORGANIZER", "Cannot remove or demote the last active organizer.")

    updated_mem = OrgMemberRecord(
        org_id=org_id,
        uid=target_uid,
        email=target_mem.email,
        role=new_role,
        status=new_status,
        location_ids=new_locs,
        shelter_id=new_shelter,
        updated_at=now_iso,
    )
    resp_body = {"member": updated_mem.to_dict()}
    rec = OrgIdempotencyRecord(
        scope_pk=scope_pk,
        uid=identity.uid,
        op=matched_op,
        key=idem_key,
        fingerprint=fp,
        status_code=200,
        body=resp_body,
        ttl_epoch=now_epoch + IDEMPOTENCY_TTL_SECONDS,
    )
    try:
        org_repo.update_member(
            identity.uid,
            updated_mem,
            rec,
            expected_member=target_mem,
            remaining_organizer_uid=remaining_organizer_uid,
        )
    except TransactionConflictError as exc:
        raise DomainError(409, "CONFLICT", "Concurrent member update conflict.") from exc
    return finish(200, resp_body, "OK")
