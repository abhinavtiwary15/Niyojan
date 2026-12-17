"""Domain state types, error classes, and stock/aggregate invariants."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

MAX_STATE_BYTES = 250 * 1024  # 250 KiB cap per Engineering Plan Section 3
ACTIVE_LOAD_STATUSES = frozenset({"OPEN", "CLAIMED", "OUT", "RETURN_DUE"})
TERMINAL_LOAD_STATUSES = frozenset({"CLOSED", "CANCELLED"})
DEFAULT_POLICY_WEIGHTS: dict[str, int] = {"1": 3, "2": 2, "3": 1}
PACK_SIZES: dict[str, int] = {"blankets": 1, "hygiene_kits": 5}


@dataclass
class PolicyConfig:
    capacity: int | None = None
    weights: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_POLICY_WEIGHTS))

    def weight_for(self, priority: int) -> int:
        return self.weights[str(priority)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "capacity": self.capacity,
            "weights": {k: self.weights[k] for k in ("1", "2", "3")},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "PolicyConfig":
        if not data:
            return cls()
        raw_cap = data.get("capacity")
        capacity = int(raw_cap) if raw_cap is not None else None
        raw_weights = data.get("weights") or DEFAULT_POLICY_WEIGHTS
        weights = {k: int(raw_weights.get(k, DEFAULT_POLICY_WEIGHTS[k])) for k in ("1", "2", "3")}
        return cls(capacity=capacity, weights=weights)


class DomainError(Exception):
    """Expected domain or validation rejection mapped to an HTTP status."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class InvariantViolation(Exception):
    """Internal invariant failure that must abort the transaction (500 INTERNAL)."""


@dataclass
class SiteState:
    site: str
    need: int
    minimum: int
    priority: int
    confirmed_at: str
    delivered: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "site": self.site,
            "need": self.need,
            "minimum": self.minimum,
            "priority": self.priority,
            "confirmedAt": self.confirmed_at,
            "delivered": self.delivered,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SiteState":
        return cls(
            site=data["site"],
            need=int(data["need"]),
            minimum=int(data["minimum"]),
            priority=int(data["priority"]),
            confirmed_at=data["confirmedAt"],
            delivered=int(data["delivered"]),
        )


@dataclass
class LoadState:
    load_id: str
    site: str
    status: str
    owner: str
    revision: int
    units: int
    to_deliver: int
    to_return: int
    instruction_revision: int | None = None
    acknowledged_revision: int | None = None
    acknowledged_by: str | None = None
    acknowledged_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "loadId": self.load_id,
            "site": self.site,
            "status": self.status,
            "owner": self.owner,
            "revision": self.revision,
            "units": self.units,
            "toDeliver": self.to_deliver,
            "toReturn": self.to_return,
        }
        if self.instruction_revision is not None:
            out["instructionRevision"] = self.instruction_revision
        if self.acknowledged_revision is not None:
            out["acknowledgedRevision"] = self.acknowledged_revision
        if self.acknowledged_by is not None:
            out["acknowledgedBy"] = self.acknowledged_by
        if self.acknowledged_at is not None:
            out["acknowledgedAt"] = self.acknowledged_at
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LoadState":
        raw_inst = data.get("instructionRevision")
        raw_ack = data.get("acknowledgedRevision")
        return cls(
            load_id=data["loadId"],
            site=data["site"],
            status=data["status"],
            owner=data["owner"],
            revision=int(data["revision"]),
            units=int(data["units"]),
            to_deliver=int(data["toDeliver"]),
            to_return=int(data["toReturn"]),
            instruction_revision=int(raw_inst) if raw_inst is not None else None,
            acknowledged_revision=int(raw_ack) if raw_ack is not None else None,
            acknowledged_by=data.get("acknowledgedBy"),
            acknowledged_at=data.get("acknowledgedAt"),
        )


