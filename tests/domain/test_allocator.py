"""Unit tests for deterministic allocator and Night Hub 30-blanket fixture."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

import pytest

from domain.allocator import compute_proposal
from domain.fixture import format_utc_ms, initialize_round
from domain.invariants import DomainError, LoadState, RoundState, SiteState, validate_invariants
from domain.transitions import approve_proposal, edit_need
from models import CreateRequest, InitialCustom, InitialDemo, SiteInput, TokenHashes

FIXED_NOW = datetime(2026, 12, 16, 18, 0, 0, tzinfo=timezone.utc)


def _hashes() -> TokenHashes:
    return TokenHashes(
        coordinator="a" * 64,
        v1="b" * 64,
        v2="c" * 64,
    )


def _uuid_gen():
    counter = 0

    def _next() -> str:
        nonlocal counter
        counter += 1
        return str(uuid.UUID(int=counter, version=4))

    return _next


def _make_demo_state() -> RoundState:
    req = CreateRequest(
        roundId=str(uuid.UUID(int=999, version=4)),
        tokenHashes=_hashes(),
        initial=InitialDemo(mode="demo"),
    )
    state, _ = initialize_round(req, "fp-demo", lambda: FIXED_NOW, _uuid_gen())
    return state


def _make_custom_state(received: int, sites: list[tuple[str, int, int, int, int]]) -> RoundState:
    """Create custom state with sites=(code, need, minimum, priority, offset_sec)."""
    site_map: dict[str, SiteState] = {}
    for code, need, minimum, priority, offset_sec in sites:
        site_map[code] = SiteState(
            site=code,
            need=need,
            minimum=minimum,
            priority=priority,
            confirmed_at=format_utc_ms(FIXED_NOW + timedelta(seconds=offset_sec)),
            delivered=0,
        )
    return RoundState(
        round_id=str(uuid.UUID(int=100)),
        schema_version=1,
        version=1,
        received=received,
        available=received,
        sites=site_map,
        loads={},
        creation_fingerprint="fp-custom",
        expires_at=format_utc_ms(FIXED_NOW + timedelta(hours=8)),
        ttl_epoch=int((FIXED_NOW + timedelta(hours=8)).timestamp()),
        role_digests={"coordinator": "a" * 64, "v1": "b" * 64, "v2": "c" * 64},
    )


@pytest.mark.domain
def test_night_hub_30_blanket_fixture_initial_and_v2_split() -> None:
    state = _make_demo_state()
    assert state.version == 1
    assert state.received == 30
    assert state.available == 10
    assert len(state.loads) == 1
    load_a = next(iter(state.loads.values()))
    assert load_a.site == "A"
    assert load_a.status == "OPEN"
    assert load_a.units == 20
    assert load_a.revision == 1

    # Preview at v1: B needs 15 (only 10 avail -> HELD shortBy 5), C needs 12 (10 avail -> HELD shortBy 2)
    p1 = compute_proposal(state, str(uuid.UUID(int=10)))
    assert p1.available_after == 10
    assert not p1.has_changes
    by_site = {c.site: c for c in p1.changes}
    assert by_site["A"].before == 20 and by_site["A"].after == 20 and by_site["A"].reason == "UNCHANGED"
    assert by_site["B"].before == 0 and by_site["B"].after == 0 and by_site["B"].short_by == 5 and by_site["B"].reason == "HELD"
    assert by_site["C"].before == 0 and by_site["C"].after == 0 and by_site["C"].short_by == 2 and by_site["C"].reason == "HELD"

    # Edit A to 8 -> v2, then preview -> A releases 12, B gets 15, C held shortBy 5, availableAfter = 7
    state_v2, _ = edit_need(state, "A", 1, 8, lambda: FIXED_NOW + timedelta(seconds=10), _uuid_gen())
    p2 = compute_proposal(state_v2, str(uuid.UUID(int=11)))
    assert p2.has_changes
    assert p2.available_after == 7
    by_site2 = {c.site: c for c in p2.changes}
    assert (by_site2["A"].before, by_site2["A"].after, by_site2["A"].reason) == (20, 8, "RELEASE")
    assert (by_site2["B"].before, by_site2["B"].after, by_site2["B"].reason) == (0, 15, "ALLOCATE")
    assert (by_site2["C"].before, by_site2["C"].after, by_site2["C"].short_by, by_site2["C"].reason) == (0, 0, 5, "HELD")


@pytest.mark.domain
def test_deterministic_ties_priority_time_then_ascii() -> None:
    # Same priority=1, same confirmed_at=0 -> ASCII order: A1 before A2 before B
    state = _make_custom_state(
        received=10,
        sites=[
            ("B", 10, 5, 1, 0),
            ("A2", 10, 5, 1, 0),
            ("A1", 10, 5, 1, 0),
        ],
    )
    prop = compute_proposal(state, "p-tie")
    by_site = {c.site: c for c in prop.changes}
    assert by_site["A1"].after == 10
    assert by_site["A2"].after == 0
    assert by_site["B"].after == 0
    assert prop.available_after == 0

    # Earlier confirmedAt wins over ASCII order when priority is equal
    state2 = _make_custom_state(
        received=10,
        sites=[
            ("Z", 10, 5, 1, -60),
            ("A", 10, 5, 1, 0),
        ],
    )
    prop2 = compute_proposal(state2, "p-time")
    by_site2 = {c.site: c for c in prop2.changes}
    assert by_site2["Z"].after == 10
    assert by_site2["A"].after == 0


@pytest.mark.domain
def test_zero_stock_all_held() -> None:
    state = _make_custom_state(
        received=0,
        sites=[("A", 10, 5, 1, 0), ("B", 5, 5, 2, 0)],
    )
    prop = compute_proposal(state, "p-zero")
    assert not prop.has_changes
    assert prop.available_after == 0
    by_site = {c.site: c for c in prop.changes}
    assert by_site["A"].reason == "HELD" and by_site["A"].short_by == 5
    assert by_site["B"].reason == "HELD" and by_site["B"].short_by == 5


@pytest.mark.domain
def test_skip_unfillable_high_priority_and_allocate_lower_priority() -> None:
    state = _make_custom_state(
        received=10,
        sites=[
            ("A", 15, 15, 1, -10),  # needs 15 min 15 -> cannot fill from 10
            ("B", 8, 5, 2, 0),     # needs 8 min 5 -> fills 8 from 10
        ],
    )
    prop = compute_proposal(state, "p-skip")
    by_site = {c.site: c for c in prop.changes}
    assert by_site["A"].after == 0 and by_site["A"].reason == "HELD" and by_site["A"].short_by == 5
    assert by_site["B"].after == 8 and by_site["B"].reason == "ALLOCATE"
    assert prop.available_after == 2


@pytest.mark.domain
def test_minimum_applies_to_increments_on_top_up() -> None:
    state = _make_custom_state(
        received=20,
        sites=[("A", 10, 6, 1, 0)],
    )
    # Give A an existing OPEN load of 5, leaving 15 available
    state.available = 15
    state.loads["l1"] = LoadState(
        load_id="l1", site="A", status="OPEN", owner="none", revision=1, units=5, to_deliver=0, to_return=0
    )
    # Gap is 10 - 5 = 5, which is < minimum 6 -> HELD, no top-up!
    prop = compute_proposal(state, "p-inc-hold")
    assert prop.changes[0].before == 5
    assert prop.changes[0].after == 5
    assert prop.changes[0].reason == "HELD"
    assert prop.changes[0].short_by == 1

    # Now raise need to 11 -> gap = 6 >= minimum 6 -> ALLOCATE to 11
    state.sites["A"].need = 11
    prop2 = compute_proposal(state, "p-inc-ok")
    assert prop2.changes[0].after == 11
    assert prop2.changes[0].reason == "ALLOCATE"


@pytest.mark.domain
def test_release_to_zero_cancels_load_on_approve() -> None:
    state = _make_custom_state(received=10, sites=[("A", 10, 5, 1, 0)])
    state.available = 0
    state.loads["l1"] = LoadState(
        load_id="l1", site="A", status="CLAIMED", owner="v1", revision=2, units=10, to_deliver=0, to_return=0
    )
    state_v2, _ = edit_need(state, "A", 1, 0, lambda: FIXED_NOW, _uuid_gen())
    prop = compute_proposal(state_v2, "p-zero-rel")
    assert prop.changes[0].before == 10
    assert prop.changes[0].after == 0
    assert prop.changes[0].reason == "RELEASE"
    assert prop.available_after == 10

    state_v3, approved_prop, _ = approve_proposal(
        state_v2, prop, state_v2.version, lambda: FIXED_NOW, _uuid_gen()
    )
    assert approved_prop.status == "APPROVED"
    assert state_v3.available == 10
    assert state_v3.loads["l1"].status == "CANCELLED"
    assert state_v3.loads["l1"].units == 0
    validate_invariants(state_v3)


@pytest.mark.domain
def test_below_minimum_remainder_on_reduction_is_valid() -> None:
    state = _make_custom_state(received=10, sites=[("A", 10, 5, 1, 0)])
    state.available = 0
    state.loads["l1"] = LoadState(
        load_id="l1", site="A", status="OPEN", owner="none", revision=1, units=10, to_deliver=0, to_return=0
    )
    state_v2, _ = edit_need(state, "A", 1, 3, lambda: FIXED_NOW, _uuid_gen())
    prop = compute_proposal(state_v2, "p-below-min")
    assert prop.changes[0].before == 10
    assert prop.changes[0].after == 3
    assert prop.changes[0].reason == "RELEASE"
    assert prop.available_after == 7


@pytest.mark.domain
def test_partial_grant_and_noop_proposal_rejected() -> None:
    state = _make_custom_state(received=12, sites=[("A", 20, 5, 1, 0)])
    prop = compute_proposal(state, "p-partial")
    assert prop.changes[0].after == 12
    assert prop.changes[0].remaining == 8
    assert prop.changes[0].reason == "PARTIAL"
    assert prop.available_after == 0

    state_v2, _, _ = approve_proposal(state, prop, state.version, lambda: FIXED_NOW, _uuid_gen())
    # Now pool is 0, A has 12, remaining 8 -> no-op proposal
    noop = compute_proposal(state_v2, "p-noop")
    assert not noop.has_changes
    with pytest.raises(DomainError) as exc_info:
        approve_proposal(state_v2, noop, state_v2.version, lambda: FIXED_NOW, _uuid_gen())
    assert exc_info.value.status == 409
    assert exc_info.value.code == "NO_CHANGES"


@pytest.mark.domain
def test_v2_capacity_and_weight_ordering() -> None:
    from domain.invariants import PolicyConfig, ProposalLine, RoundState

    # 2-site / 6-need / 6-avail / 4-cap scenario
    state = _make_custom_state(
        received=6,
        sites=[("A", 6, 1, 1, 0), ("B", 6, 1, 2, 0)],
    )
    state.policy = PolicyConfig(capacity=4, weights={"1": 3, "2": 2, "3": 1})
    prop = compute_proposal(state, "p-v2-cap")
    by_site = {c.site: c for c in prop.changes}
    assert by_site["A"].after == 4
    assert by_site["A"].remaining == 2
    assert by_site["A"].reason == "PARTIAL"
    assert by_site["A"].blockers == ["CAPACITY"]
    assert by_site["B"].after == 2
    assert by_site["B"].remaining == 4
    assert by_site["B"].reason == "PARTIAL"
    assert by_site["B"].blockers == ["CAPACITY", "LOW_STOCK"]
    assert prop.available_after == 0

    # Custom weights: priority 2 weighted higher than priority 1
    state2 = _make_custom_state(
        received=4,
        sites=[("A", 4, 4, 1, 0), ("B", 4, 4, 2, 0)],
    )
    state2.policy = PolicyConfig(capacity=4, weights={"1": 1, "2": 10, "3": 1})
    prop2 = compute_proposal(state2, "p-v2-weight")
    by_site2 = {c.site: c for c in prop2.changes}
    assert by_site2["B"].after == 4
    assert by_site2["B"].reason == "ALLOCATE"
    assert by_site2["A"].after == 0
    assert by_site2["A"].reason == "HELD"
    assert by_site2["A"].blockers == ["LOW_STOCK"]


@pytest.mark.domain
def test_v2_capacity_below_minimum_and_multiple_blockers() -> None:
    from domain.invariants import PolicyConfig

    # capacity < site.minimum -> CAPACITY_BELOW_MINIMUM; lower-weight site still gets stock
    state = _make_custom_state(
        received=6,
        sites=[("A", 6, 5, 1, 0), ("B", 6, 2, 2, 0)],
    )
    state.policy = PolicyConfig(capacity=4, weights={"1": 10, "2": 2, "3": 1})
    prop = compute_proposal(state, "p-cap-min")
    by_site = {c.site: c for c in prop.changes}
    assert by_site["A"].after == 0
    assert by_site["A"].reason == "HELD"
    assert by_site["A"].short_by == 1
    assert by_site["A"].blockers == ["CAPACITY_BELOW_MINIMUM"]
    assert by_site["B"].after == 4
    assert by_site["B"].reason == "PARTIAL"
    assert by_site["B"].blockers == ["CAPACITY"]

    # Multiple limiting factors: both capacity < gap and pool < gap
    state_multi = _make_custom_state(
        received=4,
        sites=[("A", 6, 2, 1, 0)],
    )
    state_multi.policy = PolicyConfig(capacity=4, weights={"1": 3, "2": 2, "3": 1})
    prop_multi = compute_proposal(state_multi, "p-multi")
    assert prop_multi.changes[0].reason == "PARTIAL"
    assert prop_multi.changes[0].blockers == ["CAPACITY", "LOW_STOCK"]

    # gap < site.minimum with ample stock & capacity -> BELOW_MINIMUM
    state_gap = _make_custom_state(
        received=17,
        sites=[("A", 10, 4, 1, 0)],
    )
    state_gap.available = 10
    state_gap.loads["l1"] = LoadState(
        load_id="l1", site="A", status="OPEN", owner="none", revision=1, units=7, to_deliver=0, to_return=0
    )
    prop_gap = compute_proposal(state_gap, "p-gap-min")
    assert prop_gap.changes[0].reason == "HELD"
    assert prop_gap.changes[0].blockers == ["BELOW_MINIMUM"]


@pytest.mark.domain
def test_v2_legacy_state_and_proposal_decoding() -> None:
    from domain.invariants import PolicyConfig, ProposalLine, RoundState

    state = _make_custom_state(received=10, sites=[("A", 5, 1, 1, 0)])
    raw_state = state.to_dict()
    raw_state.pop("policy")
    decoded_state = RoundState.from_dict(raw_state)
    assert decoded_state.policy == PolicyConfig(capacity=None, weights={"1": 3, "2": 2, "3": 1})

    raw_line = {
        "site": "A",
        "before": 0,
        "after": 5,
        "remaining": 0,
        "shortBy": 0,
        "reason": "ALLOCATE",
    }
    decoded_line = ProposalLine.from_dict(raw_line)
    assert decoded_line.blockers == []


@pytest.mark.domain
def test_v3_hygiene_kits_pack_constraints() -> None:
    from domain.invariants import PolicyConfig, RoundState

    def _kit_state(received: int, sites: list[tuple[str, int, int, int, int]], cap: int | None = None) -> RoundState:
        st = _make_custom_state(received=received, sites=sites)
        st.resource_type = "hygiene_kits"
        st.pack_size = 5
        if cap is not None:
            st.policy = PolicyConfig(capacity=cap, weights={"1": 3, "2": 2, "3": 1})
        return st

    # 1. Exact fit: 15 kits = 3 packs
    p_exact = compute_proposal(_kit_state(20, [("A", 15, 15, 1, 0)]), "p-exact")
    assert p_exact.changes[0].after == 15
    assert p_exact.changes[0].remaining == 0
    assert p_exact.changes[0].reason == "ALLOCATE"
    assert p_exact.changes[0].blockers == []

    # 2. Impossible minimum: need=16, minimum=16, pack_size=5 -> max whole pack 15 < 16 -> HELD + PACK_SIZE_PREVENTS_ALLOCATION
    p_imp = compute_proposal(_kit_state(20, [("A", 16, 16, 1, 0)]), "p-imp")
    assert p_imp.changes[0].after == 0
    assert p_imp.changes[0].reason == "HELD"
    assert p_imp.changes[0].blockers == ["PACK_SIZE_PREVENTS_ALLOCATION"]

    # 3. min=16, need=20 -> 20 kits (4 packs)
    p_fit20 = compute_proposal(_kit_state(20, [("A", 20, 16, 1, 0)]), "p-fit20")
    assert p_fit20.changes[0].after == 20
    assert p_fit20.changes[0].reason == "ALLOCATE"

    # 4. Below-pack available stock (4 kits < pack_size 5) -> HELD + LOW_STOCK
    p_low = compute_proposal(_kit_state(4, [("A", 5, 5, 1, 0)]), "p-low")
    assert p_low.changes[0].after == 0
    assert p_low.changes[0].reason == "HELD"
    assert p_low.changes[0].blockers == ["LOW_STOCK"]

    # 5. Zero stock -> HELD + LOW_STOCK
    p_zero = compute_proposal(_kit_state(0, [("A", 5, 5, 1, 0)]), "p-zero")
    assert p_zero.changes[0].after == 0
    assert p_zero.changes[0].blockers == ["LOW_STOCK"]

    # 6. Capacity < 5 -> HELD (CAPACITY when min<=cap, CAPACITY_BELOW_MINIMUM when min>cap)
    p_cap1 = compute_proposal(_kit_state(20, [("A", 5, 1, 1, 0)], cap=4), "p-cap1")
    assert p_cap1.changes[0].after == 0
    assert p_cap1.changes[0].blockers == ["CAPACITY"]
    p_cap5 = compute_proposal(_kit_state(20, [("A", 5, 5, 1, 0)], cap=4), "p-cap5")
    assert p_cap5.changes[0].after == 0
    assert p_cap5.changes[0].blockers == ["CAPACITY_BELOW_MINIMUM"]

    # 7. Legacy blanket compatibility (pack_size=1): need=16, min=16 -> 16
    p_blanket = compute_proposal(_make_custom_state(20, [("A", 16, 16, 1, 0)]), "p-blanket")
    assert p_blanket.changes[0].after == 16
    assert p_blanket.changes[0].reason == "ALLOCATE"
