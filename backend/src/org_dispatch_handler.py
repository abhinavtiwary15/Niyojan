"""Gate 3 route handlers: explainable matching, volunteer claim/pickup, expiry release, and mid-route revise/ack."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta
import hashlib
import json
import math
import re
from typing import Any, Callable

from pydantic import ValidationError

from domain.fixture import format_utc_ms
from domain.invariants import DomainError
from models import (
    AcknowledgeOrgTripPayload,
    ClaimOrgTripPayload,
    PickupOrgTripPayload,
    ReviseOrgTripPayload,
    validate_uuid4,
)
from org_auth import OrgIdentity
from org_repository import (
    OrgEventRecord,
    OrgIdempotencyRecord,
    OrgLocationRecord,
    OrgMemberRecord,
    OrgRepository,
    OrgTripRecord,
)
from repository import TransactionConflictError

IDEMPOTENCY_TTL_SECONDS = 86400
_HHMM_RANGE_RE = re.compile(r"^(\d{2}:\d{2})\s*-\s*(\d{2}:\d{2})$")


def _canonical_fp(method: str, path: str, body_dict: dict[str, Any]) -> str:
    payload = json.dumps(
        {"method": method, "path": path, "body": body_dict},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _require_active_member(org_repo: OrgRepository, org_id: str, uid: str) -> OrgMemberRecord:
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


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_km = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r_km * math.asin(math.sqrt(a)), 2)


def _hub_matches_window(open_hours: str, window_start: str | None, window_end: str | None) -> bool:
    if not window_start or not window_end:
        return True
    cleaned = open_hours.strip().lower()
    if cleaned in ("24/7", "24x7", "always"):
        return True
    m = _HHMM_RANGE_RE.match(open_hours.strip())
    if not m:
        return True
    hub_start, hub_end = m.group(1), m.group(2)
    return hub_start <= window_end and window_start <= hub_end


def _compute_matches(
    *,
    req_lines: list[dict[str, Any]],
    shelter: OrgLocationRecord | None,
    hubs: list[OrgLocationRecord],
    balances_by_hub: dict[str, dict[str, int]],
    capacity: int | None,
    window_start: str | None,
    window_end: str | None,
) -> list[dict[str, Any]]:
    unmet_lines = [ln for ln in req_lines if int(ln.get("unmet", 0)) > 0]
    total_unmet = sum(int(ln["unmet"]) for ln in unmet_lines)
    candidates: list[dict[str, Any]] = []

    for hub in hubs:
        if not _hub_matches_window(hub.open_hours, window_start, window_end):
            continue
        hub_bal = balances_by_hub.get(hub.location_id, {})
        remaining_cap = capacity if capacity is not None else 10**9
        fulfillable_lines: list[dict[str, Any]] = []
        total_fulfillable = 0

        for ln in unmet_lines:
            var = ln["variant"]
            unmet = int(ln["unmet"])
            usable = int(hub_bal.get(var, 0))
            raw_fit = min(usable, unmet, remaining_cap)
            if var == "hygiene_kit:pack5":
                fit = (raw_fit // 5) * 5
            else:
                fit = raw_fit
            if fit > 0:
                fulfillable_lines.append(
                    {
                        "variant": var,
                        "fulfillable": fit,
                        "usable": usable,
                        "unmet": unmet,
                    }
                )
                total_fulfillable += fit
                remaining_cap -= fit

        if total_fulfillable <= 0:
            continue

        dist_km: float | None = None
        if (
            shelter is not None
            and shelter.lat is not None
            and shelter.lon is not None
            and hub.lat is not None
            and hub.lon is not None
        ):
            dist_km = _haversine_km(hub.lat, hub.lon, shelter.lat, shelter.lon)

        parts = [f"Fulfills {total_fulfillable}/{total_unmet} unmet units"]
        if dist_km is not None:
            parts.append(f"{dist_km} km away")
        parts.append(f"open {hub.open_hours}")
        if capacity is not None:
            parts.append(f"cap {capacity}")

        item: dict[str, Any] = {
            "hubId": hub.location_id,
            "hubName": hub.name,
            "openHours": hub.open_hours,
            "totalFulfillable": total_fulfillable,
            "reason": "; ".join(parts),
            "fulfillableLines": fulfillable_lines,
        }
        if dist_km is not None:
            item["distanceKm"] = dist_km
        candidates.append(item)

    candidates.sort(
        key=lambda c: (
            -int(c["totalFulfillable"]),
            1 if c.get("distanceKm") is None else 0,
            float(c.get("distanceKm") or 0.0),
            c["hubName"].lower(),
            c["hubId"],
        )
    )
    return candidates


def handle_org_dispatch_route(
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

    if matched_op == "org_match_request":
        try:
            request_id = validate_uuid4(path_params["requestId"])
        except ValueError as exc:
            raise DomainError(400, "BAD_REQUEST", "Invalid requestId parameter.") from exc

        req_item = org_repo.get_request(org_id, request_id)
        if req_item is None:
            raise DomainError(404, "NOT_FOUND", "Shelter request not found.")
        if actor_mem.role == "shelter" and actor_mem.shelter_id != req_item.shelter_id:
            raise DomainError(403, "FORBIDDEN", "Shelter contact can only match their assigned shelter's requests.")

        cap_raw = query_params.get("capacity")
        capacity: int | None = None
        if cap_raw is not None and cap_raw != "":
            try:
                capacity = int(cap_raw)
                if capacity < 1 or capacity > 9999:
                    raise ValueError()
            except ValueError as exc:
                raise DomainError(400, "BAD_REQUEST", "Invalid capacity query parameter.") from exc

        window_start = query_params.get("windowStart") or None
        window_end = query_params.get("windowEnd") or None
        if (window_start and not window_end) or (window_end and not window_start):
            raise DomainError(400, "BAD_REQUEST", "Both windowStart and windowEnd are required together.")

        locs = org_repo.list_locations(org_id)
        shelter = next((loc for loc in locs if loc.location_id == req_item.shelter_id), None)
        hubs = [loc for loc in locs if loc.loc_type == "hub"]
        balances = org_repo.list_inventory(org_id)
        bal_by_hub: dict[str, dict[str, int]] = {}
        for b in balances:
            bal_by_hub.setdefault(b.location_id, {})[b.variant] = b.usable

        matches = _compute_matches(
            req_lines=req_item.lines,
            shelter=shelter,
            hubs=hubs,
            balances_by_hub=bal_by_hub,
            capacity=capacity,
            window_start=window_start,
            window_end=window_end,
        )
        return finish(200, {"requestId": request_id, "matches": matches}, "OK")

    # Write routes below require tripId
    try:
        trip_id = validate_uuid4(path_params["tripId"])
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", "Invalid tripId parameter.") from exc

    cur_trip = org_repo.get_trip(org_id, trip_id)
    if cur_trip is None:
        raise DomainError(404, "NOT_FOUND", "Trip not found.")

    if matched_op == "org_claim_trip":
        if actor_mem.role not in ("volunteer", "coordinator", "organizer"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to claim trips.")
        try:
            req_clm = ClaimOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid claim payload.") from exc

        fp = _canonical_fp(method, path, req_clm.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.volunteer_uid is not None and cur_trip.volunteer_uid != identity.uid:
            raise DomainError(403, "FORBIDDEN", "Trip is pre-assigned to a different volunteer.")
        if cur_trip.status == "CLAIMED" or cur_trip.claimed_by is not None:
            raise DomainError(409, "ALREADY_CLAIMED", "Trip has already been claimed.")
        if cur_trip.status not in ("RESERVED", "OPEN"):
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} cannot be claimed.")

        exp_dt = now_dt + timedelta(minutes=req_clm.claimTtlMinutes)
        claimed_trip = deepcopy(cur_trip)
        claimed_trip.status = "CLAIMED"
        claimed_trip.version += 1
        claimed_trip.revision += 1
        claimed_trip.claimed_by = identity.uid
        claimed_trip.claimed_at = now_iso
        claimed_trip.claim_expires_at = format_utc_ms(exp_dt)
        claimed_trip.claim_expires_epoch = int(exp_dt.timestamp())
        claimed_trip.updated_at = now_iso

        resp_body = {"trip": claimed_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_CLAIMED",
            subject=trip_id,
            details=f"Trip {trip_id} claimed by {identity.uid} (ttl={req_clm.claimTtlMinutes}m)",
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
            org_repo.claim_trip(claimed_trip, cur_trip.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "ALREADY_CLAIMED", "Trip was concurrently claimed.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_pickup_trip":
        if actor_mem.role not in ("volunteer", "coordinator", "organizer"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role for pickup.")
        try:
            req_pk = PickupOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid pickup payload.") from exc

        fp = _canonical_fp(method, path, req_pk.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.claimed_by != identity.uid:
            raise DomainError(403, "FORBIDDEN", "Only the assigned volunteer who claimed this trip can pick it up.")
        if cur_trip.status != "CLAIMED":
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} cannot be picked up.")
        if req_pk.revision is not None and req_pk.revision != cur_trip.revision:
            raise DomainError(409, "VERSION_CONFLICT", "Trip revision mismatch.")
        if cur_trip.claim_expires_epoch is not None and now_epoch >= cur_trip.claim_expires_epoch:
            raise DomainError(409, "CLAIM_EXPIRED", "Trip claim has expired.")

        picked_trip = deepcopy(cur_trip)
        picked_trip.status = "IN_TRANSIT"
        picked_trip.version += 1
        picked_trip.revision += 1
        picked_trip.picked_up_at = now_iso
        picked_trip.updated_at = now_iso

        resp_body = {"trip": picked_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_PICKED_UP",
            subject=trip_id,
            details=f"Trip {trip_id} picked up by {identity.uid}",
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
            org_repo.pickup_trip(picked_trip, cur_trip.version, now_epoch, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CLAIM_EXPIRED", "Trip claim expired or concurrent pickup conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_release_expired_claim":
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can release expired claims.")

        fp = _canonical_fp(method, path, raw_dict)
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status in ("IN_TRANSIT", "RETURN_DUE"):
            raise DomainError(409, "INVALID_STATE", "In-transit trip cannot be released; stock remains in transit.")
        if cur_trip.status != "CLAIMED":
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} has no active claim.")
        if cur_trip.claim_expires_epoch is None or now_epoch < cur_trip.claim_expires_epoch:
            raise DomainError(409, "CLAIM_NOT_EXPIRED", "Trip claim has not expired yet.")

        released_trip = deepcopy(cur_trip)
        released_trip.status = "OPEN"
        released_trip.version += 1
        released_trip.revision += 1
        released_trip.claimed_by = None
        released_trip.claimed_at = None
        released_trip.claim_expires_at = None
        released_trip.claim_expires_epoch = None
        released_trip.updated_at = now_iso

        resp_body = {"trip": released_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_CLAIM_EXPIRED_RELEASED",
            subject=trip_id,
            details=f"Released expired claim on trip {trip_id}",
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
            org_repo.release_expired_claim(released_trip, cur_trip.version, now_epoch, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent claim release or pickup conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_revise_trip":
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can revise in-transit trips.")
        try:
            req_rev = ReviseOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid trip revision payload.") from exc

        fp = _canonical_fp(method, path, req_rev.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status not in ("IN_TRANSIT", "RETURN_DUE"):
            raise DomainError(409, "INVALID_STATE", "Only IN_TRANSIT or RETURN_DUE trips can be revised.")
        if req_rev.version is not None and req_rev.version != cur_trip.version:
            raise DomainError(409, "VERSION_CONFLICT", "Trip version mismatch.")

        req_map = {ln.variant: ln.toDeliver for ln in req_rev.lines}
        revised_trip = deepcopy(cur_trip)
        any_return = False
        for line in revised_trip.lines:
            var = line["variant"]
            qty = int(line["quantity"])
            if var in req_map:
                new_del = int(req_map[var])
                if new_del > qty:
                    raise DomainError(422, "INVALID_INPUT", f"toDeliver ({new_del}) exceeds carried quantity ({qty}) for {var}.")
                if var == "hygiene_kit:pack5" and new_del % 5 != 0:
                    raise DomainError(422, "INVALID_INPUT", "hygiene_kit:pack5 toDeliver must be a multiple of 5.")
                line["toDeliver"] = new_del
                line["toReturn"] = qty - new_del
            if int(line.get("toReturn", 0)) > 0:
                any_return = True

        revised_trip.status = "RETURN_DUE" if any_return else "IN_TRANSIT"
        revised_trip.version += 1
        revised_trip.revision += 1
        revised_trip.instruction_revision = revised_trip.revision
        revised_trip.updated_at = now_iso

        resp_body = {"trip": revised_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_REVISED",
            subject=trip_id,
            details=f"Revised trip {trip_id} instructionRevision={revised_trip.instruction_revision}",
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
            org_repo.revise_trip(revised_trip, cur_trip.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "VERSION_CONFLICT", "Concurrent trip revision conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_acknowledge_trip":
        try:
            req_ack = AcknowledgeOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid acknowledgement payload.") from exc

        if cur_trip.claimed_by != identity.uid:
            raise DomainError(403, "FORBIDDEN", "Only the assigned volunteer can acknowledge revised instructions.")

        fp = _canonical_fp(method, path, req_ack.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.instruction_revision is None:
            raise DomainError(409, "INVALID_STATE", "Trip has no revised instruction to acknowledge.")
        if req_ack.revision != cur_trip.instruction_revision:
            raise DomainError(
                409,
                "STALE_INSTRUCTION",
                f"Instruction revision {req_ack.revision} is stale; current is {cur_trip.instruction_revision}.",
            )

        acked_trip = deepcopy(cur_trip)
        acked_trip.version += 1
        acked_trip.acknowledged_revision = req_ack.revision
        acked_trip.acknowledged_by = identity.uid
        acked_trip.acknowledged_at = now_iso
        acked_trip.updated_at = now_iso

        resp_body = {"trip": acked_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_ACK_INSTRUCTION",
            subject=trip_id,
            details=f"Volunteer {identity.uid} acknowledged instruction revision {req_ack.revision}",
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
            org_repo.acknowledge_trip(acked_trip, cur_trip.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "STALE_INSTRUCTION", "Concurrent instruction update conflict.") from exc
        return finish(200, resp_body, "OK")

    return None
