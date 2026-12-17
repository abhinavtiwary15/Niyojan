"""Pure domain state transitions for Niyojan Night Round."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Callable

from domain.allocator import compute_proposal
from domain.fixture import format_utc_ms
from domain.invariants import (
    ACTIVE_LOAD_STATUSES,
    DomainError,
    EventRecord,
    LoadState,
    ProposalState,
    RoundState,
    prune_terminal_loads,
    validate_invariants,
)


def _find_active_load_for_site(state: RoundState, site: str) -> LoadState | None:
    for load in state.loads.values():
        if load.site == site and load.status in ACTIVE_LOAD_STATUSES:
            return load
    return None


def edit_need(
    state: RoundState,
    site_code: str,
    version: int,
    need: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Confirm a revised total need for a site and update active load/instruction."""
    if version != state.version:
        raise DomainError(
            409,
            "STALE_ROUND",
            "Round changed since you last loaded it. Refresh and try again.",
        )

    if site_code not in state.sites:
        raise DomainError(404, "NOT_FOUND", "Site not found in this round.")

    site = state.sites[site_code]
    if need < site.delivered:
        raise DomainError(
            422,
            "BELOW_DELIVERED",
            f"Need ({need}) cannot be below already delivered ({site.delivered}).",
        )
    if need == site.need:
        raise DomainError(
            422,
            "UNCHANGED_NEED",
            f"Site {site_code} need is already {need}.",
        )

    new_state = deepcopy(state)
    now_str = format_utc_ms(now_fn())
    new_site = new_state.sites[site_code]
    old_need = new_site.need
    new_site.need = need
    new_site.confirmed_at = now_str

    active_load = _find_active_load_for_site(new_state, site_code)
    load_note = ""
    if active_load is not None:
        active_load.revision += 1
        if active_load.status == "OUT":
            outstanding = max(0, new_site.need - new_site.delivered)
            pack_size = max(1, new_state.pack_size)
            to_deliver = (min(active_load.units, outstanding) // pack_size) * pack_size
            to_return = active_load.units - to_deliver
            active_load.instruction_revision = active_load.revision
            if to_deliver == 0:
                active_load.status = "RETURN_DUE"
                active_load.to_deliver = 0
                active_load.to_return = active_load.units
                load_note = f"; load rev {active_load.revision} -> RETURN_DUE ({active_load.to_return} to return)"
            else:
                active_load.to_deliver = to_deliver
                active_load.to_return = to_return
                load_note = f"; load rev {active_load.revision} (deliver {to_deliver}, return {to_return})"
        else:
            if active_load.status == "CLAIMED":
                active_load.instruction_revision = active_load.revision
            load_note = f"; load rev {active_load.revision}"

    new_state.version += 1
    stock = validate_invariants(new_state)

    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=now_str,
        actor="coordinator",
        kind="EDIT",
        subject=f"site:{site_code}",
        details=f"Confirmed {site_code} need {old_need} -> {need}{load_note}.",
        stock=stock,
    )
    return new_state, event


def preview_proposal(
    state: RoundState,
    version: int,
    uuid_fn: Callable[[], str],
) -> ProposalState:
    """Compute and return a ProposalState without advancing round version."""
    if version != state.version:
        raise DomainError(
            409,
            "STALE_ROUND",
            "Round changed since you last loaded it. Refresh and recalculate.",
        )
    return compute_proposal(state, uuid_fn())