@dataclass
class RoundState:
    round_id: str
    schema_version: int
    version: int
    received: int
    available: int
    sites: dict[str, SiteState]
    loads: dict[str, LoadState]
    creation_fingerprint: str
    expires_at: str
    ttl_epoch: int
    role_digests: dict[str, str]
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    resource_type: str = "blankets"
    pack_size: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "roundId": self.round_id,
            "schemaVersion": self.schema_version,
            "version": self.version,
            "received": self.received,
            "available": self.available,
            "sites": {k: v.to_dict() for k, v in sorted(self.sites.items())},
            "loads": {k: v.to_dict() for k, v in sorted(self.loads.items())},
            "creationFingerprint": self.creation_fingerprint,
            "expiresAt": self.expires_at,
            "ttlEpoch": self.ttl_epoch,
            "roleDigests": dict(self.role_digests),
            "policy": self.policy.to_dict(),
            "resourceType": self.resource_type,
            "packSize": self.pack_size,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoundState":
        resource_type = str(data.get("resourceType", "blankets"))
        pack_size = int(data.get("packSize", PACK_SIZES.get(resource_type, 1)))
        return cls(
            round_id=data["roundId"],
            schema_version=int(data["schemaVersion"]),
            version=int(data["version"]),
            received=int(data["received"]),
            available=int(data["available"]),
            sites={k: SiteState.from_dict(v) for k, v in data["sites"].items()},
            loads={k: LoadState.from_dict(v) for k, v in data["loads"].items()},
            creation_fingerprint=data["creationFingerprint"],
            expires_at=data["expiresAt"],
            ttl_epoch=int(data["ttlEpoch"]),
            role_digests=dict(data["roleDigests"]),
            policy=PolicyConfig.from_dict(data.get("policy")),
            resource_type=resource_type,
            pack_size=pack_size,
        )


@dataclass
class ProposalLine:
    site: str
    before: int
    after: int
    remaining: int
    short_by: int
    reason: str
    blockers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "site": self.site,
            "before": self.before,
            "after": self.after,
            "remaining": self.remaining,
            "shortBy": self.short_by,
            "reason": self.reason,
            "blockers": list(self.blockers),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProposalLine":
        return cls(
            site=data["site"],
            before=int(data["before"]),
            after=int(data["after"]),
            remaining=int(data["remaining"]),
            short_by=int(data["shortBy"]),
            reason=data["reason"],
            blockers=list(data.get("blockers") or []),
        )


@dataclass
class ProposalState:
    proposal_id: str
    round_id: str
    base_version: int
    available_after: int
    changes: list[ProposalLine]
    status: str  # "PENDING" or "APPROVED"
    approved_event_id: str | None = None
    expires_at: str = ""
    ttl_epoch: int = 0

    @property
    def has_changes(self) -> bool:
        return any(line.before != line.after for line in self.changes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposalId": self.proposal_id,
            "roundId": self.round_id,
            "baseVersion": self.base_version,
            "availableAfter": self.available_after,
            "changes": [c.to_dict() for c in self.changes],
            "status": self.status,
            "approvedEventId": self.approved_event_id,
            "expiresAt": self.expires_at,
            "ttlEpoch": self.ttl_epoch,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProposalState":
        return cls(
            proposal_id=data["proposalId"],
            round_id=data["roundId"],
            base_version=int(data["baseVersion"]),
            available_after=int(data["availableAfter"]),
            changes=[ProposalLine.from_dict(c) for c in data["changes"]],
            status=data["status"],
            approved_event_id=data.get("approvedEventId"),
            expires_at=data.get("expiresAt", ""),
            ttl_epoch=int(data.get("ttlEpoch", 0)),
        )


@dataclass
class EventRecord:
    event_id: str
    version: int
    at: str
    actor: str
    kind: str
    subject: str
    details: str
    stock: dict[str, int]
    movements: list[dict[str, Any]] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "eventId": self.event_id,
            "version": self.version,
            "at": self.at,
            "actor": self.actor,
            "kind": self.kind,
            "subject": self.subject,
            "details": self.details[:2000],
            "stock": dict(self.stock),
        }
        if self.movements is not None:
            out["movements"] = [dict(m) for m in self.movements]
        return out


def compute_stock(state: RoundState) -> dict[str, int]:
    """Compute stock totals directly from state."""
    reserved = sum(
        load.units
        for load in state.loads.values()
        if load.status in ("OPEN", "CLAIMED")
    )
    in_transit = sum(
        load.units
        for load in state.loads.values()
        if load.status in ("OUT", "RETURN_DUE")
    )
    delivered = sum(site.delivered for site in state.sites.values())
    return {
        "received": state.received,
        "available": state.available,
        "reserved": reserved,
        "inTransit": in_transit,
        "delivered": delivered,
    }


