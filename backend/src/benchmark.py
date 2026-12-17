"""Offline seeded evaluation benchmark for Niyojan V2 allocator."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
from typing import Any
import uuid

from domain.allocator import compute_proposal
from domain.fixture import format_utc_ms
from domain.invariants import (
    ACTIVE_LOAD_STATUSES,
    LoadState,
    PolicyConfig,
    ProposalLine,
    ProposalState,
    RoundState,
    SiteState,
    validate_invariants,
)

BASE_TIME = datetime(2026, 12, 17, 0, 0, 0, tzinfo=timezone.utc)
POLICY_NAMES = ("niyojan_v2", "fcfs_preserve", "fcfs_release")
SCENARIO_CATEGORIES = (
    "scarcity_priority",
    "excess_release_reallocation",
    "capacity_constrained",
    "in_transit_mixed",
    "baseline_tie_or_advantage",
)


@dataclass
class BenchmarkCase:
    case_id: str
    category: str
    description: str
    state: RoundState


def _compute_fcfs_proposal(
    state: RoundState,
    proposal_id: str,
    *,
    release_excess: bool,
) -> ProposalState:
    """First-confirmed-first-served baseline/comparator using V2 capacity, minimum, and custody rules."""
    active_by_site = {
        load.site: load
        for load in state.loads.values()
        if load.status in ACTIVE_LOAD_STATUSES
    }

    pool = state.available
    cap = state.policy.capacity
    before_by_site: dict[str, int] = {}
    target_by_site: dict[str, int] = {}
    outstanding_by_site: dict[str, int] = {}
    eligible_sites: list[str] = []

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
        if release_excess:
            target = min(before, outstanding)
            if cap is not None:
                target = min(target, cap)
            pool += before - target
        else:
            target = before
        before_by_site[site_code] = before
        target_by_site[site_code] = target

    # First-confirmed-first-served ordering (ignores priority/weights)
    eligible_sites.sort(key=lambda code: (state.sites[code].confirmed_at, code))

    grant_by_site: dict[str, int] = {}
    short_by_site: dict[str, int] = {}

    for site_code in eligible_sites:
        site = state.sites[site_code]
        outstanding = outstanding_by_site[site_code]
        target = target_by_site[site_code]
        gap = max(0, outstanding - target)
        if gap > 0:
            free_capacity = max(0, cap - target) if cap is not None else gap
            candidate = min(pool, gap, free_capacity)
            if candidate >= site.minimum:
                grant = candidate
                target += grant
                pool -= grant
                target_by_site[site_code] = target
                grant_by_site[site_code] = grant
                short_by_site[site_code] = 0
            else:
                grant_by_site[site_code] = 0
                short_by_site[site_code] = max(0, site.minimum - candidate)
        else:
            grant_by_site[site_code] = 0
            short_by_site[site_code] = 0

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
        changes.append(
            ProposalLine(
                site=site_code,
                before=before,
                after=after,
                remaining=remaining,
                short_by=short_by,
                reason=reason,
                blockers=[],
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


def run_policy(state: RoundState, policy_name: str, proposal_id: str) -> ProposalState:
    if policy_name == "niyojan_v2":
        return compute_proposal(state, proposal_id)
    if policy_name == "fcfs_preserve":
        return _compute_fcfs_proposal(state, proposal_id, release_excess=False)
    if policy_name == "fcfs_release":
        return _compute_fcfs_proposal(state, proposal_id, release_excess=True)
    raise ValueError(f"Unknown policy: {policy_name}")


def _make_round_state(
    rng: random.Random,
    case_idx: int,
    sites: dict[str, SiteState],
    loads: dict[str, LoadState],
    available: int,
    policy: PolicyConfig,
) -> RoundState:
    delivered_total = sum(s.delivered for s in sites.values())
    reserved_total = sum(l.units for l in loads.values() if l.status in ("OPEN", "CLAIMED"))
    in_transit_total = sum(l.units for l in loads.values() if l.status in ("OUT", "RETURN_DUE"))
    received = available + reserved_total + in_transit_total + delivered_total

    round_id = str(uuid.UUID(int=(rng.getrandbits(128) & ~(0xF << 76) & ~(0x3 << 62)) | (4 << 76) | (2 << 62)))
    expires_dt = BASE_TIME + timedelta(hours=8)
    state = RoundState(
        round_id=round_id,
        schema_version=1,
        version=rng.randint(1, 5),
        received=received,
        available=available,
        sites=sites,
        loads=loads,
        creation_fingerprint=f"bench-fp-{case_idx}",
        expires_at=format_utc_ms(expires_dt),
        ttl_epoch=int(expires_dt.timestamp()),
        role_digests={"coordinator": "a" * 64, "v1": "b" * 64, "v2": "c" * 64},
        policy=policy,
    )
    validate_invariants(state)
    return state


def _pick_policy(rng: random.Random, *, force_capacity: bool = False) -> PolicyConfig:
    weight_presets = (
        {"1": 3, "2": 2, "3": 1},
        {"1": 10, "2": 4, "3": 1},
        {"1": 25, "2": 8, "3": 2},
        {"1": 50, "2": 15, "3": 3},
    )
    weights = dict(rng.choice(weight_presets))
    if force_capacity or rng.random() < 0.45:
        capacity = rng.randint(4, 18)
    else:
        capacity = None
    return PolicyConfig(capacity=capacity, weights=weights)


def _site_codes(count: int) -> list[str]:
    return [f"S{i + 1}" for i in range(count)]


def _load_id(rng: random.Random) -> str:
    return str(uuid.UUID(int=(rng.getrandbits(128) & ~(0xF << 76) & ~(0x3 << 62)) | (4 << 76) | (2 << 62)))


def generate_cases(seed: int, num_cases: int) -> list[BenchmarkCase]:
    """Generate reproducible synthetic benchmark snapshots from a fixed seed."""
    rng = random.Random(seed)
    cases: list[BenchmarkCase] = []

    for idx in range(num_cases):
        category = SCENARIO_CATEGORIES[idx % len(SCENARIO_CATEGORIES)]
        case_id = f"case-{idx + 1:03d}"

        if category == "scarcity_priority":
            n_sites = rng.randint(3, 8)
            codes = _site_codes(n_sites)
            policy = _pick_policy(rng)
            sites: dict[str, SiteState] = {}
            total_need = 0
            for j, code in enumerate(codes):
                need = rng.randint(6, 24)
                minimum = rng.randint(2, min(need, 10))
                priority = rng.choice((1, 2, 3))
                # Intentionally vary confirmation times independently of priority
                offset_sec = rng.randint(0, 600)
                sites[code] = SiteState(
                    site=code,
                    need=need,
                    minimum=minimum,
                    priority=priority,
                    confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=offset_sec)),
                    delivered=0,
                )
                total_need += need
            available = max(1, int(total_need * rng.uniform(0.35, 0.80)))
            state = _make_round_state(rng, idx, sites, {}, available, policy)
            desc = f"Scarce stock ({available}/{total_need}) across {n_sites} sites with mixed priorities."

        elif category == "excess_release_reallocation":
            n_sites = rng.randint(3, 7)
            codes = _site_codes(n_sites)
            policy = _pick_policy(rng)
            sites = {}
            loads: dict[str, LoadState] = {}
            for j, code in enumerate(codes):
                if j < rng.randint(1, 2):
                    # Site had a larger reservation, then need was revised downward
                    max_units = policy.capacity if policy.capacity is not None else 22
                    reserved_units = rng.randint(min(6, max_units), max_units)
                    need = rng.randint(1, max(1, reserved_units - 2))
                    minimum = rng.randint(2, min(6, max(2, reserved_units)))
                    priority = rng.choice((2, 3))
                    status = rng.choice(("OPEN", "CLAIMED"))
                    owner = "none" if status == "OPEN" else rng.choice(("v1", "v2"))
                    lid = _load_id(rng)
                    loads[lid] = LoadState(
                        load_id=lid,
                        site=code,
                        status=status,
                        owner=owner,
                        revision=rng.randint(1, 3),
                        units=reserved_units,
                        to_deliver=0,
                        to_return=0,
                    )
                else:
                    need = rng.randint(6, 20)
                    minimum = rng.randint(3, min(need, 9))
                    priority = rng.choice((1, 1, 2))
                sites[code] = SiteState(
                    site=code,
                    need=need,
                    minimum=minimum,
                    priority=priority,
                    confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=j * 60 + rng.randint(0, 30))),
                    delivered=0,
                )
            available = rng.randint(1, 6)
            state = _make_round_state(rng, idx, sites, loads, available, policy)
            desc = f"Downward demand revision leaving excess unpicked load(s) with {available} initially available."

        elif category == "capacity_constrained":
            n_sites = rng.randint(3, 7)
            codes = _site_codes(n_sites)
            cap = rng.randint(4, 12)
            policy = PolicyConfig(
                capacity=cap,
                weights=dict(rng.choice(({"1": 3, "2": 2, "3": 1}, {"1": 10, "2": 4, "3": 1}))),
            )
            sites = {}
            loads = {}
            total_need = 0
            for j, code in enumerate(codes):
                need = rng.randint(5, 18)
                # Ensure at least one high-priority site has minimum > cap on half the cases
                if j == 0 and idx % 2 == 0:
                    minimum = cap + rng.randint(1, 4)
                    need = max(need, minimum)
                    priority = 1
                else:
                    minimum = rng.randint(2, min(need, cap))
                    priority = rng.choice((1, 2, 3))
                sites[code] = SiteState(
                    site=code,
                    need=need,
                    minimum=minimum,
                    priority=priority,
                    confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=rng.randint(0, 500))),
                    delivered=0,
                )
                total_need += need
            available = max(2, int(total_need * rng.uniform(0.35, 0.75)))
            state = _make_round_state(rng, idx, sites, loads, available, policy)
            desc = f"Capacity-limited (cap={cap}) allocation across {n_sites} sites."

        elif category == "in_transit_mixed":
            n_sites = rng.randint(4, 8)
            codes = _site_codes(n_sites)
            policy = _pick_policy(rng)
            sites = {}
            loads = {}
            for j, code in enumerate(codes):
                delivered = rng.randint(0, 5) if j < 3 else 0
                max_cap = policy.capacity if policy.capacity is not None else 14
                if j == 0:
                    # OUT load with revised need causing partial return
                    units = rng.randint(min(4, max_cap), max_cap)
                    to_deliver = rng.randint(1, max(1, units - 1))
                    to_return = units - to_deliver
                    need = delivered + to_deliver
                    lid = _load_id(rng)
                    loads[lid] = LoadState(
                        load_id=lid,
                        site=code,
                        status="OUT",
                        owner=rng.choice(("v1", "v2")),
                        revision=2,
                        units=units,
                        to_deliver=to_deliver,
                        to_return=to_return,
                    )
                    minimum = rng.randint(2, 5)
                    priority = rng.choice((1, 2))
                elif j == 1 and rng.random() < 0.6:
                    # RETURN_DUE load
                    units = rng.randint(min(3, max_cap), min(8, max_cap))
                    need = delivered
                    lid = _load_id(rng)
                    loads[lid] = LoadState(
                        load_id=lid,
                        site=code,
                        status="RETURN_DUE",
                        owner=rng.choice(("v1", "v2")),
                        revision=3,
                        units=units,
                        to_deliver=0,
                        to_return=units,
                    )
                    minimum = rng.randint(2, 5)
                    priority = rng.choice((2, 3))
                else:
                    need = delivered + rng.randint(5, 16)
                    minimum = rng.randint(2, 6)
                    priority = rng.choice((1, 2, 3))
                sites[code] = SiteState(
                    site=code,
                    need=need,
                    minimum=minimum,
                    priority=priority,
                    confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=rng.randint(0, 400))),
                    delivered=delivered,
                )
            available = rng.randint(4, 20)
            state = _make_round_state(rng, idx, sites, loads, available, policy)
            desc = f"Mixed custody state with fixed OUT/RETURN_DUE loads and {available} available."

        else:  # baseline_tie_or_advantage
            if idx % 2 == 0:
                # Tie case: priority aligns with confirmedAt and no excess
                policy = PolicyConfig(capacity=None, weights={"1": 3, "2": 2, "3": 1})
                sites = {
                    "S1": SiteState("S1", need=10, minimum=4, priority=1, confirmed_at=format_utc_ms(BASE_TIME), delivered=0),
                    "S2": SiteState("S2", need=10, minimum=4, priority=2, confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=60)), delivered=0),
                    "S3": SiteState("S3", need=8, minimum=4, priority=3, confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=120)), delivered=0),
                }
                available = rng.randint(8, 22)
                state = _make_round_state(rng, idx, sites, {}, available, policy)
                desc = "Tie case where confirmation order matches priority order."
            else:
                # Knapsack trade-off: FCFS fills 2 earlier P2 sites completely (lower raw uncovered),
                # while Niyojan serves P1 first (lower priority-weighted uncovered).
                policy = PolicyConfig(capacity=None, weights={"1": 3, "2": 2, "3": 1})
                a_need = rng.randint(3, 5)
                c_need = rng.randint(2, 4)
                b_need = a_need + c_need - 1
                available = a_need + c_need
                sites = {
                    "S1": SiteState("S1", need=a_need, minimum=a_need, priority=2, confirmed_at=format_utc_ms(BASE_TIME), delivered=0),
                    "S2": SiteState("S2", need=c_need, minimum=c_need, priority=2, confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=30)), delivered=0),
                    "S3": SiteState("S3", need=b_need, minimum=b_need, priority=1, confirmed_at=format_utc_ms(BASE_TIME + timedelta(seconds=60)), delivered=0),
                }
                state = _make_round_state(rng, idx, sites, {}, available, policy)
                desc = "Minimum-fill trade-off where Niyojan wins weighted uncovered and FCFS wins raw uncovered."

        cases.append(BenchmarkCase(case_id=case_id, category=category, description=desc, state=state))

    return cases


def evaluate_case_policy(state: RoundState, proposal: ProposalState) -> dict[str, Any]:
    """Evaluate a single policy's proposal on a starting snapshot."""
    active_by_site = {
        load.site: load
        for load in state.loads.values()
        if load.status in ACTIVE_LOAD_STATUSES
    }
    line_by_site = {line.site: line for line in proposal.changes}

    total_need = 0
    total_covered = 0
    total_uncovered = 0
    weighted_uncovered = 0
    change_count = 0
    change_units = 0
    site_coverage_ratios: list[float] = []

    for site_code, site in sorted(state.sites.items()):
        line = line_by_site[site_code]
        load = active_by_site.get(site_code)
        outstanding = max(0, site.need - site.delivered)

        if load is not None and load.status in ("OUT", "RETURN_DUE"):
            valid_reserved = 0
            planned_delivery = load.to_deliver if load.status == "OUT" else 0
        else:
            valid_reserved = min(line.after, outstanding)
            planned_delivery = 0

        covered = min(site.need, site.delivered + valid_reserved + planned_delivery)
        uncovered = site.need - covered
        weight = state.policy.weight_for(site.priority)

        total_need += site.need
        total_covered += covered
        total_uncovered += uncovered
        weighted_uncovered += weight * uncovered

        if site.need > 0:
            site_coverage_ratios.append(covered / site.need)

        if line.after != line.before:
            change_count += 1
            change_units += abs(line.after - line.before)

    in_transit_units = sum(
        load.units for load in state.loads.values() if load.status in ("OUT", "RETURN_DUE")
    )
    reserved_after = sum(line.after for line in proposal.changes)
    delivered_total = sum(site.delivered for site in state.sites.values())
    conserved = (
        proposal.available_after >= 0
        and all(line.after >= 0 for line in proposal.changes)
        and (proposal.available_after + reserved_after + in_transit_units + delivered_total == state.received)
    )

    return {
        "total_need": total_need,
        "covered_units": total_covered,
        "total_uncovered": total_uncovered,
        "priority_weighted_uncovered": weighted_uncovered,
        "mean_site_coverage": (
            sum(site_coverage_ratios) / len(site_coverage_ratios)
            if site_coverage_ratios
            else 1.0
        ),
        "reservation_change_count": change_count,
        "reservation_change_units": change_units,
        "unused_available_stock": proposal.available_after,
        "conservation_violation": 0 if conserved else 1,
    }


