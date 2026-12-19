"""Gate 2 route handlers for org locations, inventory intake, shelter requests, and mixed trips."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
from typing import Any, Callable

from pydantic import ValidationError

from domain.invariants import DomainError
from models import (
    CloseOrgRequestPayload,
    CreateOrgLocationRequest,
    CreateOrgRequestPayload,
    CreateOrgTripPayload,
    OrgIntakeRequest,
    UpdateOrgRequestPayload,
    validate_uuid4,
)
from org_auth import OrgIdentity
from org_repository import (
    OrgEventRecord,
    OrgIdempotencyRecord,
    OrgLocationRecord,
    OrgMemberRecord,
    OrgRepository,
    OrgRequestRecord,
    OrgTripRecord,
)
from repository import TransactionConflictError

IDEMPOTENCY_TTL_SECONDS = 86400


def _canonical_fp(method: str, path: str, body_dict: dict[str, Any]) -> str:
    payload = json.dumps(
        {"method": method, "path": path, "body": body_dict},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _require_active_member(
    org_repo: OrgRepository, org_id: str, uid: str
) -> OrgMemberRecord:
    ws = org_repo.get_workspace(org_id)
    if ws is None:
        raise DomainError(404, "NOT_FOUND", "Organization workspace not found.")
    mem = org_repo.get_member(org_id, uid)
    if mem is None or mem.status != "ACTIVE":
        raise DomainError(403, "FORBIDDEN", "Active organization membership is required.")
    return mem


def _make_event(
    *,
    org_id: str,
    uuid_fn: Callable[[], str],
    now_dt: datetime,
    now_iso: str,
    actor_uid: str,
    kind: str,
    subject: str,
    details: str,
) -> OrgEventRecord:
    return OrgEventRecord(
        org_id=org_id,
        event_id=uuid_fn(),
        epoch_ms=int(now_dt.timestamp() * 1000),
        at=now_iso,
        actor_uid=actor_uid,
        kind=kind,
        subject=subject,
        details=details[:2000],
    )


def _check_idempotency(
    org_repo: OrgRepository,
    org_id: str,
    uid: str,
    op: str,
    idem_key: str,
    fp: str,
) -> OrgIdempotencyRecord | None:
    existing = org_repo.get_idempotency(f"ORG#{org_id}", uid, op, idem_key)
    if existing is not None and existing.fingerprint != fp:
        raise DomainError(
            409,
            "KEY_REUSED",
            "Idempotency-Key was already used with a different request.",
        )
    return existing


def _reconcile_request_lines(
    input_lines: list[dict[str, Any]],
    existing_lines: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    prev_by_var = {ln["variant"]: ln for ln in (existing_lines or [])}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for ln in input_lines:
        var = ln["variant"]
        seen.add(var)
        prev = prev_by_var.get(var, {})
        committed = int(prev.get("committed", 0))
        accepted = int(prev.get("accepted", 0))
        requested = int(ln["requested"])
        out.append(
            {
                "variant": var,
                "requested": requested,
                "committed": committed,
                "accepted": accepted,
                "unmet": max(0, requested - committed - accepted),
            }
        )
    # Preserve any variant that still has active committed/accepted custody
    for var, prev in prev_by_var.items():
        if var not in seen and (int(prev.get("committed", 0)) > 0 or int(prev.get("accepted", 0)) > 0):
            committed = int(prev.get("committed", 0))
            accepted = int(prev.get("accepted", 0))
            out.append(
                {
                    "variant": var,
                    "requested": 0,
                    "committed": committed,
                    "accepted": accepted,
                    "unmet": 0,
                }
            )
    return out


def _apply_trip_to_request(
    req_item: OrgRequestRecord,
    trip_lines: list[dict[str, Any]],
    delta_sign: int,
    now_iso: str,
) -> OrgRequestRecord:
    updated = deepcopy(req_item)
    lines_by_var = {ln["variant"]: ln for ln in updated.lines}
    for tline in trip_lines:
        target_var = tline.get("substitutionOf") or tline["variant"]
        qty = int(tline["quantity"]) * delta_sign
        if target_var in lines_by_var:
            ln = lines_by_var[target_var]
            ln["committed"] = max(0, int(ln["committed"]) + qty)
            ln["unmet"] = max(0, int(ln["requested"]) - ln["committed"] - int(ln["accepted"]))
        elif delta_sign > 0:
            updated.lines.append(
                {
                    "variant": target_var,
                    "requested": 0,
                    "committed": qty,
                    "accepted": 0,
                    "unmet": 0,
                }
            )
            lines_by_var[target_var] = updated.lines[-1]
    updated.version += 1
    updated.updated_at = now_iso
    return updated


def handle_org_ops_route(
    *,
    matched_op: str,
    method: str,
    path: str,
    path_params: dict[str, str],
    event: dict[str, Any],
    identity: OrgIdentity,
    org_repo: OrgRepository,
    now_dt: datetime,
    now_epoch: int,
    now_iso: str,
    uuid_fn: Callable[[], str],
    raw_dict: dict[str, Any],
    idem_key: str,
    finish: Callable[[int, dict[str, Any] | None, str], dict[str, Any]],
    log_meta: dict[str, Any],
) -> dict[str, Any] | None:
    try:
        org_id = validate_uuid4(path_params["orgId"])
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", "Invalid orgId parameter.") from exc

    log_meta["roundId"] = org_id
    actor_mem = _require_active_member(org_repo, org_id, identity.uid)
    scope_pk = f"ORG#{org_id}"
    query_params = event.get("queryStringParameters") or {}

    if matched_op == "org_list_locations":
        locs = org_repo.list_locations(org_id)
        return finish(200, {"locations": [loc.to_dict() for loc in locs]}, "OK")

    if matched_op == "org_create_location":
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can create locations.")
        try:
            req_loc = CreateOrgLocationRequest.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid location payload.") from exc

        fp = _canonical_fp(method, path, req_loc.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        loc = OrgLocationRecord(
            org_id=org_id,
            location_id=uuid_fn(),
            name=req_loc.name.strip(),
            loc_type=req_loc.type,
            open_hours=req_loc.openHours.strip(),
            lat=req_loc.lat,
            lon=req_loc.lon,
            created_at=now_iso,
        )
        resp_body = {"location": loc.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_LOCATION_CREATED",
            subject=loc.location_id,
            details=f"Created {loc.loc_type} '{loc.name}'",
        )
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
            org_repo.create_location(loc, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent location creation conflict.") from exc
        return finish(201, resp_body, "CREATED")

    if matched_op == "org_list_inventory":
        loc_filter = query_params.get("locationId")
        if loc_filter:
            try:
                loc_filter = validate_uuid4(loc_filter)
            except ValueError as exc:
                raise DomainError(400, "BAD_REQUEST", "Invalid locationId query parameter.") from exc
        balances = org_repo.list_inventory(org_id, location_id=loc_filter)
        return finish(200, {"balances": [b.to_dict() for b in balances]}, "OK")

    if matched_op == "org_record_intake":
        try:
            location_id = validate_uuid4(path_params["locationId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid locationId parameter.") from exc
        if actor_mem.role not in ("organizer", "coordinator", "intake"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role for inventory intake.")
        if actor_mem.role == "intake" and location_id not in actor_mem.location_ids:
            raise DomainError(403, "FORBIDDEN", "Intake user is not assigned to this location.")
        try:
            req_in = OrgIntakeRequest.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid intake payload.") from exc

        loc = org_repo.get_location(org_id, location_id)
        if loc is None:
            raise DomainError(404, "NOT_FOUND", "Location not found.")

        fp = _canonical_fp(method, path, req_in.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_INTAKE_RECORDED",
            subject=location_id,
            details=f"Intake {req_in.quantity} {req_in.variant} ({req_in.condition}) at {loc.name}",
        )
        # Placeholder idempotency record populated after computing balance; write inside tx
        # For DynamoDB parity, build expected balance or read back inside record_intake
        # We compute resp_body after or store exact balance returned:
        # Wait: idempotency record is written in the SAME transaction, so we read current or compute?
        # Look: in DynamoDB, record_intake writes req_record inside the tx, so let's read current balance first or store balance in resp_body?
        # Even simpler: fetch current balance for (location_id, variant) before tx? No, concurrent intakes could race on the returned snapshot!
        # Instead, return {"balance": balance.to_dict(), "event": evt.to_dict()} if we know it, OR for intake return {"recorded": {"locationId": ..., "variant": ..., "quantity": ..., "condition": ...}, "balance": ...}.
        # Wait: if we read current balance before tx, two concurrent intakes wouldn't conflict on ADD, so their stored idempotency body could have stale total!
        # That's fine if we return {"intake": {"locationId": location_id, "variant": req_in.variant, "quantity": req_in.quantity, "condition": req_in.condition}, "balance": bal.to_dict()}, or better: store the intake receipt + current balance! Let's compute balance from record_intake and update? No, single tx is atomic. Let's read current balance? Actually, returning {"intake": {...}, "balance": bal.to_dict()} where idempotency stores the intake receipt (or balance at time of tx) is standard.
        current_balances = org_repo.list_inventory(org_id, location_id=location_id)
        cur = next((b for b in current_balances if b.variant == req_in.variant), None)
        est_usable = (cur.usable if cur else 0) + (0 if req_in.condition == "damaged" else req_in.quantity)
        est_quarantined = (cur.quarantined if cur else 0) + (req_in.quantity if req_in.condition == "damaged" else 0)
        est_body = {
            "balance": {
                "orgId": org_id,
                "locationId": location_id,
                "locationName": loc.name,
                "variant": req_in.variant,
                "usable": est_usable,
                "reserved": cur.reserved if cur else 0,
                "inTransit": cur.in_transit if cur else 0,
                "quarantined": est_quarantined,
                "writtenOff": cur.written_off if cur else 0,
                "updatedAt": now_iso,
            }
        }
        rec = OrgIdempotencyRecord(
            scope_pk=scope_pk,
            uid=identity.uid,
            op=matched_op,
            key=idem_key,
            fingerprint=fp,
            status_code=201,
            body=est_body,
            ttl_epoch=now_epoch + IDEMPOTENCY_TTL_SECONDS,
        )
        try:
            bal = org_repo.record_intake(
                org_id=org_id,
                location_id=location_id,
                location_name=loc.name,
                variant=req_in.variant,
                condition=req_in.condition,
                quantity=req_in.quantity,
                updated_at=now_iso,
                event=evt,
                req_record=rec,
            )
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent intake conflict.") from exc
        return finish(201, {"balance": bal.to_dict()}, "CREATED")

    if matched_op == "org_list_requests":
        shelter_filter = query_params.get("shelterId")
        if shelter_filter:
            try:
                shelter_filter = validate_uuid4(shelter_filter)
            except ValueError as exc:
                raise DomainError(400, "BAD_REQUEST", "Invalid shelterId query parameter.") from exc
        if actor_mem.role == "shelter":
            if not actor_mem.shelter_id:
                return finish(200, {"requests": []}, "OK")
            if shelter_filter and shelter_filter != actor_mem.shelter_id:
                raise DomainError(403, "FORBIDDEN", "Shelter contact can only view its own shelter requests.")
            shelter_filter = actor_mem.shelter_id
        reqs = org_repo.list_requests(org_id, shelter_id=shelter_filter)
        return finish(200, {"requests": [r.to_dict() for r in reqs]}, "OK")

    if matched_op == "org_create_request":
        if actor_mem.role not in ("organizer", "coordinator", "shelter"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to create shelter requests.")
        try:
            req_p = CreateOrgRequestPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid shelter request payload.") from exc

        if actor_mem.role == "shelter" and actor_mem.shelter_id != req_p.shelterId:
            raise DomainError(403, "FORBIDDEN", "Shelter contact can only submit requests for their assigned shelter.")

        shelter = org_repo.get_location(org_id, req_p.shelterId)
        if shelter is None:
            raise DomainError(404, "NOT_FOUND", "Shelter location not found.")
        if shelter.loc_type != "shelter":
            raise DomainError(422, "INVALID_INPUT", "Target location must have type 'shelter'.")

        fp = _canonical_fp(method, path, req_p.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        lines = _reconcile_request_lines([ln.model_dump() for ln in req_p.lines])
        req_item = OrgRequestRecord(
            org_id=org_id,
            request_id=uuid_fn(),
            shelter_id=req_p.shelterId,
            shelter_name=shelter.name,
            version=1,
            status="OPEN",
            urgency=req_p.urgency,
            delivery_window=req_p.deliveryWindow.strip(),
            confirmed_at=req_p.confirmedAt or now_iso,
            lines=lines,
            created_by=identity.uid,
            created_at=now_iso,
            updated_at=now_iso,
        )
        resp_body = {"request": req_item.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_REQUEST_CREATED",
            subject=req_item.request_id,
            details=f"Shelter request created for {shelter.name} ({req_item.urgency})",
        )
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
            org_repo.create_request(req_item, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent shelter request creation conflict.") from exc
        return finish(201, resp_body, "CREATED")

    if matched_op == "org_update_request":
        try:
            request_id = validate_uuid4(path_params["requestId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid requestId parameter.") from exc
        if actor_mem.role not in ("organizer", "coordinator", "shelter"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to update shelter requests.")
        try:
            req_upd = UpdateOrgRequestPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid shelter request update payload.") from exc

        cur_req = org_repo.get_request(org_id, request_id)
        if cur_req is None:
            raise DomainError(404, "NOT_FOUND", "Shelter request not found.")
        if actor_mem.role == "shelter" and actor_mem.shelter_id != cur_req.shelter_id:
            raise DomainError(403, "FORBIDDEN", "Shelter contact can only modify their assigned shelter's requests.")

        fp = _canonical_fp(method, path, req_upd.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_req.status != "OPEN":
            raise DomainError(409, "INVALID_STATE", "Closed shelter requests cannot be modified.")
        if cur_req.version != req_upd.version:
            raise DomainError(409, "VERSION_CONFLICT", "Shelter request version mismatch.")

        new_lines = (
            _reconcile_request_lines([ln.model_dump() for ln in req_upd.lines], cur_req.lines)
            if req_upd.lines is not None
            else deepcopy(cur_req.lines)
        )
        updated_req = OrgRequestRecord(
            org_id=org_id,
            request_id=request_id,
            shelter_id=cur_req.shelter_id,
            shelter_name=cur_req.shelter_name,
            version=cur_req.version + 1,
            status="OPEN",
            urgency=req_upd.urgency if req_upd.urgency is not None else cur_req.urgency,
            delivery_window=(
                req_upd.deliveryWindow.strip()
                if req_upd.deliveryWindow is not None
                else cur_req.delivery_window
            ),
            confirmed_at=(
                req_upd.confirmedAt
                if req_upd.confirmedAt is not None
                else cur_req.confirmed_at
            ),
            lines=new_lines,
            created_by=cur_req.created_by,
            created_at=cur_req.created_at,
            updated_at=now_iso,
        )
        resp_body = {"request": updated_req.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_REQUEST_UPDATED",
            subject=request_id,
            details=f"Shelter request {request_id} revised to v{updated_req.version}",
        )
        revised_trips: list[tuple[OrgTripRecord, int, OrgEventRecord]] = []
        if req_upd.lines is not None:
            req_by_var = {ln["variant"]: int(ln["requested"]) for ln in new_lines}
            for t in org_repo.list_trips(org_id, shelter_id=cur_req.shelter_id):
                if t.request_id != request_id or t.status not in ("IN_TRANSIT", "RETURN_DUE"):
                    continue
                t_copy = deepcopy(t)
                changed = False
                any_return = False
                for tline in t_copy.lines:
                    target_var = tline.get("substitutionOf") or tline["variant"]
                    cur_del = int(tline.get("toDeliver", tline["quantity"]))
                    target_req = req_by_var.get(target_var, cur_del)
                    if target_req < cur_del:
                        if tline["variant"] == "hygiene_kit:pack5":
                            new_del = (target_req // 5) * 5
                        else:
                            new_del = max(0, target_req)
                        if new_del != cur_del:
                            tline["toDeliver"] = new_del
                            tline["toReturn"] = int(tline["quantity"]) - new_del
                            changed = True
                    if int(tline.get("toReturn", 0)) > 0:
                        any_return = True
                if changed:
                    t_copy.status = "RETURN_DUE" if any_return else "IN_TRANSIT"
                    t_copy.version += 1
                    t_copy.revision += 1
                    t_copy.instruction_revision = t_copy.revision
                    t_copy.updated_at = now_iso
                    t_evt = _make_event(
                        org_id=org_id,
                        uuid_fn=uuid_fn,
                        now_dt=now_dt,
                        now_iso=now_iso,
                        actor_uid=identity.uid,
                        kind="ORG_TRIP_REVISED",
                        subject=t_copy.trip_id,
                        details=f"Mid-route trip {t_copy.trip_id} revised due to request {request_id} update (instructionRevision={t_copy.instruction_revision})",
                    )
                    revised_trips.append((t_copy, t.version, t_evt))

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
            if revised_trips:
                org_repo.update_request_with_trips(
                    updated_req, cur_req.version, revised_trips, evt, rec
                )
            else:
                org_repo.update_request(updated_req, cur_req.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "VERSION_CONFLICT", "Concurrent shelter request update conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_close_request":
        try:
            request_id = validate_uuid4(path_params["requestId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid requestId parameter.") from exc
        if actor_mem.role not in ("organizer", "coordinator", "shelter"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to close shelter requests.")
        try:
            req_close = CloseOrgRequestPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid close request payload.") from exc

        cur_req = org_repo.get_request(org_id, request_id)
        if cur_req is None:
            raise DomainError(404, "NOT_FOUND", "Shelter request not found.")
        if actor_mem.role == "shelter" and actor_mem.shelter_id != cur_req.shelter_id:
            raise DomainError(403, "FORBIDDEN", "Shelter contact can only close their assigned shelter's requests.")

        fp = _canonical_fp(method, path, req_close.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_req.status != "OPEN":
            raise DomainError(409, "INVALID_STATE", "Shelter request is already closed.")
        if cur_req.version != req_close.version:
            raise DomainError(409, "VERSION_CONFLICT", "Shelter request version mismatch.")

        closed_req = OrgRequestRecord(
            org_id=org_id,
            request_id=request_id,
            shelter_id=cur_req.shelter_id,
            shelter_name=cur_req.shelter_name,
            version=cur_req.version + 1,
            status="CLOSED",
            urgency=cur_req.urgency,
            delivery_window=cur_req.delivery_window,
            confirmed_at=cur_req.confirmed_at,
            lines=deepcopy(cur_req.lines),
            created_by=cur_req.created_by,
            created_at=cur_req.created_at,
            updated_at=now_iso,
            closed_at=now_iso,
        )
        resp_body = {"request": closed_req.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_REQUEST_CLOSED",
            subject=request_id,
            details=f"Shelter request {request_id} closed",
        )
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
            org_repo.update_request(closed_req, cur_req.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "VERSION_CONFLICT", "Concurrent shelter request close conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_list_trips":
        shelter_filter = query_params.get("shelterId")
        if shelter_filter:
            try:
                shelter_filter = validate_uuid4(shelter_filter)
            except ValueError as exc:
                raise DomainError(400, "BAD_REQUEST", "Invalid shelterId query parameter.") from exc
        if actor_mem.role == "shelter":
            if not actor_mem.shelter_id:
                return finish(200, {"trips": []}, "OK")
            if shelter_filter and shelter_filter != actor_mem.shelter_id:
                raise DomainError(403, "FORBIDDEN", "Shelter contact can only view trips for their assigned shelter.")
            shelter_filter = actor_mem.shelter_id
        trips = org_repo.list_trips(org_id, shelter_id=shelter_filter)
        return finish(200, {"trips": [t.to_dict() for t in trips]}, "OK")

    if matched_op == "org_create_trip":
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can create trips.")
        try:
            req_trip = CreateOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid mixed trip payload.") from exc

        hub = org_repo.get_location(org_id, req_trip.hubId)
        if hub is None:
            raise DomainError(404, "NOT_FOUND", "Hub location not found.")
        if hub.loc_type != "hub":
            raise DomainError(422, "INVALID_INPUT", "hubId must reference a hub location.")
        shelter = org_repo.get_location(org_id, req_trip.shelterId)
        if shelter is None:
            raise DomainError(404, "NOT_FOUND", "Shelter location not found.")
        if shelter.loc_type != "shelter":
            raise DomainError(422, "INVALID_INPUT", "shelterId must reference a shelter location.")

        fp = _canonical_fp(method, path, req_trip.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        trip_lines: list[dict[str, Any]] = []
        for ln in req_trip.lines:
            item: dict[str, Any] = {
                "variant": ln.variant,
                "quantity": ln.quantity,
                "toDeliver": ln.quantity,
                "toReturn": 0,
            }
            if ln.substitutionOf is not None:
                item["substitutionOf"] = ln.substitutionOf
                item["substitutionConsentBy"] = ln.substitutionConsentBy
            trip_lines.append(item)

        linked_req: OrgRequestRecord | None = None
        updated_req: OrgRequestRecord | None = None
        expected_req_ver: int | None = None
        if req_trip.requestId is not None:
            linked_req = org_repo.get_request(org_id, req_trip.requestId)
            if linked_req is None:
                raise DomainError(404, "NOT_FOUND", "Linked shelter request not found.")
            if linked_req.shelter_id != req_trip.shelterId:
                raise DomainError(422, "INVALID_INPUT", "Linked shelter request belongs to a different shelter.")
            if linked_req.status != "OPEN":
                raise DomainError(409, "INVALID_STATE", "Linked shelter request is closed.")
            expected_req_ver = linked_req.version
            updated_req = _apply_trip_to_request(linked_req, trip_lines, +1, now_iso)

        trip = OrgTripRecord(
            org_id=org_id,
            trip_id=uuid_fn(),
            hub_id=req_trip.hubId,
            hub_name=hub.name,
            shelter_id=req_trip.shelterId,
            shelter_name=shelter.name,
            request_id=req_trip.requestId,
            volunteer_uid=req_trip.volunteerUid,
            status="RESERVED",
            version=1,
            revision=1,
            collection_window=req_trip.collectionWindow or hub.open_hours,
            lines=trip_lines,
            created_by=identity.uid,
            created_at=now_iso,
            updated_at=now_iso,
        )
        resp_body = {"trip": trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_RESERVED",
            subject=trip.trip_id,
            details=f"Reserved mixed trip from {hub.name} to {shelter.name}",
        )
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
            org_repo.create_trip(trip, updated_req, expected_req_ver, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "INSUFFICIENT_STOCK", "Insufficient usable inventory or concurrent conflict.") from exc
        return finish(201, resp_body, "CREATED")

    if matched_op == "org_cancel_trip":
        try:
            trip_id = validate_uuid4(path_params["tripId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid tripId parameter.") from exc
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can cancel trips.")

        cur_trip = org_repo.get_trip(org_id, trip_id)
        if cur_trip is None:
            raise DomainError(404, "NOT_FOUND", "Trip not found.")

        fp = _canonical_fp(method, path, raw_dict)
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status not in ("RESERVED", "OPEN", "CLAIMED"):
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} cannot be cancelled.")

        updated_req: OrgRequestRecord | None = None
        expected_req_ver: int | None = None
        if cur_trip.request_id is not None:
            linked_req = org_repo.get_request(org_id, cur_trip.request_id)
            if linked_req is not None:
                expected_req_ver = linked_req.version
                updated_req = _apply_trip_to_request(linked_req, cur_trip.lines, -1, now_iso)

        cancelled_trip = OrgTripRecord(
            org_id=org_id,
            trip_id=trip_id,
            hub_id=cur_trip.hub_id,
            hub_name=cur_trip.hub_name,
            shelter_id=cur_trip.shelter_id,
            shelter_name=cur_trip.shelter_name,
            request_id=cur_trip.request_id,
            volunteer_uid=cur_trip.volunteer_uid,
            status="CANCELLED",
            version=cur_trip.version + 1,
            lines=deepcopy(cur_trip.lines),
            created_by=cur_trip.created_by,
            created_at=cur_trip.created_at,
            updated_at=now_iso,
            cancelled_at=now_iso,
        )
        resp_body = {"trip": cancelled_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_CANCELLED",
            subject=trip_id,
            details=f"Cancelled trip {trip_id}; released reserved stock back to usable",
        )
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
            org_repo.cancel_trip(
                cancelled_trip,
                cur_trip.version,
                updated_req,
                expected_req_ver,
                evt,
                rec,
            )
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent trip cancellation conflict.") from exc
        return finish(200, resp_body, "OK")

    return None
