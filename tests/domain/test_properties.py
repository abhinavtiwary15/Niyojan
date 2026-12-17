"""Hypothesis property-based tests (>= 1000 generated sequences) for domain invariants."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import uuid

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from domain.allocator import compute_proposal
from domain.fixture import initialize_round
from domain.invariants import (
    ACTIVE_LOAD_STATUSES,
    DomainError,
    RoundState,
    compute_stock,
    validate_invariants,
)
from domain.transitions import (
    approve_proposal,
    claim_load,
    deliver_load,
    edit_need,
    pickup_load,
    return_load,
)
from models import CreateRequest, InitialCustom, PolicyInput, PolicyWeights, SiteInput, TokenHashes

BASE_NOW = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)


def _uuid_gen():
    counter = 0

    def _next() -> str:
        nonlocal counter
        counter += 1
        return str(uuid.UUID(int=counter, version=4))

    return _next


@st.composite
def round_and_ops(draw):
    received = draw(st.integers(min_value=0, max_value=100))
    num_sites = draw(st.integers(min_value=1, max_value=5))
    site_names = [chr(ord("A") + i) for i in range(num_sites)]
    sites = [
        SiteInput(
            site=name,
            need=draw(st.integers(min_value=0, max_value=50)),
            minimum=draw(st.integers(min_value=1, max_value=20)),
            priority=draw(st.integers(min_value=1, max_value=3)),
        )
        for name in site_names
    ]
    use_policy = draw(st.booleans())
    if use_policy:
        cap = draw(st.one_of(st.none(), st.integers(min_value=1, max_value=40)))
        w1 = draw(st.integers(min_value=1, max_value=100))
        w2 = draw(st.integers(min_value=1, max_value=100))
        w3 = draw(st.integers(min_value=1, max_value=100))
        policy = PolicyInput(capacity=cap, weights=PolicyWeights(**{"1": w1, "2": w2, "3": w3}))
    else:
        policy = None
    ops = draw(
        st.lists(
            st.tuples(
                st.sampled_from(["edit", "preview_approve", "claim", "pickup", "deliver", "return", "bad_claim_rev"]),
                st.integers(min_value=0, max_value=num_sites - 1),
                st.integers(min_value=0, max_value=60),
                st.sampled_from(["v1", "v2"]),
            ),
            min_size=5,
            max_size=25,
        )
    )
    return received, sites, policy, ops


@pytest.mark.domain
@settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=round_and_ops())
def test_domain_state_properties_1000_sequences(data) -> None:
    received, site_inputs, policy, ops = data
    gen = _uuid_gen()
    tick = 0

    def now_fn() -> datetime:
        nonlocal tick
        tick += 1
        return BASE_NOW + timedelta(seconds=tick)

    req = CreateRequest(
        roundId=gen(),
        tokenHashes=TokenHashes(coordinator="a" * 64, v1="b" * 64, v2="c" * 64),
        initial=InitialCustom(mode="custom", received=received, sites=site_inputs, policy=policy),
    )
    state, _ = initialize_round(req, "fp-prop", now_fn, gen)
    prev_delivered = {s: 0 for s in state.sites}

    for op_kind, site_idx, qty, actor in ops:
        site_code = site_inputs[site_idx].site
        active_load = next(
            (l for l in state.loads.values() if l.site == site_code and l.status in ACTIVE_LOAD_STATUSES),
            None,
        )
        snapshot_before = deepcopy(state)

        try:
            if op_kind == "edit":
                state, _ = edit_need(state, site_code, state.version, qty, now_fn, gen)
            elif op_kind == "preview_approve":
                prop = compute_proposal(state, gen())
                state, _, _ = approve_proposal(state, prop, state.version, now_fn, gen)
            elif op_kind == "claim":
                target_id = active_load.load_id if active_load else gen()
                rev = active_load.revision if active_load else 1
                state, _ = claim_load(state, target_id, actor, rev, now_fn, gen)
            elif op_kind == "bad_claim_rev":
                target_id = active_load.load_id if active_load else gen()
                rev = (active_load.revision + 99) if active_load else 99
                state, _ = claim_load(state, target_id, actor, rev, now_fn, gen)
            elif op_kind == "pickup":
                target_id = active_load.load_id if active_load else gen()
                rev = active_load.revision if active_load else 1
                state, _ = pickup_load(state, target_id, actor, rev, now_fn, gen)
            elif op_kind == "deliver":
                target_id = active_load.load_id if active_load else gen()
                rev = active_load.revision if active_load else 1
                state, _ = deliver_load(state, target_id, actor, rev, now_fn, gen)
            elif op_kind == "return":
                target_id = active_load.load_id if active_load else gen()
                rev = active_load.revision if active_load else 1
                state, _ = return_load(state, target_id, actor, rev, now_fn, gen)
        except DomainError:
            # Unchanged state on rejection
            assert state == snapshot_before
            continue

        # Invariants after every accepted transition:
        stock = validate_invariants(state)
        # 1. Stock conservation
        assert stock["received"] == (
            stock["available"] + stock["reserved"] + stock["inTransit"] + stock["delivered"]
        )
        # 2. Nonnegative units
        assert all(v >= 0 for v in stock.values())
        assert all(l.units >= 0 and l.to_deliver >= 0 and l.to_return >= 0 for l in state.loads.values())
        # 3. Single active load per site
        active_sites = [l.site for l in state.loads.values() if l.status in ACTIVE_LOAD_STATUSES]
        assert len(active_sites) == len(set(active_sites))
        # 4. Monotonic delivered
        for sc, site_obj in state.sites.items():
            assert site_obj.delivered >= prev_delivered[sc]
            prev_delivered[sc] = site_obj.delivered
        # 5. Actor ownership
        for l in state.loads.values():
            if l.status == "OPEN":
                assert l.owner == "none"
            elif l.status in ("CLAIMED", "OUT", "RETURN_DUE"):
                assert l.owner in ("v1", "v2")
        # 6. V2 capacity cap
        if state.policy.capacity is not None:
            for l in state.loads.values():
                assert l.units <= state.policy.capacity