def _aggregate_policy_metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    if n == 0:
        return {}
    total_need = sum(r["total_need"] for r in rows)
    total_covered = sum(r["covered_units"] for r in rows)
    total_uncovered = sum(r["total_uncovered"] for r in rows)
    weighted_uncovered = sum(r["priority_weighted_uncovered"] for r in rows)
    change_count = sum(r["reservation_change_count"] for r in rows)
    change_units = sum(r["reservation_change_units"] for r in rows)
    unused_stock = sum(r["unused_available_stock"] for r in rows)
    violations = sum(r["conservation_violation"] for r in rows)
    mean_site_cov = sum(r["mean_site_coverage"] for r in rows) / n

    return {
        "cases": n,
        "total_confirmed_need": total_need,
        "total_covered_units": total_covered,
        "total_uncovered_demand": total_uncovered,
        "priority_weighted_uncovered_demand": weighted_uncovered,
        "coverage_rate": round(total_covered / total_need, 6) if total_need else 1.0,
        "mean_site_coverage_rate": round(mean_site_cov, 6),
        "mean_uncovered_per_case": round(total_uncovered / n, 4),
        "mean_weighted_uncovered_per_case": round(weighted_uncovered / n, 4),
        "reservation_change_count": change_count,
        "reservation_change_units": change_units,
        "unused_available_stock": unused_stock,
        "mean_unused_available_stock": round(unused_stock / n, 4),
        "conservation_violations": violations,
    }