def approve_proposal(
    state: RoundState,
    plan: ProposalState | None,
    version: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, ProposalState, EventRecord]:
    """Apply an exact stored proposal at its base version."""
    if plan is None or plan.round_id != state.round_id:
        raise DomainError(404, "NOT_FOUND", "Proposal not found.")

    if plan.status == "APPROVED":
        raise DomainError(
            409,
            "ALREADY_APPROVED",
            "This proposal was already approved.",
        )

    if plan.base_version != state.version:
        raise DomainError(
            409,
            "STALE_PROPOSAL",
            "Round changed after this preview was created. Recalculate a new preview.",
        )

    if version != plan.base_version:
        raise DomainError(
            409,
            "STALE_ROUND",
            "Request version does not match the current round version.",
        )

    if not plan.has_changes:
        raise DomainError(
            409,
            "NO_CHANGES",
            "This proposal makes no allocation changes.",
        )

    new_state = deepcopy(state)
    new_plan = deepcopy(plan)
    latest_terminal: dict[str, str] = {}
    summary_parts: list[str] = []
    raw_movements: list[tuple[str, str, int]] = []

    for line in new_plan.changes:
        active_load = _find_active_load_for_site(new_state, line.site)
        if active_load is not None and active_load.status in ("OUT", "RETURN_DUE"):
            continue

        if active_load is not None and active_load.status in ("OPEN", "CLAIMED"):
            if line.after == 0:
                active_load.status = "CANCELLED"
                active_load.units = 0
                active_load.to_deliver = 0
                active_load.to_return = 0
                active_load.revision += 1
                latest_terminal[line.site] = active_load.load_id
                summary_parts.append(f"{line.site} {line.before}->0 (cancelled)")
                if line.before > 0:
                    raw_movements.append(("RELEASE", line.site, line.before))
            elif line.after != active_load.units:
                active_load.units = line.after
                active_load.revision += 1
                if active_load.status == "CLAIMED":
                    active_load.instruction_revision = active_load.revision
                summary_parts.append(f"{line.site} {line.before}->{line.after}")
                delta = line.after - line.before
                if delta < 0:
                    raw_movements.append(("RELEASE", line.site, -delta))
                elif delta > 0:
                    raw_movements.append(("RESERVE", line.site, delta))
        elif line.after > 0:
            new_load_id = uuid_fn()
            new_state.loads[new_load_id] = LoadState(
                load_id=new_load_id,
                site=line.site,
                status="OPEN",
                owner="none",
                revision=1,
                units=line.after,
                to_deliver=0,
                to_return=0,
            )
            summary_parts.append(f"{line.site} 0->{line.after}")
            raw_movements.append(("RESERVE", line.site, line.after))

    # Order releases before reserves so running availableAfter never dips negative
    running_available = state.available
    movements: list[dict[str, Any]] = []
    for action, site_code, units in sorted(raw_movements, key=lambda m: 0 if m[0] == "RELEASE" else 1):
        running_available += units if action == "RELEASE" else -units
        movements.append(
            {
                "action": action,
                "site": site_code,
                "units": units,
                "availableAfter": running_available,
            }
        )

    new_state.available = new_plan.available_after
    new_state.version += 1
    new_state.loads = prune_terminal_loads(new_state.loads, latest_terminal)
    stock = validate_invariants(new_state)

    now_str = format_utc_ms(now_fn())
    event_id = uuid_fn()
    new_plan.status = "APPROVED"
    new_plan.approved_event_id = event_id

    details = "Approved allocation: " + (", ".join(summary_parts) if summary_parts else "applied") + "."
    event = EventRecord(
        event_id=event_id,
        version=new_state.version,
        at=now_str,
        actor="coordinator",
        kind="APPROVE",
        subject=f"proposal:{new_plan.proposal_id}",
        details=details,
        stock=stock,
        movements=movements,
    )
    return new_state, new_plan, event