def validate_invariants(state: RoundState) -> dict[str, int]:
    """Verify all stock, ownership, load, and size invariants.

    Raises InvariantViolation on any consistency failure and DomainError(422, ROUND_LIMIT)
    if the serialized state exceeds 250 KiB.
    """
    if state.received < 0 or state.available < 0:
        raise InvariantViolation("received and available must be nonnegative")

    if not (1 <= len(state.sites) <= 12):
        raise InvariantViolation("site count must be between 1 and 12")

    if state.resource_type not in PACK_SIZES:
        raise InvariantViolation(f"invalid resourceType: {state.resource_type}")
    if state.pack_size != PACK_SIZES[state.resource_type]:
        raise InvariantViolation(
            f"packSize {state.pack_size} does not match resourceType {state.resource_type}"
        )

    if state.policy.capacity is not None and not (1 <= state.policy.capacity <= 9999):
        raise InvariantViolation("policy capacity must be between 1 and 9999")
    for p_key in ("1", "2", "3"):
        w = state.policy.weights.get(p_key)
        if w is None or not (1 <= w <= 100):
            raise InvariantViolation(f"invalid policy weight for priority {p_key}")

    for site_code, site in state.sites.items():
        if site.site != site_code:
            raise InvariantViolation(f"site key mismatch: {site_code}")
        if site.need < 0 or site.minimum < 1 or site.delivered < 0:
            raise InvariantViolation(f"invalid site counters on {site_code}")
        if site.need < site.delivered:
            raise InvariantViolation(f"need < delivered on {site_code}")

    active_by_site: dict[str, str] = {}
    for load_id, load in state.loads.items():
        if load.load_id != load_id:
            raise InvariantViolation(f"load key mismatch: {load_id}")
        if load.site not in state.sites:
            raise InvariantViolation(f"load {load_id} references unknown site {load.site}")
        if load.units < 0 or load.to_deliver < 0 or load.to_return < 0 or load.revision < 0:
            raise InvariantViolation(f"negative counter on load {load_id}")
        if state.pack_size > 1 and (
            load.units % state.pack_size != 0
            or load.to_deliver % state.pack_size != 0
            or load.to_return % state.pack_size != 0
        ):
            raise InvariantViolation(
                f"load {load_id} quantities must be multiples of packSize {state.pack_size}"
            )

        if load.status in ACTIVE_LOAD_STATUSES:
            if load.site in active_by_site:
                raise InvariantViolation(f"multiple active loads on site {load.site}")
            if state.policy.capacity is not None and load.units > state.policy.capacity:
                raise InvariantViolation(f"active load {load_id} exceeds round capacity")
            active_by_site[load.site] = load_id

        if load.status == "OPEN":
            if load.owner != "none":
                raise InvariantViolation(f"OPEN load {load_id} must have owner none")
            if load.to_deliver != 0 or load.to_return != 0:
                raise InvariantViolation(f"OPEN load {load_id} must have zero instructions")
        elif load.status == "CLAIMED":
            if load.owner not in ("v1", "v2"):
                raise InvariantViolation(f"CLAIMED load {load_id} requires volunteer owner")
            if load.to_deliver != 0 or load.to_return != 0:
                raise InvariantViolation(f"CLAIMED load {load_id} must have zero instructions")
        elif load.status == "OUT":
            if load.owner not in ("v1", "v2"):
                raise InvariantViolation(f"OUT load {load_id} requires volunteer owner")
            if load.to_deliver + load.to_return != load.units:
                raise InvariantViolation(f"OUT load {load_id} instructions must sum to units")
        elif load.status == "RETURN_DUE":
            if load.owner not in ("v1", "v2"):
                raise InvariantViolation(f"RETURN_DUE load {load_id} requires volunteer owner")
            if load.units <= 0 or load.to_deliver != 0 or load.to_return != load.units:
                raise InvariantViolation(f"RETURN_DUE load {load_id} must hold only surplus")
        elif load.status in TERMINAL_LOAD_STATUSES:
            if load.units != 0 or load.to_deliver != 0 or load.to_return != 0:
                raise InvariantViolation(f"terminal load {load_id} must have zero units and instructions")
        else:
            raise InvariantViolation(f"unknown load status {load.status}")

    stock = compute_stock(state)
    total = stock["available"] + stock["reserved"] + stock["inTransit"] + stock["delivered"]
    if total != stock["received"]:
        raise InvariantViolation(
            f"stock conservation failed: {total} != {stock['received']}"
        )

    encoded = json.dumps(state.to_dict(), separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(encoded) > MAX_STATE_BYTES:
        raise DomainError(422, "ROUND_LIMIT", "Round state exceeds 250 KiB limit.")

    return stock


def prune_terminal_loads(
    loads: dict[str, LoadState], latest_terminal_by_site: dict[str, str] | None = None
) -> dict[str, LoadState]:
    """Retain all active loads and at most one latest terminal load per site."""
    kept: dict[str, LoadState] = {}
    terminal_per_site: dict[str, LoadState] = {}

    for load_id, load in loads.items():
        if load.status in ACTIVE_LOAD_STATUSES:
            kept[load_id] = load
        else:
            if latest_terminal_by_site and latest_terminal_by_site.get(load.site) == load_id:
                terminal_per_site[load.site] = load
            elif load.site not in terminal_per_site:
                terminal_per_site[load.site] = load

    for load in terminal_per_site.values():
        kept[load.load_id] = load

    return kept