def _win_tie_loss(
    case_records: list[dict[str, Any]],
    baseline_name: str,
    metric_key: str,
) -> dict[str, int]:
    wins = 0
    ties = 0
    losses = 0
    for rec in case_records:
        nv = rec["policies"]["niyojan_v2"][metric_key]
        bv = rec["policies"][baseline_name][metric_key]
        if nv < bv:
            wins += 1
        elif nv == bv:
            ties += 1
        else:
            losses += 1
    return {"wins": wins, "ties": ties, "losses": losses}


def run_benchmark(seed: int, num_cases: int) -> dict[str, Any]:
    """Run all policies on seeded synthetic cases and return structured results."""
    cases = generate_cases(seed, num_cases)
    case_records: list[dict[str, Any]] = []

    for case in cases:
        policy_results: dict[str, dict[str, Any]] = {}
        for policy_name in POLICY_NAMES:
            prop = run_policy(case.state, policy_name, f"bench-{case.case_id}-{policy_name}")
            policy_results[policy_name] = evaluate_case_policy(case.state, prop)
        case_records.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "description": case.description,
                "policies": policy_results,
            }
        )

    overall_policies = {
        p: _aggregate_policy_metrics([r["policies"][p] for r in case_records])
        for p in POLICY_NAMES
    }

    comparisons = {}
    for baseline in ("fcfs_preserve", "fcfs_release"):
        comparisons[f"niyojan_v2_vs_{baseline}"] = {
            "priority_weighted_uncovered": _win_tie_loss(
                case_records, baseline, "priority_weighted_uncovered"
            ),
            "total_uncovered": _win_tie_loss(
                case_records, baseline, "total_uncovered"
            ),
            "unused_available_stock": _win_tie_loss(
                case_records, baseline, "unused_available_stock"
            ),
        }

    by_category: dict[str, Any] = {}
    for cat in SCENARIO_CATEGORIES:
        cat_records = [r for r in case_records if r["category"] == cat]
        if not cat_records:
            continue
        by_category[cat] = {
            "cases": len(cat_records),
            "policies": {
                p: _aggregate_policy_metrics([r["policies"][p] for r in cat_records])
                for p in POLICY_NAMES
            },
            "vs_fcfs_preserve": {
                "priority_weighted_uncovered": _win_tie_loss(
                    cat_records, "fcfs_preserve", "priority_weighted_uncovered"
                ),
                "total_uncovered": _win_tie_loss(
                    cat_records, "fcfs_preserve", "total_uncovered"
                ),
            },
            "vs_fcfs_release": {
                "priority_weighted_uncovered": _win_tie_loss(
                    cat_records, "fcfs_release", "priority_weighted_uncovered"
                ),
                "total_uncovered": _win_tie_loss(
                    cat_records, "fcfs_release", "total_uncovered"
                ),
            },
        }

    # Notable illustrative cases (simulated)
    notable_examples: list[dict[str, Any]] = []
    best_win = max(
        case_records,
        key=lambda r: (
            r["policies"]["fcfs_preserve"]["priority_weighted_uncovered"]
            - r["policies"]["niyojan_v2"]["priority_weighted_uncovered"]
        ),
        default=None,
    )
    if best_win is not None:
        notable_examples.append({"label": "largest_niyojan_weighted_gain", **best_win})

    tie_case = next(
        (
            r
            for r in case_records
            if r["policies"]["niyojan_v2"]["priority_weighted_uncovered"]
            == r["policies"]["fcfs_preserve"]["priority_weighted_uncovered"]
            and r["policies"]["niyojan_v2"]["total_uncovered"]
            == r["policies"]["fcfs_preserve"]["total_uncovered"]
        ),
        None,
    )
    if tie_case is not None:
        notable_examples.append({"label": "observed_tie_with_baselines", **tie_case})

    baseline_favored = next(
        (
            r
            for r in case_records
            if r["policies"]["fcfs_preserve"]["total_uncovered"]
            < r["policies"]["niyojan_v2"]["total_uncovered"]
            or r["policies"]["fcfs_release"]["total_uncovered"]
            < r["policies"]["niyojan_v2"]["total_uncovered"]
        ),
        None,
    )
    if baseline_favored is not None:
        notable_examples.append({"label": "observed_baseline_favored_total_uncovered", **baseline_favored})

    return {
        "simulated": True,
        "seed": seed,
        "cases": num_cases,
        "policies": overall_policies,
        "comparisons": comparisons,
        "categories": by_category,
        "notable_examples": notable_examples,
    }


