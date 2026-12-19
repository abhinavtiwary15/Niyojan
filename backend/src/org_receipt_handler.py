"""Gates 4 & 5 route handlers: delivery report, shelter receipt, discrepancy reconcile, exceptions, and handover export."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
from typing import Any, Callable

from pydantic import ValidationError

from domain.invariants import DomainError
from models import (
    DeliverOrgTripPayload,
    ReceiptOrgTripPayload,
    ReconcileOrgTripPayload,
    validate_uuid4,
)
from org_auth import OrgIdentity
from org_repository import (
    OrgEventRecord,
    OrgIdempotencyRecord,
    OrgMemberRecord,
    OrgRepository,
    OrgRequestRecord,
)
from repository import TransactionConflictError

IDEMPOTENCY_TTL_SECONDS = 86400
EXPIRING_CLAIM_WINDOW_SECONDS = 15 * 60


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


def _compute_exceptions(
    org_repo: OrgRepository,
    org_id: str,
    now_epoch: int,
    shelter_scope_id: str | None = None,
) -> dict[str, list[dict[str, Any]]]:
    requests = org_repo.list_requests(org_id, shelter_id=shelter_scope_id)
    trips = org_repo.list_trips(org_id, shelter_id=shelter_scope_id)

    urgent_unmet: list[dict[str, Any]] = []
    for req in requests:
        if req.status != "OPEN" or req.urgency not in ("high", "critical"):
            continue
        unmet_total = sum(int(ln.get("unmet", 0)) for ln in req.lines)
        if unmet_total > 0:
            urgent_unmet.append(
                {
                    "kind": "URGENT_UNMET_DEMAND",
                    "reason": f"{req.shelter_name} ({req.urgency}) has {unmet_total} unmet units",
                    "nextAction": "Match hubs and dispatch a mixed trip",
                    "targetId": req.request_id,
                }
            )

    expiring_claims: list[dict[str, Any]] = []
    overdue_trips: list[dict[str, Any]] = []
    unacked_changes: list[dict[str, Any]] = []
    disputed_receipts: list[dict[str, Any]] = []

    for trip in trips:
        if trip.status == "CLAIMED" and trip.claim_expires_epoch is not None:
            if trip.claim_expires_epoch <= now_epoch + EXPIRING_CLAIM_WINDOW_SECONDS:
                expiring_claims.append(
                    {
                        "kind": "EXPIRING_CLAIM",
                        "reason": f"Trip {trip.trip_id[:8]} claim expires at {trip.claim_expires_at}",
                        "nextAction": "Confirm pickup or release expired claim",
                        "targetId": trip.trip_id,
                    }
                )
        if trip.status in ("IN_TRANSIT", "RETURN_DUE"):
            if trip.claim_expires_epoch is not None and now_epoch >= trip.claim_expires_epoch:
                overdue_trips.append(
                    {
                        "kind": "OVERDUE_TRIP",
                        "reason": f"Trip {trip.trip_id[:8]} is overdue in {trip.status}",
                        "nextAction": "Follow up with assigned volunteer",
                        "targetId": trip.trip_id,
                    }
                )
            if (
                trip.instruction_revision is not None
                and trip.acknowledged_revision != trip.instruction_revision
            ):
                unacked_changes.append(
                    {
                        "kind": "UNACKNOWLEDGED_CHANGE",
                        "reason": f"Trip {trip.trip_id[:8]} instruction rev {trip.instruction_revision} awaiting acknowledgement",
                        "nextAction": "Volunteer must acknowledge revised instruction",
                        "targetId": trip.trip_id,
                    }
                )
        if trip.status == "DISPUTED_PENDING_RECONCILIATION":
            disputed_receipts.append(
                {
                    "kind": "DISPUTED_RECEIPT",
                    "reason": f"Trip {trip.trip_id[:8]} has returned/damaged/disputed units awaiting intake reconciliation",
                    "nextAction": "Reconcile return intake at hub",
                    "targetId": trip.trip_id,
                }
            )

    return {
        "urgentUnmetDemand": urgent_unmet,
        "expiringClaims": expiring_claims,
        "overdueTrips": overdue_trips,
        "unacknowledgedChanges": unacked_changes,
        "disputedReceipts": disputed_receipts,
    }


def handle_org_receipt_route(
    *,
    matched_op: str,
    method: str,
    path: str,
    path_params: dict[str, str],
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

    if matched_op == "org_list_exceptions":
        shelter_scope = actor_mem.shelter_id if actor_mem.role == "shelter" else None
        if actor_mem.role == "shelter" and not shelter_scope:
            return finish(
                200,
                {
                    "urgentUnmetDemand": [],
                    "expiringClaims": [],
                    "overdueTrips": [],
                    "unacknowledgedChanges": [],
                    "disputedReceipts": [],
                },
                "OK",
            )
        exc_data = _compute_exceptions(
            org_repo, org_id, now_epoch, shelter_scope_id=shelter_scope
        )
        return finish(200, exc_data, "OK")

    if matched_op == "org_handover_export":
        if actor_mem.role not in ("organizer", "coordinator"):
            raise DomainError(403, "FORBIDDEN", "Only organizers or coordinators can export shift handover.")
        balances = [b.to_dict() for b in org_repo.list_inventory(org_id)]
        requests = org_repo.list_requests(org_id)
        trips = org_repo.list_trips(org_id)
        events = org_repo.list_events(org_id)
        exc_data = _compute_exceptions(org_repo, org_id, now_epoch)

        open_requests = [r.to_dict() for r in requests if r.status == "OPEN"]
        active_trips = [
            t.to_dict() for t in trips if t.status not in ("CLOSED", "COMPLETED", "CANCELLED")
        ]
        custody = [
            {
                "tripId": t.trip_id,
                "hubId": t.hub_id,
                "hubName": t.hub_name,
                "shelterId": t.shelter_id,
                "shelterName": t.shelter_name,
                "status": t.status,
                "volunteerUid": t.claimed_by or t.volunteer_uid,
                "lines": deepcopy(t.lines),
            }
            for t in trips
            if t.status in ("CLAIMED", "IN_TRANSIT", "RETURN_DUE", "DELIVERED_PENDING_RECEIPT", "DISPUTED_PENDING_RECONCILIATION")
        ]
        return finish(
            200,
            {
                "reportSchemaVersion": 1,
                "orgId": org_id,
                "exportedAt": now_iso,
                "balances": balances,
                "unresolvedItems": {
                    "openRequests": open_requests,
                    "activeTrips": active_trips,
                },
                "custody": custody,
                "exceptions": exc_data,
                "ledger": events,
            },
            "OK",
        )

    # Write routes below require tripId
    try:
        trip_id = validate_uuid4(path_params["tripId"])
    except ValueError as exc:
        raise DomainError(400, "BAD_REQUEST", "Invalid tripId parameter.") from exc

    cur_trip = org_repo.get_trip(org_id, trip_id)
    if cur_trip is None:
        raise DomainError(404, "NOT_FOUND", "Trip not found.")

    if matched_op == "org_deliver_trip":
        try:
            req_del = DeliverOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid delivery report payload.") from exc

        if cur_trip.claimed_by != identity.uid:
            raise DomainError(403, "FORBIDDEN", "Only the assigned volunteer can submit the delivery report.")

        fp = _canonical_fp(method, path, req_del.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status not in ("IN_TRANSIT", "RETURN_DUE"):
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} cannot be delivered.")
        if (
            cur_trip.instruction_revision is not None
            and cur_trip.acknowledged_revision != cur_trip.instruction_revision
        ):
            raise DomainError(
                409,
                "ACK_REQUIRED",
                "Volunteer must acknowledge the latest revised instruction before delivering.",
            )
        if req_del.revision != cur_trip.revision:
            raise DomainError(409, "VERSION_CONFLICT", "Trip revision mismatch.")

        in_map = {ln.variant: ln for ln in req_del.lines}
        del_trip = deepcopy(cur_trip)
        for line in del_trip.lines:
            var = line["variant"]
            qty = int(line["quantity"])
            if var not in in_map:
                raise DomainError(422, "INVALID_INPUT", f"Missing delivery report line for {var}.")
            dline = in_map[var]
            if dline.delivered + dline.returned + dline.damaged != qty:
                raise DomainError(
                    422,
                    "INVALID_INPUT",
                    f"delivered + returned + damaged must equal picked-up quantity ({qty}) for {var}.",
                )
            line["reportedDelivered"] = dline.delivered
            line["reportedReturned"] = dline.returned
            line["reportedDamaged"] = dline.damaged

        del_trip.status = "DELIVERED_PENDING_RECEIPT"
        del_trip.version += 1
        del_trip.revision += 1
        del_trip.delivered_at = now_iso
        del_trip.updated_at = now_iso

        resp_body = {"trip": del_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_DELIVERED",
            subject=trip_id,
            details=f"Volunteer {identity.uid} submitted delivery report for trip {trip_id}",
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
            org_repo.deliver_trip(del_trip, cur_trip.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent trip delivery conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_receipt_trip":
        if actor_mem.role not in ("shelter", "coordinator", "organizer"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to confirm shelter receipt.")
        if actor_mem.role == "shelter" and actor_mem.shelter_id != cur_trip.shelter_id:
            raise DomainError(403, "FORBIDDEN", "Shelter contact can only confirm receipt for their assigned shelter.")
        try:
            req_rcpt = ReceiptOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid shelter receipt payload.") from exc

        fp = _canonical_fp(method, path, req_rcpt.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status != "DELIVERED_PENDING_RECEIPT":
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} is not awaiting receipt.")

        in_map = {ln.variant: ln for ln in req_rcpt.lines}
        rcpt_trip = deepcopy(cur_trip)
        has_discrepancy = False
        for line in rcpt_trip.lines:
            var = line["variant"]
            qty = int(line["quantity"])
            if var not in in_map:
                raise DomainError(422, "INVALID_INPUT", f"Missing shelter receipt line for {var}.")
            rline = in_map[var]
            rep_del = int(line.get("reportedDelivered", 0))
            rep_ret = int(line.get("reportedReturned", 0))
            if rline.accepted + rline.damaged + rline.refused + rep_ret > qty:
                raise DomainError(
                    422,
                    "INVALID_INPUT",
                    f"accepted + damaged + refused + returned exceeds picked-up quantity ({qty}) for {var}.",
                )
            line["accepted"] = rline.accepted
            line["receiptDamaged"] = rline.damaged
            line["refused"] = rline.refused
            if rline.notes:
                line["receiptNotes"] = rline.notes.strip()
            if (
                rline.accepted != rep_del
                or rline.damaged > 0
                or rline.refused > 0
                or rep_ret > 0
            ):
                has_discrepancy = True

        rcpt_trip.disputed = has_discrepancy
        if has_discrepancy:
            rcpt_trip.status = "DISPUTED_PENDING_RECONCILIATION"
        else:
            rcpt_trip.status = "CLOSED"
            rcpt_trip.closed_at = now_iso
        rcpt_trip.version += 1
        rcpt_trip.revision += 1
        rcpt_trip.receipt_at = now_iso
        rcpt_trip.updated_at = now_iso

        updated_req: OrgRequestRecord | None = None
        expected_req_ver: int | None = None
        if cur_trip.request_id is not None:
            linked_req = org_repo.get_request(org_id, cur_trip.request_id)
            if linked_req is not None:
                expected_req_ver = linked_req.version
                updated_req = deepcopy(linked_req)
                lines_by_var = {ln["variant"]: ln for ln in updated_req.lines}
                for tline in rcpt_trip.lines:
                    target_var = tline.get("substitutionOf") or tline["variant"]
                    if target_var in lines_by_var:
                        rln = lines_by_var[target_var]
                        rln["committed"] = max(0, int(rln["committed"]) - int(tline["quantity"]))
                        rln["accepted"] = int(rln["accepted"]) + int(tline["accepted"])
                        rln["unmet"] = max(0, int(rln["requested"]) - rln["committed"] - rln["accepted"])
                updated_req.version += 1
                updated_req.updated_at = now_iso

        resp_body = {"trip": rcpt_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_TRIP_RECEIPT",
            subject=trip_id,
            details=f"Shelter receipt recorded for trip {trip_id} (disputed={has_discrepancy})",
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
            org_repo.receipt_trip(
                rcpt_trip, cur_trip.version, updated_req, expected_req_ver, evt, rec
            )
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent shelter receipt conflict.") from exc
        return finish(200, resp_body, "OK")

    if matched_op == "org_reconcile_trip":
        if actor_mem.role not in ("organizer", "coordinator", "intake"):
            raise DomainError(403, "FORBIDDEN", "Insufficient role to reconcile return intake.")
        if actor_mem.role == "intake" and cur_trip.hub_id not in actor_mem.location_ids:
            raise DomainError(403, "FORBIDDEN", "Intake user is not assigned to this trip's origin hub.")
        try:
            req_rec = ReconcileOrgTripPayload.model_validate(raw_dict)
        except ValidationError as exc:
            raise DomainError(422, "INVALID_INPUT", "Invalid reconcile payload.") from exc

        fp = _canonical_fp(method, path, req_rec.model_dump())
        existing = _check_idempotency(org_repo, org_id, identity.uid, matched_op, idem_key, fp)
        if existing is not None:
            return finish(existing.status_code, existing.body, "REPLAYED")

        if cur_trip.status != "DISPUTED_PENDING_RECONCILIATION":
            raise DomainError(409, "INVALID_STATE", f"Trip in status {cur_trip.status} does not require reconciliation.")

        in_map = {ln.variant: ln for ln in req_rec.lines}
        rec_trip = deepcopy(cur_trip)
        for line in rec_trip.lines:
            var = line["variant"]
            qty = int(line["quantity"])
            acc = int(line.get("accepted", 0))
            remaining = qty - acc
            rline = in_map.get(var)
            if remaining > 0 and rline is None:
                raise DomainError(422, "INVALID_INPUT", f"Missing reconciliation line for {var} ({remaining} remaining).")
            u = rline.returnedUsable if rline else 0
            q = rline.quarantined if rline else 0
            w = rline.writtenOff if rline else 0
            if u + q + w != remaining:
                raise DomainError(
                    422,
                    "INVALID_INPUT",
                    f"returnedUsable + quarantined + writtenOff must equal {remaining} for {var}.",
                )
            line["reconciledUsable"] = u
            line["reconciledQuarantined"] = q
            line["reconciledWrittenOff"] = w

        rec_trip.disputed = False
        rec_trip.status = "CLOSED"
        rec_trip.version += 1
        rec_trip.revision += 1
        rec_trip.reconciled_at = now_iso
        rec_trip.closed_at = now_iso
        rec_trip.updated_at = now_iso

        resp_body = {"trip": rec_trip.to_dict()}
        evt = _make_event(
            org_id=org_id,
            uuid_fn=uuid_fn,
            now_dt=now_dt,
            now_iso=now_iso,
            actor_uid=identity.uid,
            kind="ORG_RECONCILE",
            subject=trip_id,
            details=f"Reconciled return intake and closed trip {trip_id}",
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
            org_repo.reconcile_trip(rec_trip, cur_trip.version, evt, rec)
        except TransactionConflictError as exc:
            raise DomainError(409, "CONFLICT", "Concurrent trip reconciliation conflict.") from exc
        return finish(200, resp_body, "OK")

    return None
