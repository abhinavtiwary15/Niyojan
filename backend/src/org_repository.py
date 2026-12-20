"""Organization repository protocol, InMemory implementation, and DynamoDB implementation."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol

from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
from botocore.exceptions import ClientError

from domain.invariants import DomainError
from repository import DynamoDBRepository, TransactionConflictError, _restore_response_numbers


@dataclass
class OrgWorkspaceRecord:
    org_id: str
    name: str
    created_at: str
    created_by: str
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "orgId": self.org_id,
            "name": self.name,
            "createdAt": self.created_at,
            "createdBy": self.created_by,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgWorkspaceRecord":
        return cls(
            org_id=data["orgId"],
            name=data["name"],
            created_at=data["createdAt"],
            created_by=data["createdBy"],
            version=int(data["version"]),
        )


@dataclass
class OrgMemberRecord:
    org_id: str
    uid: str
    email: str
    role: str
    status: str
    location_ids: list[str] = field(default_factory=list)
    shelter_id: str | None = None
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "orgId": self.org_id,
            "uid": self.uid,
            "email": self.email,
            "role": self.role,
            "status": self.status,
            "locationIds": list(self.location_ids),
            "updatedAt": self.updated_at,
        }
        if self.shelter_id is not None:
            out["shelterId"] = self.shelter_id
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgMemberRecord":
        return cls(
            org_id=data["orgId"],
            uid=data["uid"],
            email=data["email"],
            role=data["role"],
            status=data["status"],
            location_ids=list(data.get("locationIds") or []),
            shelter_id=data.get("shelterId"),
            updated_at=data.get("updatedAt", ""),
        )


@dataclass
class OrgInviteRecord:
    invite_id: str
    org_id: str
    org_name: str
    email: str
    role: str
    location_ids: list[str]
    shelter_id: str | None
    token_hash: str
    expires_at: str
    ttl_epoch: int
    created_by: str
    created_at: str
    used_at: str | None = None
    used_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "inviteId": self.invite_id,
            "orgId": self.org_id,
            "orgName": self.org_name,
            "email": self.email,
            "role": self.role,
            "locationIds": list(self.location_ids),
            "tokenHash": self.token_hash,
            "expiresAt": self.expires_at,
            "ttlEpoch": self.ttl_epoch,
            "createdBy": self.created_by,
            "createdAt": self.created_at,
        }
        if self.shelter_id is not None:
            out["shelterId"] = self.shelter_id
        if self.used_at is not None:
            out["usedAt"] = self.used_at
        if self.used_by is not None:
            out["usedBy"] = self.used_by
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgInviteRecord":
        return cls(
            invite_id=data["inviteId"],
            org_id=data["orgId"],
            org_name=data["orgName"],
            email=data["email"],
            role=data["role"],
            location_ids=list(data.get("locationIds") or []),
            shelter_id=data.get("shelterId"),
            token_hash=data["tokenHash"],
            expires_at=data["expiresAt"],
            ttl_epoch=int(data["ttlEpoch"]),
            created_by=data["createdBy"],
            created_at=data["createdAt"],
            used_at=data.get("usedAt"),
            used_by=data.get("usedBy"),
        )


@dataclass
class OrgIdempotencyRecord:
    scope_pk: str
    uid: str
    op: str
    key: str
    fingerprint: str
    status_code: int
    body: dict[str, Any]
    ttl_epoch: int


@dataclass
class OrgLocationRecord:
    org_id: str
    location_id: str
    name: str
    loc_type: str
    open_hours: str
    lat: float | None = None
    lon: float | None = None
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "locationId": self.location_id,
            "orgId": self.org_id,
            "name": self.name,
            "type": self.loc_type,
            "openHours": self.open_hours,
            "createdAt": self.created_at,
        }
        if self.lat is not None:
            out["lat"] = self.lat
        if self.lon is not None:
            out["lon"] = self.lon
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgLocationRecord":
        return cls(
            org_id=data["orgId"],
            location_id=data["locationId"],
            name=data["name"],
            loc_type=data["type"],
            open_hours=data["openHours"],
            lat=float(data["lat"]) if data.get("lat") is not None else None,
            lon=float(data["lon"]) if data.get("lon") is not None else None,
            created_at=data.get("createdAt", ""),
        )


@dataclass
class OrgInventoryRecord:
    org_id: str
    location_id: str
    location_name: str
    variant: str
    usable: int = 0
    reserved: int = 0
    in_transit: int = 0
    quarantined: int = 0
    written_off: int = 0
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "orgId": self.org_id,
            "locationId": self.location_id,
            "locationName": self.location_name,
            "variant": self.variant,
            "usable": self.usable,
            "reserved": self.reserved,
            "inTransit": self.in_transit,
            "quarantined": self.quarantined,
            "writtenOff": self.written_off,
            "updatedAt": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgInventoryRecord":
        return cls(
            org_id=data["orgId"],
            location_id=data["locationId"],
            location_name=data.get("locationName", ""),
            variant=data["variant"],
            usable=int(data.get("usable", 0)),
            reserved=int(data.get("reserved", 0)),
            in_transit=int(data.get("inTransit", 0)),
            quarantined=int(data.get("quarantined", 0)),
            written_off=int(data.get("writtenOff", 0)),
            updated_at=data.get("updatedAt", ""),
        )


@dataclass
class OrgRequestRecord:
    org_id: str
    request_id: str
    shelter_id: str
    shelter_name: str
    version: int
    status: str
    urgency: str
    delivery_window: str
    confirmed_at: str
    lines: list[dict[str, Any]]
    created_by: str
    created_at: str
    updated_at: str
    closed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "requestId": self.request_id,
            "orgId": self.org_id,
            "shelterId": self.shelter_id,
            "shelterName": self.shelter_name,
            "version": self.version,
            "status": self.status,
            "urgency": self.urgency,
            "deliveryWindow": self.delivery_window,
            "confirmedAt": self.confirmed_at,
            "lines": deepcopy(self.lines),
            "createdBy": self.created_by,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }
        if self.closed_at is not None:
            out["closedAt"] = self.closed_at
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgRequestRecord":
        lines = [
            {
                "variant": ln["variant"],
                "requested": int(ln["requested"]),
                "committed": int(ln["committed"]),
                "accepted": int(ln["accepted"]),
                "unmet": int(ln["unmet"]),
            }
            for ln in data.get("lines", [])
        ]
        return cls(
            org_id=data["orgId"],
            request_id=data["requestId"],
            shelter_id=data["shelterId"],
            shelter_name=data.get("shelterName", ""),
            version=int(data["version"]),
            status=data["status"],
            urgency=data["urgency"],
            delivery_window=data["deliveryWindow"],
            confirmed_at=data["confirmedAt"],
            lines=lines,
            created_by=data["createdBy"],
            created_at=data["createdAt"],
            updated_at=data["updatedAt"],
            closed_at=data.get("closedAt"),
        )


@dataclass
class OrgTripRecord:
    org_id: str
    trip_id: str
    hub_id: str
    hub_name: str
    shelter_id: str
    shelter_name: str
    request_id: str | None
    volunteer_uid: str | None
    status: str
    version: int
    lines: list[dict[str, Any]]
    created_by: str
    created_at: str
    updated_at: str
    cancelled_at: str | None = None
    revision: int = 1
    collection_window: str | None = None
    claimed_by: str | None = None
    claimed_at: str | None = None
    claim_expires_at: str | None = None
    claim_expires_epoch: int | None = None
    picked_up_at: str | None = None
    instruction_revision: int | None = None
    acknowledged_revision: int | None = None
    acknowledged_by: str | None = None
    acknowledged_at: str | None = None
    disputed: bool = False
    delivered_at: str | None = None
    receipt_at: str | None = None
    reconciled_at: str | None = None
    closed_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        norm_lines = []
        for ln in self.lines:
            qty = int(ln["quantity"])
            item: dict[str, Any] = {
                "variant": ln["variant"],
                "quantity": qty,
                "toDeliver": int(ln.get("toDeliver", qty)),
                "toReturn": int(ln.get("toReturn", 0)),
            }
            for opt_str in ("substitutionOf", "substitutionConsentBy", "receiptNotes"):
                if ln.get(opt_str) is not None:
                    item[opt_str] = ln[opt_str]
            for opt_int in (
                "reportedDelivered",
                "reportedReturned",
                "reportedDamaged",
                "accepted",
                "receiptDamaged",
                "refused",
                "reconciledUsable",
                "reconciledQuarantined",
                "reconciledWrittenOff",
            ):
                if ln.get(opt_int) is not None:
                    item[opt_int] = int(ln[opt_int])
            norm_lines.append(item)
        out: dict[str, Any] = {
            "tripId": self.trip_id,
            "orgId": self.org_id,
            "hubId": self.hub_id,
            "hubName": self.hub_name,
            "shelterId": self.shelter_id,
            "shelterName": self.shelter_name,
            "status": self.status,
            "version": self.version,
            "revision": self.revision,
            "lines": norm_lines,
            "createdBy": self.created_by,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }
        if self.request_id is not None:
            out["requestId"] = self.request_id
        if self.volunteer_uid is not None:
            out["volunteerUid"] = self.volunteer_uid
        if self.collection_window is not None:
            out["collectionWindow"] = self.collection_window
        if self.claimed_by is not None:
            out["claimedBy"] = self.claimed_by
        if self.claimed_at is not None:
            out["claimedAt"] = self.claimed_at
        if self.claim_expires_at is not None:
            out["claimExpiresAt"] = self.claim_expires_at
        if self.claim_expires_epoch is not None:
            out["claimExpiresEpoch"] = self.claim_expires_epoch
        if self.picked_up_at is not None:
            out["pickedUpAt"] = self.picked_up_at
        if self.instruction_revision is not None:
            out["instructionRevision"] = self.instruction_revision
        if self.acknowledged_revision is not None:
            out["acknowledgedRevision"] = self.acknowledged_revision
        if self.acknowledged_by is not None:
            out["acknowledgedBy"] = self.acknowledged_by
        if self.acknowledged_at is not None:
            out["acknowledgedAt"] = self.acknowledged_at
        if self.disputed:
            out["disputed"] = True
        if self.delivered_at is not None:
            out["deliveredAt"] = self.delivered_at
        if self.receipt_at is not None:
            out["receiptAt"] = self.receipt_at
        if self.reconciled_at is not None:
            out["reconciledAt"] = self.reconciled_at
        if self.closed_at is not None:
            out["closedAt"] = self.closed_at
        if self.cancelled_at is not None:
            out["cancelledAt"] = self.cancelled_at
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OrgTripRecord":
        lines = []
        for ln in data.get("lines", []):
            qty = int(ln["quantity"])
            item: dict[str, Any] = {
                "variant": ln["variant"],
                "quantity": qty,
                "toDeliver": int(ln.get("toDeliver", qty)),
                "toReturn": int(ln.get("toReturn", 0)),
            }
            for opt_str in ("substitutionOf", "substitutionConsentBy", "receiptNotes"):
                if ln.get(opt_str) is not None:
                    item[opt_str] = ln[opt_str]
            for opt_int in (
                "reportedDelivered",
                "reportedReturned",
                "reportedDamaged",
                "accepted",
                "receiptDamaged",
                "refused",
                "reconciledUsable",
                "reconciledQuarantined",
                "reconciledWrittenOff",
            ):
                if ln.get(opt_int) is not None:
                    item[opt_int] = int(ln[opt_int])
            lines.append(item)
        return cls(
            org_id=data["orgId"],
            trip_id=data["tripId"],
            hub_id=data["hubId"],
            hub_name=data.get("hubName", ""),
            shelter_id=data["shelterId"],
            shelter_name=data.get("shelterName", ""),
            request_id=data.get("requestId"),
            volunteer_uid=data.get("volunteerUid"),
            status=data["status"],
            version=int(data["version"]),
            revision=int(data.get("revision", data["version"])),
            lines=lines,
            created_by=data["createdBy"],
            created_at=data["createdAt"],
            updated_at=data["updatedAt"],
            cancelled_at=data.get("cancelledAt"),
            collection_window=data.get("collectionWindow"),
            claimed_by=data.get("claimedBy"),
            claimed_at=data.get("claimedAt"),
            claim_expires_at=data.get("claimExpiresAt"),
            claim_expires_epoch=(
                int(data["claimExpiresEpoch"])
                if data.get("claimExpiresEpoch") is not None
                else None
            ),
            picked_up_at=data.get("pickedUpAt"),
            instruction_revision=(
                int(data["instructionRevision"])
                if data.get("instructionRevision") is not None
                else None
            ),
            acknowledged_revision=(
                int(data["acknowledgedRevision"])
                if data.get("acknowledgedRevision") is not None
                else None
            ),
            acknowledged_by=data.get("acknowledgedBy"),
            acknowledged_at=data.get("acknowledgedAt"),
            disputed=bool(data.get("disputed", False)),
            delivered_at=data.get("deliveredAt"),
            receipt_at=data.get("receiptAt"),
            reconciled_at=data.get("reconciledAt"),
            closed_at=data.get("closedAt"),
        )


@dataclass
class OrgEventRecord:
    org_id: str
    event_id: str
    epoch_ms: int
    at: str
    actor_uid: str
    kind: str
    subject: str
    details: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "orgId": self.org_id,
            "eventId": self.event_id,
            "epochMs": self.epoch_ms,
            "at": self.at,
            "actorUid": self.actor_uid,
            "kind": self.kind,
            "subject": self.subject,
            "details": self.details,
        }


class OrgRepository(Protocol):
    def get_idempotency(
        self, scope_pk: str, uid: str, op: str, key: str
    ) -> OrgIdempotencyRecord | None: ...

    def list_user_workspaces(self, uid: str) -> list[dict[str, Any]]: ...

    def get_workspace(self, org_id: str) -> OrgWorkspaceRecord | None: ...

    def get_member(self, org_id: str, uid: str) -> OrgMemberRecord | None: ...

    def list_members(self, org_id: str) -> list[OrgMemberRecord]: ...

    def get_invite_by_token_hash(self, token_hash: str) -> OrgInviteRecord | None: ...

    def create_workspace(
        self,
        workspace: OrgWorkspaceRecord,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def create_invite(
        self,
        actor_uid: str,
        invite: OrgInviteRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def accept_invite(
        self,
        invite: OrgInviteRecord,
        member: OrgMemberRecord,
        now_epoch: int,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def update_member(
        self,
        actor_uid: str,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
        *,
        expected_member: OrgMemberRecord,
        remaining_organizer_uid: str | None,
    ) -> None: ...

    def list_locations(self, org_id: str) -> list[OrgLocationRecord]: ...

    def get_location(self, org_id: str, location_id: str) -> OrgLocationRecord | None: ...

    def create_location(
        self,
        location: OrgLocationRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def list_inventory(
        self, org_id: str, location_id: str | None = None
    ) -> list[OrgInventoryRecord]: ...

    def record_intake(
        self,
        *,
        org_id: str,
        location_id: str,
        location_name: str,
        variant: str,
        condition: str,
        quantity: int,
        updated_at: str,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> OrgInventoryRecord: ...

    def list_requests(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgRequestRecord]: ...

    def get_request(self, org_id: str, request_id: str) -> OrgRequestRecord | None: ...

    def create_request(
        self,
        req_item: OrgRequestRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def update_request(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def list_trips(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgTripRecord]: ...

    def get_trip(self, org_id: str, trip_id: str) -> OrgTripRecord | None: ...

    def create_trip(
        self,
        trip: OrgTripRecord,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def cancel_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def update_request_with_trips(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        revised_trips: list[tuple[OrgTripRecord, int, OrgEventRecord]],
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def claim_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def pickup_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def release_expired_claim(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def revise_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def acknowledge_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def list_events(self, org_id: str) -> list[dict[str, Any]]: ...

    def deliver_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def receipt_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...

    def reconcile_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None: ...


def _org_pk(org_id: str) -> str:
    return f"ORG#{org_id}"


def _user_pk(uid: str) -> str:
    return f"USER#{uid}"


def _mem_sk(uid: str) -> str:
    return f"MEM#{uid}"


def _invite_sk(invite_id: str) -> str:
    return f"INVITE#{invite_id}"


def _inv_tok_pk(token_hash: str) -> str:
    return f"INVTOK#{token_hash}"


def _req_sk(uid: str, op: str, key: str) -> str:
    return f"REQ#{uid}#{op}#{key}"


def _loc_sk(location_id: str) -> str:
    return f"LOC#{location_id}"


def _inv_sk(location_id: str, variant: str) -> str:
    return f"INV#{location_id}#{variant}"


def _shreq_sk(request_id: str) -> str:
    return f"SHREQ#{request_id}"


def _trip_sk(trip_id: str) -> str:
    return f"TRIP#{trip_id}"


def _evt_sk(epoch_ms: int, event_id: str) -> str:
    return f"ORG_EVT#{epoch_ms:013d}#{event_id}"


class InMemoryOrgRepository:
    """Thread-safe in-memory organization repository mirroring DynamoDB semantics."""

    def __init__(self, lock: Any = None) -> None:
        import threading

        self._lock = lock or threading.Lock()
        self._workspaces: dict[str, OrgWorkspaceRecord] = {}
        self._members: dict[tuple[str, str], OrgMemberRecord] = {}
        self._invites: dict[tuple[str, str], OrgInviteRecord] = {}
        self._invite_tokens: dict[str, tuple[str, str]] = {}
        self._idempotency: dict[tuple[str, str, str, str], OrgIdempotencyRecord] = {}
        self._locations: dict[tuple[str, str], OrgLocationRecord] = {}
        self._inventory: dict[tuple[str, str, str], OrgInventoryRecord] = {}
        self._requests: dict[tuple[str, str], OrgRequestRecord] = {}
        self._trips: dict[tuple[str, str], OrgTripRecord] = {}
        self._events: dict[str, list[OrgEventRecord]] = {}

    def get_idempotency(
        self, scope_pk: str, uid: str, op: str, key: str
    ) -> OrgIdempotencyRecord | None:
        with self._lock:
            rec = self._idempotency.get((scope_pk, uid, op, key))
            return deepcopy(rec) if rec is not None else None

    def list_user_workspaces(self, uid: str) -> list[dict[str, Any]]:
        with self._lock:
            out: list[dict[str, Any]] = []
            for (org_id, m_uid), mem in self._members.items():
                if m_uid == uid and mem.status == "ACTIVE":
                    ws = self._workspaces.get(org_id)
                    if ws is not None:
                        out.append(
                            {
                                "orgId": ws.org_id,
                                "name": ws.name,
                                "role": mem.role,
                                "status": mem.status,
                                "locationIds": list(mem.location_ids),
                                "shelterId": mem.shelter_id,
                            }
                        )
            out.sort(key=lambda item: item["orgId"])
            return out

    def get_workspace(self, org_id: str) -> OrgWorkspaceRecord | None:
        with self._lock:
            ws = self._workspaces.get(org_id)
            return deepcopy(ws) if ws is not None else None

    def get_member(self, org_id: str, uid: str) -> OrgMemberRecord | None:
        with self._lock:
            mem = self._members.get((org_id, uid))
            return deepcopy(mem) if mem is not None else None

    def list_members(self, org_id: str) -> list[OrgMemberRecord]:
        with self._lock:
            items = [deepcopy(m) for (oid, _), m in self._members.items() if oid == org_id]
            items.sort(key=lambda m: (m.email, m.uid))
            return items

    def get_invite_by_token_hash(self, token_hash: str) -> OrgInviteRecord | None:
        with self._lock:
            loc = self._invite_tokens.get(token_hash)
            if loc is None:
                return None
            inv = self._invites.get(loc)
            return deepcopy(inv) if inv is not None else None

    def create_workspace(
        self,
        workspace: OrgWorkspaceRecord,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            if req_k in self._idempotency or workspace.org_id in self._workspaces:
                raise TransactionConflictError("Workspace or idempotency key already exists.")
            self._workspaces[workspace.org_id] = deepcopy(workspace)
            self._members[(workspace.org_id, member.uid)] = deepcopy(member)
            self._idempotency[req_k] = deepcopy(req_record)

    def create_invite(
        self,
        actor_uid: str,
        invite: OrgInviteRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            actor = self._members.get((invite.org_id, actor_uid))
            if actor is None or actor.status != "ACTIVE" or req_k in self._idempotency:
                raise TransactionConflictError("Actor inactive or duplicate idempotency key.")
            self._invites[(invite.org_id, invite.invite_id)] = deepcopy(invite)
            self._invite_tokens[invite.token_hash] = (invite.org_id, invite.invite_id)
            self._idempotency[req_k] = deepcopy(req_record)

    def accept_invite(
        self,
        invite: OrgInviteRecord,
        member: OrgMemberRecord,
        now_epoch: int,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            stored = self._invites.get((invite.org_id, invite.invite_id))
            if (
                stored is None
                or stored.used_at is not None
                or stored.ttl_epoch <= now_epoch
                or stored.email != member.email
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Invite cannot be accepted.")
            stored.used_at = member.updated_at
            stored.used_by = member.uid
            self._members[(invite.org_id, member.uid)] = deepcopy(member)
            self._idempotency[req_k] = deepcopy(req_record)

    def update_member(
        self,
        actor_uid: str,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
        *,
        expected_member: OrgMemberRecord,
        remaining_organizer_uid: str | None,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            actor = self._members.get((member.org_id, actor_uid))
            target = self._members.get((member.org_id, member.uid))
            if (
                actor is None or actor.status != "ACTIVE" or target is None
                or target.role != expected_member.role or target.status != expected_member.status
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Member update precondition failed.")
            if remaining_organizer_uid is not None:
                remaining = self._members.get((member.org_id, remaining_organizer_uid))
                if remaining is None or remaining.role != "organizer" or remaining.status != "ACTIVE":
                    raise TransactionConflictError("The remaining organizer changed.")
            self._members[(member.org_id, member.uid)] = deepcopy(member)
            self._idempotency[req_k] = deepcopy(req_record)

    def list_locations(self, org_id: str) -> list[OrgLocationRecord]:
        with self._lock:
            out = [deepcopy(loc) for (oid, _), loc in self._locations.items() if oid == org_id]
            out.sort(key=lambda item: (item.created_at, item.location_id))
            return out

    def get_location(self, org_id: str, location_id: str) -> OrgLocationRecord | None:
        with self._lock:
            loc = self._locations.get((org_id, location_id))
            return deepcopy(loc) if loc is not None else None

    def create_location(
        self,
        location: OrgLocationRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            if (location.org_id, location.location_id) in self._locations or req_k in self._idempotency:
                raise TransactionConflictError("Location or idempotency record already exists.")
            self._locations[(location.org_id, location.location_id)] = deepcopy(location)
            self._events.setdefault(location.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def list_inventory(
        self, org_id: str, location_id: str | None = None
    ) -> list[OrgInventoryRecord]:
        with self._lock:
            out = [
                deepcopy(inv)
                for (oid, lid, _), inv in self._inventory.items()
                if oid == org_id and (location_id is None or lid == location_id)
            ]
            out.sort(key=lambda item: (item.location_id, item.variant))
            return out

    def record_intake(
        self,
        *,
        org_id: str,
        location_id: str,
        location_name: str,
        variant: str,
        condition: str,
        quantity: int,
        updated_at: str,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> OrgInventoryRecord:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            if (org_id, location_id) not in self._locations or req_k in self._idempotency:
                raise TransactionConflictError("Intake precondition failed.")
            inv_k = (org_id, location_id, variant)
            inv = self._inventory.get(inv_k)
            if inv is None:
                inv = OrgInventoryRecord(
                    org_id=org_id,
                    location_id=location_id,
                    location_name=location_name,
                    variant=variant,
                    updated_at=updated_at,
                )
            else:
                inv = deepcopy(inv)
                inv.location_name = location_name
                inv.updated_at = updated_at
            if condition == "damaged":
                inv.quarantined += quantity
            else:
                inv.usable += quantity
            self._inventory[inv_k] = deepcopy(inv)
            self._events.setdefault(org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)
            return deepcopy(inv)

    def list_requests(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgRequestRecord]:
        with self._lock:
            out = [
                deepcopy(r)
                for (oid, _), r in self._requests.items()
                if oid == org_id and (shelter_id is None or r.shelter_id == shelter_id)
            ]
            out.sort(key=lambda item: (item.created_at, item.request_id), reverse=True)
            return out

    def get_request(self, org_id: str, request_id: str) -> OrgRequestRecord | None:
        with self._lock:
            r = self._requests.get((org_id, request_id))
            return deepcopy(r) if r is not None else None

    def create_request(
        self,
        req_item: OrgRequestRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            if (req_item.org_id, req_item.request_id) in self._requests or req_k in self._idempotency:
                raise TransactionConflictError("Request or idempotency record already exists.")
            self._requests[(req_item.org_id, req_item.request_id)] = deepcopy(req_item)
            self._events.setdefault(req_item.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def update_request(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            existing = self._requests.get((req_item.org_id, req_item.request_id))
            if (
                existing is None
                or existing.status != "OPEN"
                or existing.version != expected_version
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Request version or status conflict.")
            self._requests[(req_item.org_id, req_item.request_id)] = deepcopy(req_item)
            self._events.setdefault(req_item.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def list_trips(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgTripRecord]:
        with self._lock:
            out = [
                deepcopy(t)
                for (oid, _), t in self._trips.items()
                if oid == org_id and (shelter_id is None or t.shelter_id == shelter_id)
            ]
            out.sort(key=lambda item: (item.created_at, item.trip_id), reverse=True)
            return out

    def get_trip(self, org_id: str, trip_id: str) -> OrgTripRecord | None:
        with self._lock:
            t = self._trips.get((org_id, trip_id))
            return deepcopy(t) if t is not None else None

    def create_trip(
        self,
        trip: OrgTripRecord,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            if (trip.org_id, trip.trip_id) in self._trips or req_k in self._idempotency:
                raise TransactionConflictError("Trip or idempotency record already exists.")
            for line in trip.lines:
                inv = self._inventory.get((trip.org_id, trip.hub_id, line["variant"]))
                if inv is None or inv.usable < line["quantity"]:
                    raise TransactionConflictError("Insufficient usable inventory for trip reservation.")
            if updated_request is not None:
                cur_req = self._requests.get((trip.org_id, updated_request.request_id))
                if (
                    cur_req is None
                    or cur_req.status != "OPEN"
                    or cur_req.version != expected_request_version
                ):
                    raise TransactionConflictError("Linked shelter request version or status conflict.")
            # Apply atomic mutations
            for line in trip.lines:
                inv_k = (trip.org_id, trip.hub_id, line["variant"])
                inv = self._inventory[inv_k]
                inv.usable -= line["quantity"]
                inv.reserved += line["quantity"]
                inv.updated_at = trip.updated_at
            if updated_request is not None:
                self._requests[(trip.org_id, updated_request.request_id)] = deepcopy(updated_request)
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def list_events(self, org_id: str) -> list[dict[str, Any]]:
        with self._lock:
            evts = [e.to_dict() for e in self._events.get(org_id, [])]
            evts.sort(key=lambda item: (item["epochMs"], item["eventId"]))
            return evts

    def cancel_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur_trip = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur_trip is None
                or cur_trip.status not in ("RESERVED", "OPEN", "CLAIMED")
                or cur_trip.version != expected_version
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip cannot be cancelled in its current state.")
            for line in trip.lines:
                inv = self._inventory.get((trip.org_id, trip.hub_id, line["variant"]))
                if inv is None or inv.reserved < line["quantity"]:
                    raise TransactionConflictError("Reserved inventory invariant violation.")
            if updated_request is not None:
                cur_req = self._requests.get((trip.org_id, updated_request.request_id))
                if cur_req is None or cur_req.version != expected_request_version:
                    raise TransactionConflictError("Linked shelter request version conflict.")
            for line in trip.lines:
                inv_k = (trip.org_id, trip.hub_id, line["variant"])
                inv = self._inventory[inv_k]
                inv.reserved -= line["quantity"]
                inv.usable += line["quantity"]
                inv.updated_at = trip.updated_at
            if updated_request is not None:
                self._requests[(trip.org_id, updated_request.request_id)] = deepcopy(updated_request)
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def update_request_with_trips(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        revised_trips: list[tuple[OrgTripRecord, int, OrgEventRecord]],
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            existing = self._requests.get((req_item.org_id, req_item.request_id))
            if (
                existing is None
                or existing.status != "OPEN"
                or existing.version != expected_version
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Request version or status conflict.")
            for r_trip, exp_t_ver, _ in revised_trips:
                cur_t = self._trips.get((r_trip.org_id, r_trip.trip_id))
                if cur_t is None or cur_t.version != exp_t_ver or cur_t.status not in ("IN_TRANSIT", "RETURN_DUE"):
                    raise TransactionConflictError("Linked trip version or status conflict.")
            self._requests[(req_item.org_id, req_item.request_id)] = deepcopy(req_item)
            self._events.setdefault(req_item.org_id, []).append(deepcopy(event))
            for r_trip, _, t_evt in revised_trips:
                self._trips[(r_trip.org_id, r_trip.trip_id)] = deepcopy(r_trip)
                self._events.setdefault(r_trip.org_id, []).append(deepcopy(t_evt))
            self._idempotency[req_k] = deepcopy(req_record)

    def claim_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status not in ("RESERVED", "OPEN")
                or cur.claimed_by is not None
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip is already claimed or not claimable.")
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def pickup_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status != "CLAIMED"
                or cur.claimed_by != trip.claimed_by
                or (cur.claim_expires_epoch is not None and now_epoch >= cur.claim_expires_epoch)
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip claim expired or invalid pickup state.")
            for line in trip.lines:
                inv = self._inventory.get((trip.org_id, trip.hub_id, line["variant"]))
                if inv is None or inv.reserved < line["quantity"]:
                    raise TransactionConflictError("Insufficient reserved inventory for pickup.")
            for line in trip.lines:
                inv = self._inventory[(trip.org_id, trip.hub_id, line["variant"])]
                inv.reserved -= line["quantity"]
                inv.in_transit += line["quantity"]
                inv.updated_at = trip.updated_at
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def release_expired_claim(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status != "CLAIMED"
                or cur.claim_expires_epoch is None
                or now_epoch < cur.claim_expires_epoch
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip claim is not expired or not in CLAIMED state.")
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def revise_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status not in ("IN_TRANSIT", "RETURN_DUE")
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip cannot be revised in its current state.")
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def acknowledge_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.instruction_revision != trip.acknowledged_revision
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Stale instruction revision or concurrent trip update.")
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def deliver_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status not in ("IN_TRANSIT", "RETURN_DUE")
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip cannot be delivered in its current state.")
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def receipt_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status != "DELIVERED_PENDING_RECEIPT"
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip is not awaiting shelter receipt.")
            for line in trip.lines:
                acc = int(line.get("accepted", 0))
                if acc > 0:
                    inv = self._inventory.get((trip.org_id, trip.hub_id, line["variant"]))
                    if inv is None or inv.in_transit < acc:
                        raise TransactionConflictError("In-transit inventory invariant violation on receipt.")
            if updated_request is not None:
                cur_req = self._requests.get((trip.org_id, updated_request.request_id))
                if cur_req is None or cur_req.version != expected_request_version:
                    raise TransactionConflictError("Linked shelter request version conflict.")
            for line in trip.lines:
                acc = int(line.get("accepted", 0))
                if acc > 0:
                    inv = self._inventory[(trip.org_id, trip.hub_id, line["variant"])]
                    inv.in_transit -= acc
                    inv.updated_at = trip.updated_at
            if updated_request is not None:
                self._requests[(trip.org_id, updated_request.request_id)] = deepcopy(updated_request)
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)

    def reconcile_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        with self._lock:
            req_k = (req_record.scope_pk, req_record.uid, req_record.op, req_record.key)
            cur = self._trips.get((trip.org_id, trip.trip_id))
            if (
                cur is None
                or cur.version != expected_version
                or cur.status != "DISPUTED_PENDING_RECONCILIATION"
                or req_k in self._idempotency
            ):
                raise TransactionConflictError("Trip is not awaiting reconciliation.")
            for line in trip.lines:
                u = int(line.get("reconciledUsable", 0))
                q = int(line.get("reconciledQuarantined", 0))
                w = int(line.get("reconciledWrittenOff", 0))
                tot = u + q + w
                if tot > 0:
                    inv = self._inventory.get((trip.org_id, trip.hub_id, line["variant"]))
                    if inv is None or inv.in_transit < tot:
                        raise TransactionConflictError("In-transit inventory invariant violation on reconcile.")
            for line in trip.lines:
                u = int(line.get("reconciledUsable", 0))
                q = int(line.get("reconciledQuarantined", 0))
                w = int(line.get("reconciledWrittenOff", 0))
                tot = u + q + w
                if tot > 0:
                    inv = self._inventory[(trip.org_id, trip.hub_id, line["variant"])]
                    inv.in_transit -= tot
                    inv.usable += u
                    inv.quarantined += q
                    inv.written_off += w
                    inv.updated_at = trip.updated_at
            self._trips[(trip.org_id, trip.trip_id)] = deepcopy(trip)
            self._events.setdefault(trip.org_id, []).append(deepcopy(event))
            self._idempotency[req_k] = deepcopy(req_record)


class DynamoDBOrgRepository:
    """DynamoDB single-table organization repository sharing RoundsTable."""

    def __init__(self, table_name: str, client: Any) -> None:
        self._table_name = table_name
        self._client = client
        self._ser = TypeSerializer()
        self._deser = TypeDeserializer()

    def _to_av(self, item: dict[str, Any]) -> dict[str, Any]:
        return {k: self._ser.serialize(v) for k, v in item.items()}

    def _from_av(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {k: self._deser.deserialize(v) for k, v in raw.items()}

    def _transact(self, items: list[dict[str, Any]]) -> None:
        try:
            self._client.transact_write_items(TransactItems=items)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code == "TransactionCanceledException":
                raise TransactionConflictError("Conditional organization transaction failed.") from exc
            raise

    def get_idempotency(
        self, scope_pk: str, uid: str, op: str, key: str
    ) -> OrgIdempotencyRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": scope_pk, "SK": _req_sk(uid, op, key)}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        if not raw:
            return None
        d = self._from_av(raw)
        return OrgIdempotencyRecord(
            scope_pk=scope_pk,
            uid=d["uid"],
            op=d["op"],
            key=d["key"],
            fingerprint=d["fingerprint"],
            status_code=int(d["statusCode"]),
            body=_restore_response_numbers(d["body"]),
            ttl_epoch=int(d["ttlEpoch"]),
        )

    def _req_put(self, req_record: OrgIdempotencyRecord) -> dict[str, Any]:
        item = {
            "PK": req_record.scope_pk,
            "SK": _req_sk(req_record.uid, req_record.op, req_record.key),
            "uid": req_record.uid,
            "op": req_record.op,
            "key": req_record.key,
            "fingerprint": req_record.fingerprint,
            "statusCode": req_record.status_code,
            "body": req_record.body,
            "ttlEpoch": req_record.ttl_epoch,
        }
        return {
            "Put": {
                "TableName": self._table_name,
                "Item": self._to_av(item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        }

    def list_user_workspaces(self, uid: str) -> list[dict[str, Any]]:
        resp = self._client.query(
            TableName=self._table_name,
            KeyConditionExpression="PK = :pk AND begins_with(SK, :prefix)",
            ExpressionAttributeValues=self._to_av({":pk": _user_pk(uid), ":prefix": "ORG#"}),
            ConsistentRead=True,
        )
        out: list[dict[str, Any]] = []
        for raw in resp.get("Items", []):
            d = self._from_av(raw)
            if d.get("status") == "ACTIVE":
                item: dict[str, Any] = {
                    "orgId": d["orgId"],
                    "name": d["orgName"],
                    "role": d["role"],
                    "status": d["status"],
                    "locationIds": list(d.get("locationIds") or []),
                }
                if "shelterId" in d:
                    item["shelterId"] = d["shelterId"]
                out.append(item)
        out.sort(key=lambda x: x["orgId"])
        return out

    def get_workspace(self, org_id: str) -> OrgWorkspaceRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": "META"}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        return OrgWorkspaceRecord.from_dict(self._from_av(raw)) if raw else None

    def get_member(self, org_id: str, uid: str) -> OrgMemberRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": _mem_sk(uid)}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        return OrgMemberRecord.from_dict(self._from_av(raw)) if raw else None

    def list_members(self, org_id: str) -> list[OrgMemberRecord]:
        resp = self._client.query(
            TableName=self._table_name,
            KeyConditionExpression="PK = :pk AND begins_with(SK, :prefix)",
            ExpressionAttributeValues=self._to_av({":pk": _org_pk(org_id), ":prefix": "MEM#"}),
            ConsistentRead=True,
        )
        items = [OrgMemberRecord.from_dict(self._from_av(r)) for r in resp.get("Items", [])]
        items.sort(key=lambda m: (m.email, m.uid))
        return items

    def get_invite_by_token_hash(self, token_hash: str) -> OrgInviteRecord | None:
        tok_resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _inv_tok_pk(token_hash), "SK": "META"}),
            ConsistentRead=True,
        )
        tok_raw = tok_resp.get("Item")
        if not tok_raw:
            return None
        tok_d = self._from_av(tok_raw)
        inv_resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(tok_d["orgId"]), "SK": _invite_sk(tok_d["inviteId"])}),
            ConsistentRead=True,
        )
        inv_raw = inv_resp.get("Item")
        return OrgInviteRecord.from_dict(self._from_av(inv_raw)) if inv_raw else None

    def _user_index_item(self, org_name: str, member: OrgMemberRecord) -> dict[str, Any]:
        item: dict[str, Any] = {
            "PK": _user_pk(member.uid),
            "SK": _org_pk(member.org_id),
            "uid": member.uid,
            "orgId": member.org_id,
            "orgName": org_name,
            "role": member.role,
            "status": member.status,
            "locationIds": list(member.location_ids),
            "updatedAt": member.updated_at,
        }
        if member.shelter_id is not None:
            item["shelterId"] = member.shelter_id
        return item

    def create_workspace(
        self,
        workspace: OrgWorkspaceRecord,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        ws_item = workspace.to_dict()
        ws_item["PK"] = _org_pk(workspace.org_id)
        ws_item["SK"] = "META"

        mem_item = member.to_dict()
        mem_item["PK"] = _org_pk(workspace.org_id)
        mem_item["SK"] = _mem_sk(member.uid)

        idx_item = self._user_index_item(workspace.name, member)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(ws_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                {"Put": {"TableName": self._table_name, "Item": self._to_av(mem_item)}},
                {"Put": {"TableName": self._table_name, "Item": self._to_av(idx_item)}},
                self._req_put(req_record),
            ]
        )

    def create_invite(
        self,
        actor_uid: str,
        invite: OrgInviteRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        inv_item = invite.to_dict()
        inv_item["PK"] = _org_pk(invite.org_id)
        inv_item["SK"] = _invite_sk(invite.invite_id)

        tok_item = {
            "PK": _inv_tok_pk(invite.token_hash),
            "SK": "META",
            "orgId": invite.org_id,
            "inviteId": invite.invite_id,
            "ttlEpoch": invite.ttl_epoch,
        }
        self._transact(
            [
                {
                    "ConditionCheck": {
                        "TableName": self._table_name,
                        "Key": self._to_av({"PK": _org_pk(invite.org_id), "SK": _mem_sk(actor_uid)}),
                        "ConditionExpression": "#s = :active",
                        "ExpressionAttributeNames": {"#s": "status"},
                        "ExpressionAttributeValues": self._to_av({":active": "ACTIVE"}),
                    }
                },
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(inv_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(tok_item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                self._req_put(req_record),
            ]
        )

    def accept_invite(
        self,
        invite: OrgInviteRecord,
        member: OrgMemberRecord,
        now_epoch: int,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        mem_item = member.to_dict()
        mem_item["PK"] = _org_pk(invite.org_id)
        mem_item["SK"] = _mem_sk(member.uid)
        idx_item = self._user_index_item(invite.org_name, member)
        self._transact(
            [
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": self._to_av({"PK": _org_pk(invite.org_id), "SK": _invite_sk(invite.invite_id)}),
                        "UpdateExpression": "SET usedAt = :usedAt, usedBy = :usedBy",
                        "ConditionExpression": (
                            "attribute_exists(PK) AND attribute_not_exists(usedAt) "
                            "AND ttlEpoch > :now AND email = :email"
                        ),
                        "ExpressionAttributeValues": self._to_av(
                            {
                                ":usedAt": member.updated_at,
                                ":usedBy": member.uid,
                                ":now": now_epoch,
                                ":email": member.email,
                            }
                        ),
                    }
                },
                {"Put": {"TableName": self._table_name, "Item": self._to_av(mem_item)}},
                {"Put": {"TableName": self._table_name, "Item": self._to_av(idx_item)}},
                self._req_put(req_record),
            ]
        )

    def update_member(
        self,
        actor_uid: str,
        member: OrgMemberRecord,
        req_record: OrgIdempotencyRecord,
        *,
        expected_member: OrgMemberRecord,
        remaining_organizer_uid: str | None,
    ) -> None:
        if actor_uid == member.uid and expected_member.status != "ACTIVE":
            raise TransactionConflictError("Member update precondition failed.")
        ws = self.get_workspace(member.org_id)
        org_name = ws.name if ws is not None else ""
        mem_item = member.to_dict()
        mem_item["PK"] = _org_pk(member.org_id)
        mem_item["SK"] = _mem_sk(member.uid)
        idx_item = self._user_index_item(org_name, member)
        member_put = {
            "TableName": self._table_name,
            "Item": self._to_av(mem_item),
            "ConditionExpression": "#role = :role AND #state = :state",
            "ExpressionAttributeNames": {"#role": "role", "#state": "status"},
            "ExpressionAttributeValues": self._to_av({
                ":role": expected_member.role, ":state": expected_member.status,
            }),
        }
        items = [
            {"Put": member_put},
            {"Put": {"TableName": self._table_name, "Item": self._to_av(idx_item)}},
            self._req_put(req_record),
        ]
        if actor_uid not in (member.uid, remaining_organizer_uid):
            items.append({
                "ConditionCheck": {
                    "TableName": self._table_name,
                    "Key": self._to_av({"PK": _org_pk(member.org_id), "SK": _mem_sk(actor_uid)}),
                    "ConditionExpression": "#state = :active",
                    "ExpressionAttributeNames": {"#state": "status"},
                    "ExpressionAttributeValues": self._to_av({":active": "ACTIVE"}),
                }
            })
        if remaining_organizer_uid is not None:
            items.append({
                "ConditionCheck": {
                    "TableName": self._table_name,
                    "Key": self._to_av({"PK": _org_pk(member.org_id), "SK": _mem_sk(remaining_organizer_uid)}),
                    "ConditionExpression": "#role = :organizer AND #state = :active",
                    "ExpressionAttributeNames": {"#role": "role", "#state": "status"},
                    "ExpressionAttributeValues": self._to_av({":organizer": "organizer", ":active": "ACTIVE"}),
                }
            })
        self._transact(items)

    def _evt_put(self, event: OrgEventRecord) -> dict[str, Any]:
        item = event.to_dict()
        item["PK"] = _org_pk(event.org_id)
        item["SK"] = _evt_sk(event.epoch_ms, event.event_id)
        return {
            "Put": {
                "TableName": self._table_name,
                "Item": self._to_av(item),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        }

    def _query_org_prefix(self, org_id: str, sk_prefix: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        kwargs: dict[str, Any] = {
            "TableName": self._table_name,
            "KeyConditionExpression": "PK = :pk AND begins_with(SK, :prefix)",
            "ExpressionAttributeValues": self._to_av(
                {":pk": _org_pk(org_id), ":prefix": sk_prefix}
            ),
            "ConsistentRead": True,
        }
        while True:
            resp = self._client.query(**kwargs)
            for raw in resp.get("Items", []):
                items.append(self._from_av(raw))
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            kwargs["ExclusiveStartKey"] = last_key
        return items

    def list_locations(self, org_id: str) -> list[OrgLocationRecord]:
        rows = self._query_org_prefix(org_id, "LOC#")
        out = [OrgLocationRecord.from_dict(r) for r in rows]
        out.sort(key=lambda item: (item.created_at, item.location_id))
        return out

    def get_location(self, org_id: str, location_id: str) -> OrgLocationRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": _loc_sk(location_id)}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        return OrgLocationRecord.from_dict(self._from_av(raw)) if raw else None

    def create_location(
        self,
        location: OrgLocationRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        item = location.to_dict()
        if location.lat is not None:
            item["lat"] = Decimal(str(location.lat))
        if location.lon is not None:
            item["lon"] = Decimal(str(location.lon))
        item["PK"] = _org_pk(location.org_id)
        item["SK"] = _loc_sk(location.location_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def list_inventory(
        self, org_id: str, location_id: str | None = None
    ) -> list[OrgInventoryRecord]:
        prefix = f"INV#{location_id}#" if location_id else "INV#"
        rows = self._query_org_prefix(org_id, prefix)
        out = [OrgInventoryRecord.from_dict(r) for r in rows]
        out.sort(key=lambda item: (item.location_id, item.variant))
        return out

    def record_intake(
        self,
        *,
        org_id: str,
        location_id: str,
        location_name: str,
        variant: str,
        condition: str,
        quantity: int,
        updated_at: str,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> OrgInventoryRecord:
        if condition == "damaged":
            update_expr = (
                "SET orgId = :oid, locationId = :lid, locationName = :lname, variant = :var, "
                "updatedAt = :now, usable = if_not_exists(usable, :z), "
                "reserved = if_not_exists(reserved, :z), inTransit = if_not_exists(inTransit, :z), "
                "quarantined = if_not_exists(quarantined, :z) + :q, "
                "writtenOff = if_not_exists(writtenOff, :z)"
            )
        else:
            update_expr = (
                "SET orgId = :oid, locationId = :lid, locationName = :lname, variant = :var, "
                "updatedAt = :now, usable = if_not_exists(usable, :z) + :q, "
                "reserved = if_not_exists(reserved, :z), inTransit = if_not_exists(inTransit, :z), "
                "quarantined = if_not_exists(quarantined, :z), "
                "writtenOff = if_not_exists(writtenOff, :z)"
            )
        self._transact(
            [
                {
                    "ConditionCheck": {
                        "TableName": self._table_name,
                        "Key": self._to_av({"PK": _org_pk(org_id), "SK": _loc_sk(location_id)}),
                        "ConditionExpression": "attribute_exists(PK)",
                    }
                },
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": self._to_av(
                            {"PK": _org_pk(org_id), "SK": _inv_sk(location_id, variant)}
                        ),
                        "UpdateExpression": update_expr,
                        "ExpressionAttributeValues": self._to_av(
                            {
                                ":oid": org_id,
                                ":lid": location_id,
                                ":lname": location_name,
                                ":var": variant,
                                ":now": updated_at,
                                ":z": 0,
                                ":q": quantity,
                            }
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": _inv_sk(location_id, variant)}),
            ConsistentRead=True,
        )
        return OrgInventoryRecord.from_dict(self._from_av(resp["Item"]))

    def list_requests(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgRequestRecord]:
        rows = self._query_org_prefix(org_id, "SHREQ#")
        out = [
            OrgRequestRecord.from_dict(r)
            for r in rows
            if shelter_id is None or r.get("shelterId") == shelter_id
        ]
        out.sort(key=lambda item: (item.created_at, item.request_id), reverse=True)
        return out

    def get_request(self, org_id: str, request_id: str) -> OrgRequestRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": _shreq_sk(request_id)}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        return OrgRequestRecord.from_dict(self._from_av(raw)) if raw else None

    def create_request(
        self,
        req_item: OrgRequestRecord,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        item = req_item.to_dict()
        item["PK"] = _org_pk(req_item.org_id)
        item["SK"] = _shreq_sk(req_item.request_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(item),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def update_request(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        item = req_item.to_dict()
        item["PK"] = _org_pk(req_item.org_id)
        item["SK"] = _shreq_sk(req_item.request_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND #st = :open",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":open": "OPEN"}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def list_trips(
        self, org_id: str, shelter_id: str | None = None
    ) -> list[OrgTripRecord]:
        rows = self._query_org_prefix(org_id, "TRIP#")
        out = [
            OrgTripRecord.from_dict(r)
            for r in rows
            if shelter_id is None or r.get("shelterId") == shelter_id
        ]
        out.sort(key=lambda item: (item.created_at, item.trip_id), reverse=True)
        return out

    def get_trip(self, org_id: str, trip_id: str) -> OrgTripRecord | None:
        resp = self._client.get_item(
            TableName=self._table_name,
            Key=self._to_av({"PK": _org_pk(org_id), "SK": _trip_sk(trip_id)}),
            ConsistentRead=True,
        )
        raw = resp.get("Item")
        return OrgTripRecord.from_dict(self._from_av(raw)) if raw else None

    def create_trip(
        self,
        trip: OrgTripRecord,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        tx_items: list[dict[str, Any]] = []
        for line in trip.lines:
            tx_items.append(
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": self._to_av(
                            {
                                "PK": _org_pk(trip.org_id),
                                "SK": _inv_sk(trip.hub_id, line["variant"]),
                            }
                        ),
                        "ConditionExpression": "attribute_exists(PK) AND usable >= :q",
                        "UpdateExpression": "SET usable = usable - :q, reserved = reserved + :q, updatedAt = :now",
                        "ExpressionAttributeValues": self._to_av(
                            {":q": line["quantity"], ":now": trip.updated_at}
                        ),
                    }
                }
            )
        trip_item = trip.to_dict()
        trip_item["PK"] = _org_pk(trip.org_id)
        trip_item["SK"] = _trip_sk(trip.trip_id)
        tx_items.append(
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(trip_item),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            }
        )
        if updated_request is not None:
            req_item = updated_request.to_dict()
            req_item["PK"] = _org_pk(trip.org_id)
            req_item["SK"] = _shreq_sk(updated_request.request_id)
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(req_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND #st = :open",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_request_version, ":open": "OPEN"}
                        ),
                    }
                }
            )
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)
    def cancel_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        tx_items: list[dict[str, Any]] = []
        for line in trip.lines:
            tx_items.append(
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": self._to_av(
                            {
                                "PK": _org_pk(trip.org_id),
                                "SK": _inv_sk(trip.hub_id, line["variant"]),
                            }
                        ),
                        "ConditionExpression": "attribute_exists(PK) AND reserved >= :q",
                        "UpdateExpression": "SET reserved = reserved - :q, usable = usable + :q, updatedAt = :now",
                        "ExpressionAttributeValues": self._to_av(
                            {":q": line["quantity"], ":now": trip.updated_at}
                        ),
                    }
                }
            )
        trip_item = trip.to_dict()
        trip_item["PK"] = _org_pk(trip.org_id)
        trip_item["SK"] = _trip_sk(trip.trip_id)
        tx_items.append(
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(trip_item),
                    "ConditionExpression": "attribute_exists(PK) AND version = :ev AND (#st = :res OR #st = :open OR #st = :clm)",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": self._to_av(
                        {":ev": expected_version, ":res": "RESERVED", ":open": "OPEN", ":clm": "CLAIMED"}
                    ),
                }
            }
        )
        if updated_request is not None:
            req_item = updated_request.to_dict()
            req_item["PK"] = _org_pk(trip.org_id)
            req_item["SK"] = _shreq_sk(updated_request.request_id)
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(req_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev",
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_request_version}
                        ),
                    }
                }
            )
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)

    def update_request_with_trips(
        self,
        req_item: OrgRequestRecord,
        expected_version: int,
        revised_trips: list[tuple[OrgTripRecord, int, OrgEventRecord]],
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        item = req_item.to_dict()
        item["PK"] = _org_pk(req_item.org_id)
        item["SK"] = _shreq_sk(req_item.request_id)
        tx_items: list[dict[str, Any]] = [
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(item),
                    "ConditionExpression": "attribute_exists(PK) AND version = :ev AND #st = :open",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": self._to_av(
                        {":ev": expected_version, ":open": "OPEN"}
                    ),
                }
            }
        ]
        for r_trip, exp_t_ver, t_evt in revised_trips:
            t_item = r_trip.to_dict()
            t_item["PK"] = _org_pk(r_trip.org_id)
            t_item["SK"] = _trip_sk(r_trip.trip_id)
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND (#st = :it OR #st = :rd)",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": exp_t_ver, ":it": "IN_TRANSIT", ":rd": "RETURN_DUE"}
                        ),
                    }
                }
            )
            tx_items.append(self._evt_put(t_evt))
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)

    def claim_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": (
                            "attribute_exists(PK) AND version = :ev "
                            "AND (#st = :res OR #st = :open) AND attribute_not_exists(claimedBy)"
                        ),
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":res": "RESERVED", ":open": "OPEN"}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def pickup_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        tx_items: list[dict[str, Any]] = []
        for line in trip.lines:
            tx_items.append(
                {
                    "Update": {
                        "TableName": self._table_name,
                        "Key": self._to_av(
                            {"PK": _org_pk(trip.org_id), "SK": _inv_sk(trip.hub_id, line["variant"])}
                        ),
                        "ConditionExpression": "attribute_exists(PK) AND reserved >= :q",
                        "UpdateExpression": "SET reserved = reserved - :q, inTransit = inTransit + :q, updatedAt = :now",
                        "ExpressionAttributeValues": self._to_av(
                            {":q": line["quantity"], ":now": trip.updated_at}
                        ),
                    }
                }
            )
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        tx_items.append(
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(t_item),
                    "ConditionExpression": (
                        "attribute_exists(PK) AND version = :ev AND #st = :clm "
                        "AND claimedBy = :uid AND claimExpiresEpoch > :now"
                    ),
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": self._to_av(
                        {
                            ":ev": expected_version,
                            ":clm": "CLAIMED",
                            ":uid": trip.claimed_by,
                            ":now": now_epoch,
                        }
                    ),
                }
            }
        )
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)

    def release_expired_claim(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        now_epoch: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": (
                            "attribute_exists(PK) AND version = :ev AND #st = :clm "
                            "AND claimExpiresEpoch <= :now"
                        ),
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":clm": "CLAIMED", ":now": now_epoch}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def revise_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND (#st = :it OR #st = :rd)",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":it": "IN_TRANSIT", ":rd": "RETURN_DUE"}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def acknowledge_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND instructionRevision = :irev",
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":irev": trip.acknowledged_revision}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def list_events(self, org_id: str) -> list[dict[str, Any]]:
        rows = self._query_org_prefix(org_id, "ORG_EVT#")
        out = [
            {
                "orgId": r["orgId"],
                "eventId": r["eventId"],
                "epochMs": int(r["epochMs"]),
                "at": r["at"],
                "actorUid": r["actorUid"],
                "kind": r["kind"],
                "subject": r["subject"],
                "details": r["details"],
            }
            for r in rows
        ]
        out.sort(key=lambda item: (item["epochMs"], item["eventId"]))
        return out

    def deliver_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        self._transact(
            [
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(t_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev AND (#st = :it OR #st = :rd)",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_version, ":it": "IN_TRANSIT", ":rd": "RETURN_DUE"}
                        ),
                    }
                },
                self._evt_put(event),
                self._req_put(req_record),
            ]
        )

    def receipt_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        updated_request: OrgRequestRecord | None,
        expected_request_version: int | None,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        tx_items: list[dict[str, Any]] = []
        for line in trip.lines:
            acc = int(line.get("accepted", 0))
            if acc > 0:
                tx_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": self._to_av(
                                {"PK": _org_pk(trip.org_id), "SK": _inv_sk(trip.hub_id, line["variant"])}
                            ),
                            "ConditionExpression": "attribute_exists(PK) AND inTransit >= :acc",
                            "UpdateExpression": "SET inTransit = inTransit - :acc, updatedAt = :now",
                            "ExpressionAttributeValues": self._to_av(
                                {":acc": acc, ":now": trip.updated_at}
                            ),
                        }
                    }
                )
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        tx_items.append(
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(t_item),
                    "ConditionExpression": "attribute_exists(PK) AND version = :ev AND #st = :dpr",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": self._to_av(
                        {":ev": expected_version, ":dpr": "DELIVERED_PENDING_RECEIPT"}
                    ),
                }
            }
        )
        if updated_request is not None:
            req_item = updated_request.to_dict()
            req_item["PK"] = _org_pk(trip.org_id)
            req_item["SK"] = _shreq_sk(updated_request.request_id)
            tx_items.append(
                {
                    "Put": {
                        "TableName": self._table_name,
                        "Item": self._to_av(req_item),
                        "ConditionExpression": "attribute_exists(PK) AND version = :ev",
                        "ExpressionAttributeValues": self._to_av(
                            {":ev": expected_request_version}
                        ),
                    }
                }
            )
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)

    def reconcile_trip(
        self,
        trip: OrgTripRecord,
        expected_version: int,
        event: OrgEventRecord,
        req_record: OrgIdempotencyRecord,
    ) -> None:
        tx_items: list[dict[str, Any]] = []
        for line in trip.lines:
            u = int(line.get("reconciledUsable", 0))
            q = int(line.get("reconciledQuarantined", 0))
            w = int(line.get("reconciledWrittenOff", 0))
            tot = u + q + w
            if tot > 0:
                tx_items.append(
                    {
                        "Update": {
                            "TableName": self._table_name,
                            "Key": self._to_av(
                                {"PK": _org_pk(trip.org_id), "SK": _inv_sk(trip.hub_id, line["variant"])}
                            ),
                            "ConditionExpression": "attribute_exists(PK) AND inTransit >= :tot",
                            "UpdateExpression": (
                                "SET inTransit = inTransit - :tot, usable = usable + :u, "
                                "quarantined = quarantined + :q, writtenOff = writtenOff + :w, updatedAt = :now"
                            ),
                            "ExpressionAttributeValues": self._to_av(
                                {":tot": tot, ":u": u, ":q": q, ":w": w, ":now": trip.updated_at}
                            ),
                        }
                    }
                )
        t_item = trip.to_dict()
        t_item["PK"] = _org_pk(trip.org_id)
        t_item["SK"] = _trip_sk(trip.trip_id)
        tx_items.append(
            {
                "Put": {
                    "TableName": self._table_name,
                    "Item": self._to_av(t_item),
                    "ConditionExpression": "attribute_exists(PK) AND version = :ev AND #st = :disp",
                    "ExpressionAttributeNames": {"#st": "status"},
                    "ExpressionAttributeValues": self._to_av(
                        {":ev": expected_version, ":disp": "DISPUTED_PENDING_RECONCILIATION"}
                    ),
                }
            }
        )
        tx_items.append(self._evt_put(event))
        tx_items.append(self._req_put(req_record))
        self._transact(tx_items)