def render_markdown(results: dict[str, Any]) -> str:
    """Render concise Markdown summary of simulated benchmark results."""
    lines: list[str] = [
        "# Niyojan V2 Seeded Allocator Benchmark (Simulated)",
        "",
        f"> **Simulated evaluation notice:** All {results['cases']} scenarios are synthetic snapshots generated deterministically from seed `{results['seed']}` and do not represent field deployments.",
        "",
        "## Summary",
        "",
        f"- **Seed:** `{results['seed']}`",
        f"- **Cases:** `{results['cases']}`",
        "- **Policies compared:** `niyojan_v2` (actual shared V2 allocator), `fcfs_preserve` (first-confirmed-first-served preserving existing reservations including excess), `fcfs_release` (first-confirmed-first-served releasing excess as a control).",
        "",
        "## Overall Metrics (Simulated)",
        "",
        "| Policy | Total Uncovered | Priority-Weighted Uncovered | Coverage Rate | Mean Site Coverage | Unused Stock | Res. Changes (Count / Units) | Conservation Violations |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for policy_name in POLICY_NAMES:
        m = results["policies"][policy_name]
        lines.append(
            f"| `{policy_name}` | {m['total_uncovered_demand']} | {m['priority_weighted_uncovered_demand']} | "
            f"{m['coverage_rate']:.4f} | {m['mean_site_coverage_rate']:.4f} | {m['unused_available_stock']} | "
            f"{m['reservation_change_count']} / {m['reservation_change_units']} | {m['conservation_violations']} |"
        )

    lines.extend([
        "",
        "## Win / Tie / Loss Counts (`niyojan_v2` vs Baselines)",
        "",
        "| Comparison | Metric | Wins | Ties | Losses |",
        "|---|---|---:|---:|---:|",
    ])
    for comp_key, label in (
        ("niyojan_v2_vs_fcfs_preserve", "vs `fcfs_preserve`"),
        ("niyojan_v2_vs_fcfs_release", "vs `fcfs_release`"),
    ):
        comp = results["comparisons"][comp_key]
        for metric_key, metric_label in (
            ("priority_weighted_uncovered", "Priority-weighted uncovered"),
            ("total_uncovered", "Total uncovered"),
            ("unused_available_stock", "Unused available stock"),
        ):
            wtl = comp[metric_key]
            lines.append(
                f"| {label} | {metric_label} | {wtl['wins']} | {wtl['ties']} | {wtl['losses']} |"
            )

    lines.extend([
        "",
        "## Scenario Categories (Simulated)",
        "",
        "| Category | Cases | `niyojan_v2` Weighted Uncov. | `fcfs_release` Weighted Uncov. | `fcfs_preserve` Weighted Uncov. | W/T/L vs `fcfs_preserve` (Weighted) | W/T/L vs `fcfs_release` (Weighted) |",
        "|---|---:|---:|---:|---:|---|---|",
    ])
    for cat, cat_data in results["categories"].items():
        n_m = cat_data["policies"]["niyojan_v2"]["priority_weighted_uncovered_demand"]
        r_m = cat_data["policies"]["fcfs_release"]["priority_weighted_uncovered_demand"]
        p_m = cat_data["policies"]["fcfs_preserve"]["priority_weighted_uncovered_demand"]
        wtl_p = cat_data["vs_fcfs_preserve"]["priority_weighted_uncovered"]
        wtl_r = cat_data["vs_fcfs_release"]["priority_weighted_uncovered"]
        lines.append(
            f"| `{cat}` | {cat_data['cases']} | {n_m} | {r_m} | {p_m} | "
            f"{wtl_p['wins']}/{wtl_p['ties']}/{wtl_p['losses']} | "
            f"{wtl_r['wins']}/{wtl_r['ties']}/{wtl_r['losses']} |"
        )

    if results["notable_examples"]:
        lines.extend(["", "## Notable Simulated Cases", ""])
        for ex in results["notable_examples"]:
            np = ex["policies"]["niyojan_v2"]
            fp = ex["policies"]["fcfs_preserve"]
            fr = ex["policies"]["fcfs_release"]
            lines.append(
                f"- **{ex['label']}** (`{ex['case_id']}`, `{ex['category']}`): {ex['description']} "
                f"Weighted uncovered: `niyojan_v2={np['priority_weighted_uncovered']}`, "
                f"`fcfs_release={fr['priority_weighted_uncovered']}`, "
                f"`fcfs_preserve={fp['priority_weighted_uncovered']}`; "
                f"Total uncovered: `niyojan_v2={np['total_uncovered']}`, "
                f"`fcfs_release={fr['total_uncovered']}`, "
                f"`fcfs_preserve={fp['total_uncovered']}`."
            )

    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run seeded Niyojan V2 allocator benchmark.")
    parser.add_argument("--seed", type=int, default=20261217, help="Random seed for synthetic cases.")
    parser.add_argument("--cases", type=int, default=200, help="Number of synthetic cases to generate.")
    parser.add_argument(
        "--out-md",
        type=Path,
        default=Path("docs/benchmark-results.md"),
        help="Output Markdown path.",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path("docs/benchmark-results.json"),
        help="Output JSON path.",
    )
    args = parser.parse_args(argv)

    if args.cases < 1:
        raise ValueError("--cases must be at least 1")

    results = run_benchmark(args.seed, args.cases)
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_md.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    args.out_md.write_text(render_markdown(results), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
