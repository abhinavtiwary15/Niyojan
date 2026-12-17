"""Deterministic allocation policy for Niyojan Night Round."""

from __future__ import annotations

from domain.invariants import (
    ACTIVE_LOAD_STATUSES,
    LoadState,
    ProposalLine,
    ProposalState,
    RoundState,
)


def _active_loads_by_site(state: RoundState) -> dict[str, LoadState]:
    return {
        load.site: load
        for load in state.loads.values()
        if load.status in ACTIVE_LOAD_STATUSES
    }


def _floor_pack(units: int, pack_size: int) -> int:
    return (max(0, units) // pack_size) * pack_size


def compute_proposal(state: RoundState, proposal_id: str) -> ProposalState:
    """Compute a deterministic allocation proposal without mutating state."""
    active_by_site = _active_loads_by_site(state)

    pool = state.available
    before_by_site: dict[str, int] = {}
    target_by_site: dict[str, int] = {}
    outstanding_by_site: dict[str, int] = {}
    eligible_sites: list[str] = []

    cap = state.policy.capacity
    pack_size = max(1, state.pack_size)

    # Step 1 & 2: Compute outstanding, release excess from OPEN/CLAIMED, skip OUT/RETURN_DUE
    for site_code in sorted(state.sites.keys()):
        site = state.sites[site_code]
        outstanding = max(0, site.need - site.delivered)
        outstanding_by_site[site_code] = outstanding
        load = active_by_site.get(site_code)

        if load is not None and load.status in ("OUT", "RETURN_DUE"):
            before_by_site[site_code] = 0
            target_by_site[site_code] = 0
            continue

        eligible_sites.append(site_code)
        before = load.units if load is not None else 0
        target = min(before, _floor_pack(outstanding, pack_size))
        if cap is not None:
            target = min(target, _floor_pack(cap, pack_size))
        released = before - target
        pool += released
        before_by_site[site_code] = before
        target_by_site[site_code] = target

    # Step 3: Sort eligible sites by configured weight desc, priority asc, confirmedAt asc, ASCII site code asc
    eligible_sites.sort(
        key=lambda code: (
            -state.policy.weight_for(state.sites[code].priority),
            state.sites[code].priority,
            state.sites[code].confirmed_at,
            code,
        )
    )

    grant_by_site: dict[str, int] = {}
    short_by_site: dict[str, int] = {}
    blockers_by_site: dict[str, list[str]] = {}

    for site_code in eligible_sites:
        site = state.sites[site_code]
        outstanding = outstanding_by_site[site_code]
        target = target_by_site[site_code]
        raw_gap = outstanding - target
        if raw_gap > 0:
            pack_goal = max(0, _floor_pack(outstanding, pack_size) - target)
            free_capacity_raw = max(0, cap - target) if cap is not None else raw_gap
            pack_cap = _floor_pack(free_capacity_raw, pack_size) if cap is not None else pack_goal
            pack_pool = _floor_pack(pool, pack_size)
            candidate = min(pack_pool, pack_goal, pack_cap)
            if candidate >= site.minimum and candidate > 0:
                grant = candidate
                target += grant
                pool -= grant
                target_by_site[site_code] = target
                grant_by_site[site_code] = grant
                short_by_site[site_code] = 0
                site_blockers: list[str] = []
                if grant < raw_gap:
                    if cap is not None and pack_cap < raw_gap:
                        site_blockers.append("CAPACITY")
                    if pack_pool < raw_gap:
                        site_blockers.append("LOW_STOCK")
                    if pack_size > 1 and pack_goal < raw_gap:
                        site_blockers.append("PACK_SIZE_PREVENTS_ALLOCATION")
                blockers_by_site[site_code] = site_blockers
            else:
                grant_by_site[site_code] = 0
                short_by_site[site_code] = max(0, site.minimum - candidate)
                site_blockers = []
                if cap is not None and site.minimum > cap:
                    site_blockers.append("CAPACITY_BELOW_MINIMUM")
                elif cap is not None and pack_cap < site.minimum:
                    site_blockers.append("CAPACITY")
                if pack_pool < site.minimum:
                    site_blockers.append("LOW_STOCK")
                if raw_gap < site.minimum:
                    site_blockers.append("BELOW_MINIMUM")
                if pack_size > 1 and pack_goal < site.minimum:
                    site_blockers.append("PACK_SIZE_PREVENTS_ALLOCATION")
                blockers_by_site[site_code] = site_blockers
        else:
            grant_by_site[site_code] = 0
            short_by_site[site_code] = 0
            blockers_by_site[site_code] = []

    # Step 4: Build proposal lines in ASCII site order
    changes: list[ProposalLine] = []
    for site_code in sorted(state.sites.keys()):
        outstanding = outstanding_by_site[site_code]
        load = active_by_site.get(site_code)

        if load is not None and load.status in ("OUT", "RETURN_DUE"):
            planned_delivery = load.to_deliver if load.status == "OUT" else 0
            remaining = max(0, outstanding - planned_delivery)
            changes.append(
                ProposalLine(
                    site=site_code,
                    before=0,
                    after=0,
                    remaining=remaining,
                    short_by=0,
                    reason="IN_TRANSIT",
                    blockers=["IN_TRANSIT"],
                )
            )
            continue

        before = before_by_site[site_code]
        after = target_by_site[site_code]
        grant = grant_by_site[site_code]
        remaining = max(0, outstanding - after)

        if after < before:
            reason = "RELEASE"
        elif grant > 0 and remaining > 0:
            reason = "PARTIAL"
        elif grant > 0 and remaining == 0:
            reason = "ALLOCATE"
        elif grant == 0 and remaining > 0:
            reason = "HELD"
        else:
            reason = "UNCHANGED"

        short_by = short_by_site[site_code] if reason == "HELD" else 0
        blockers = blockers_by_site[site_code] if reason in ("PARTIAL", "HELD") else []
        changes.append(
            ProposalLine(
                site=site_code,
                before=before,
                after=after,
                remaining=remaining,
                short_by=short_by,
                reason=reason,
                blockers=blockers,
            )
        )

    return ProposalState(
        proposal_id=proposal_id,
        round_id=state.round_id,
        base_version=state.version,
        available_after=pool,
        changes=changes,
        status="PENDING",
        approved_event_id=None,
        expires_at=state.expires_at,
        ttl_epoch=state.ttl_epoch,
    )