def claim_load(
    state: RoundState,
    load_id: str,
    actor: str,
    revision: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Claim an OPEN load for volunteer actor."""
    load = state.loads.get(load_id)
    if load is None:
        raise DomainError(404, "NOT_FOUND", "Load not found.")

    if load.status in ("CLAIMED", "OUT", "RETURN_DUE"):
        raise DomainError(
            409,
            "ALREADY_CLAIMED",
            "Another volunteer claimed this load.",
        )

    if load.status != "OPEN":
        raise DomainError(
            409,
            "INVALID_STATE",
            f"Load cannot be claimed in state {load.status}.",
        )

    if load.revision != revision:
        raise DomainError(
            409,
            "STALE_INSTRUCTION",
            "The load changed. Review the latest instruction.",
        )

    site = state.sites[load.site]
    outstanding = max(0, site.need - site.delivered)
    if load.units > outstanding:
        raise DomainError(
            409,
            "REVIEW_REQUIRED",
            "Load exceeds current site need. Coordinator review required.",
        )

    if state.policy.capacity is not None and load.units > state.policy.capacity:
        raise DomainError(
            409,
            "REVIEW_REQUIRED",
            "Load exceeds round trip capacity. Coordinator review required.",
        )

    new_state = deepcopy(state)
    new_load = new_state.loads[load_id]
    new_load.status = "CLAIMED"
    new_load.owner = actor
    new_load.revision += 1
    new_state.version += 1

    stock = validate_invariants(new_state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=format_utc_ms(now_fn()),
        actor=actor,
        kind="CLAIM",
        subject=f"load:{load_id}",
        details=f"{actor} claimed {new_load.units} units for {new_load.site} (rev {new_load.revision}).",
        stock=stock,
    )
    return new_state, event


def pickup_load(
    state: RoundState,
    load_id: str,
    actor: str,
    revision: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Pick up a CLAIMED load owned by actor, moving reserved to inTransit."""
    load = state.loads.get(load_id)
    if load is None:
        raise DomainError(404, "NOT_FOUND", "Load not found.")

    if load.owner != actor:
        raise DomainError(
            403,
            "FORBIDDEN",
            "Only the claiming volunteer can pick up this load.",
        )

    if load.status != "CLAIMED":
        raise DomainError(
            409,
            "INVALID_STATE",
            f"Load cannot be picked up in state {load.status}.",
        )

    if load.revision != revision:
        raise DomainError(
            409,
            "STALE_INSTRUCTION",
            "The load changed. Review the latest instruction.",
        )

    site = state.sites[load.site]
    outstanding = max(0, site.need - site.delivered)
    if load.units > outstanding:
        raise DomainError(
            409,
            "REVIEW_REQUIRED",
            "Load exceeds current site need. Coordinator review required.",
        )

    if state.policy.capacity is not None and load.units > state.policy.capacity:
        raise DomainError(
            409,
            "REVIEW_REQUIRED",
            "Load exceeds round trip capacity. Coordinator review required.",
        )

    new_state = deepcopy(state)
    new_load = new_state.loads[load_id]
    pack_size = max(1, new_state.pack_size)
    to_deliver = (min(new_load.units, outstanding) // pack_size) * pack_size
    to_return = new_load.units - to_deliver

    new_load.status = "OUT"
    new_load.to_deliver = to_deliver
    new_load.to_return = to_return
    new_load.revision += 1
    new_state.version += 1

    stock = validate_invariants(new_state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=format_utc_ms(now_fn()),
        actor=actor,
        kind="PICKUP",
        subject=f"load:{load_id}",
        details=f"{actor} picked up {new_load.units} units for {new_load.site} (deliver {to_deliver}, return {to_return}).",
        stock=stock,
    )
    return new_state, event


def deliver_load(
    state: RoundState,
    load_id: str,
    actor: str,
    revision: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Confirm delivery of exact toDeliver instruction for an OUT load."""
    load = state.loads.get(load_id)
    if load is None:
        raise DomainError(404, "NOT_FOUND", "Load not found.")

    if load.owner != actor:
        raise DomainError(
            403,
            "FORBIDDEN",
            "Only the assigned volunteer can deliver this load.",
        )

    if load.status != "OUT":
        raise DomainError(
            409,
            "INVALID_STATE",
            f"Load cannot be delivered in state {load.status}.",
        )

    if load.revision != revision:
        raise DomainError(
            409,
            "STALE_INSTRUCTION",
            "The load changed. Review the latest instruction.",
        )

    new_state = deepcopy(state)
    new_load = new_state.loads[load_id]
    new_site = new_state.sites[new_load.site]

    delivered_now = new_load.to_deliver
    surplus = new_load.units - delivered_now

    new_site.delivered += delivered_now
    new_load.units = surplus
    new_load.to_deliver = 0

    latest_terminal: dict[str, str] = {}
    if surplus > 0:
        new_load.status = "RETURN_DUE"
        new_load.to_return = surplus
        outcome = f"RETURN_DUE ({surplus} to return)"
    else:
        new_load.status = "CLOSED"
        new_load.to_return = 0
        latest_terminal[new_load.site] = load_id
        outcome = "CLOSED"

    new_load.revision += 1
    new_state.version += 1
    new_state.loads = prune_terminal_loads(new_state.loads, latest_terminal)

    stock = validate_invariants(new_state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=format_utc_ms(now_fn()),
        actor=actor,
        kind="DELIVER",
        subject=f"load:{load_id}",
        details=f"{actor} delivered {delivered_now} units to {new_load.site}; {outcome}.",
        stock=stock,
    )
    return new_state, event


def return_load(
    state: RoundState,
    load_id: str,
    actor: str,
    revision: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Confirm return of surplus units on a RETURN_DUE load back to available stock."""
    load = state.loads.get(load_id)
    if load is None:
        raise DomainError(404, "NOT_FOUND", "Load not found.")

    if load.owner != actor:
        raise DomainError(
            403,
            "FORBIDDEN",
            "Only the assigned volunteer can return this load.",
        )

    if load.status != "RETURN_DUE":
        raise DomainError(
            409,
            "INVALID_STATE",
            f"Load cannot be returned in state {load.status}.",
        )

    if load.revision != revision:
        raise DomainError(
            409,
            "STALE_INSTRUCTION",
            "The load changed. Review the latest instruction.",
        )

    new_state = deepcopy(state)
    new_load = new_state.loads[load_id]
    returned_units = new_load.units

    new_state.available += returned_units
    new_load.units = 0
    new_load.to_deliver = 0
    new_load.to_return = 0
    new_load.status = "CLOSED"
    new_load.revision += 1
    new_state.version += 1
    new_state.loads = prune_terminal_loads(
        new_state.loads, {new_load.site: load_id}
    )

    stock = validate_invariants(new_state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=format_utc_ms(now_fn()),
        actor=actor,
        kind="RETURN",
        subject=f"load:{load_id}",
        details=f"{actor} returned {returned_units} units from {new_load.site} to Night Hub.",
        stock=stock,
    )
    return new_state, event


def acknowledge_load(
    state: RoundState,
    load_id: str,
    actor: str,
    revision: int,
    now_fn: Callable[[], datetime],
    uuid_fn: Callable[[], str],
) -> tuple[RoundState, EventRecord]:
    """Record server-backed volunteer acknowledgement of a revised instruction."""
    load = state.loads.get(load_id)
    if load is None:
        raise DomainError(404, "NOT_FOUND", "Load not found.")

    if load.owner != actor:
        raise DomainError(
            403,
            "FORBIDDEN",
            "Only the assigned volunteer can acknowledge this load's instruction.",
        )

    if load.status not in ("CLAIMED", "OUT", "RETURN_DUE") or load.instruction_revision is None:
        raise DomainError(
            409,
            "INVALID_STATE",
            "This load has no revised instruction awaiting acknowledgement.",
        )

    if load.revision != revision:
        raise DomainError(
            409,
            "STALE_INSTRUCTION",
            "The load changed. Review the latest instruction.",
        )

    if load.acknowledged_revision == load.instruction_revision:
        raise DomainError(
            409,
            "ALREADY_ACKNOWLEDGED",
            "This revised instruction has already been acknowledged.",
        )

    new_state = deepcopy(state)
    new_load = new_state.loads[load_id]
    now_str = format_utc_ms(now_fn())
    new_load.acknowledged_revision = new_load.revision
    new_load.acknowledged_by = actor
    new_load.acknowledged_at = now_str
    new_state.version += 1

    stock = validate_invariants(new_state)
    event = EventRecord(
        event_id=uuid_fn(),
        version=new_state.version,
        at=now_str,
        actor=actor,
        kind="ACK_INSTRUCTION",
        subject=f"load:{load_id}",
        details=f"{actor} acknowledged revised instruction for {new_load.site} (rev {new_load.revision}).",
        stock=stock,
    )
    return new_state, event
