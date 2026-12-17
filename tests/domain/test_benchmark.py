"""Tests for seeded Niyojan V2 allocator benchmark and baseline comparators."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import uuid

import pytest

import benchmark
from domain.invariants import LoadState, PolicyConfig, RoundState, SiteState

FIXED_NOW = datetime(2026, 12, 17, 0, 0, 0, tzinfo=timezone.utc)


def _ts(offset_sec: int) -> str:
    return (FIXED_NOW + timedelta(seconds=offset_sec)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _make_state(
    available: int,
    sites: dict[str, SiteState],
    loads: dict[str, LoadState],
    policy: PolicyConfig | None = None,
) -> RoundState:
    delivered = sum(s.delivered for s in sites.values())
    reserved = sum(l.units for l in loads.values() if l.status in ("OPEN", "CLAIMED"))
    in_transit = sum(l.units for l in loads.values() if l.status in ("OUT", "RETURN_DUE"))
    return RoundState(
        round_id=str(uuid.UUID(int=1, version=4)),
        schema_version=1,
        version=2,
        received=available + reserved + in_transit + delivered,
        available=available,
        sites=sites,
        loads=loads,
        creation_fingerprint="fp-test",
        expires_at=_ts(8 * 3600),
        ttl_epoch=int((FIXED_NOW + timedelta(hours=8)).timestamp()),
        role_digests={"coordinator": "a" * 64, "v1": "b" * 64, "v2": "c" * 64},
        policy=policy or PolicyConfig(),
    )


@pytest.mark.domain
def test_benchmark_reproducible_and_conserves_stock() -> None:
    r1 = benchmark.run_benchmark(20261217, 30)
    r2 = benchmark.run_benchmark(20261217, 30)
    assert r1 == r2
    assert r1["simulated"] is True
    assert r1["seed"] == 20261217
    assert r1["cases"] == 30
    for policy_name in benchmark.POLICY_NAMES:
        assert r1["policies"][policy_name]["conservation_violations"] == 0


@pytest.mark.domain
def test_fcfs_preserve_vs_fcfs_release_vs_niyojan_v2() -> None:
    # A (P3, confirmed first) has an OPEN load of 12 but need dropped to 4 (excess 8).
    # B (P2, confirmed second) needs 6, min 4.
    # C (P1, confirmed third) needs 8, min 4.
    # Available = 0.
    load_a = LoadState(
        load_id=str(uuid.UUID(int=10, version=4)),
        site="A",
        status="OPEN",
        owner="none",
        revision=1,
        units=12,
        to_deliver=0,
        to_return=0,
    )
    state = _make_state(
        available=0,
        sites={
            "A": SiteState("A", need=4, minimum=2, priority=3, confirmed_at=_ts(0), delivered=0),
            "B": SiteState("B", need=6, minimum=4, priority=2, confirmed_at=_ts(60), delivered=0),
            "C": SiteState("C", need=8, minimum=4, priority=1, confirmed_at=_ts(120), delivered=0),
        },
        loads={load_a.load_id: load_a},
    )

    p_preserve = benchmark.run_policy(state, "fcfs_preserve", "p1")
    p_release = benchmark.run_policy(state, "fcfs_release", "p2")
    p_niyojan = benchmark.run_policy(state, "niyojan_v2", "p3")

    by_preserve = {c.site: c.after for c in p_preserve.changes}
    by_release = {c.site: c.after for c in p_release.changes}
    by_niyojan = {c.site: c.after for c in p_niyojan.changes}

    # fcfs_preserve keeps A's 12 (including 8 excess), leaving B=0, C=0
    assert by_preserve == {"A": 12, "B": 0, "C": 0}
    # fcfs_release releases 8 from A, then serves B (confirmed earlier) before C
    assert by_release == {"A": 4, "B": 6, "C": 0}
    # niyojan_v2 releases 8 from A, then serves C (priority 1) before B
    assert by_niyojan == {"A": 4, "B": 0, "C": 8}

    # Coverage on A is capped at confirmed need (4), not 12
    m_preserve = benchmark.evaluate_case_policy(state, p_preserve)
    assert m_preserve["covered_units"] == 4
    assert m_preserve["total_uncovered"] == 14
    assert m_preserve["conservation_violation"] == 0


@pytest.mark.domain
def test_in_transit_coverage_counts_custody_once_and_respects_capacity() -> None:
    load_out = LoadState(
        load_id=str(uuid.UUID(int=20, version=4)),
        site="A",
        status="OUT",
        owner="v1",
        revision=2,
        units=8,
        to_deliver=5,
        to_return=3,
    )
    state = _make_state(
        available=10,
        sites={
            "A": SiteState("A", need=8, minimum=2, priority=1, confirmed_at=_ts(0), delivered=3),
            "B": SiteState("B", need=10, minimum=3, priority=2, confirmed_at=_ts(60), delivered=0),
        },
        loads={load_out.load_id: load_out},
        policy=PolicyConfig(capacity=6, weights={"1": 3, "2": 2, "3": 1}),
    )

    prop = benchmark.run_policy(state, "niyojan_v2", "p-cap")
    metrics = benchmark.evaluate_case_policy(state, prop)
    by_site = {c.site: c.after for c in prop.changes}

    assert by_site["A"] == 0
    assert by_site["B"] == 6  # Capped by policy capacity 6
    # A covered = min(8, 3 delivered + 5 planned_delivery) = 8; B covered = 6 -> total 14
    assert metrics["covered_units"] == 14
    assert metrics["total_uncovered"] == 4
    assert metrics["unused_available_stock"] == 4
    assert metrics["conservation_violation"] == 0


@pytest.mark.domain
def test_benchmark_cli_writes_outputs_and_observes_tie_and_baseline_advantage(
    tmp_path: Path,
) -> None:
    out_md = tmp_path / "bench.md"
    out_json = tmp_path / "bench.json"

    rc = benchmark.main(
        [
            "--seed",
            "20261217",
            "--cases",
            "20",
            "--out-md",
            str(out_md),
            "--out-json",
            str(out_json),
        ]
    )
    assert rc == 0
    assert out_md.exists()
    assert out_json.exists()

    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["simulated"] is True
    assert payload["seed"] == 20261217
    assert payload["cases"] == 20
    assert set(payload["categories"].keys()) == set(benchmark.SCENARIO_CATEGORIES)
    assert payload["comparisons"]["niyojan_v2_vs_fcfs_preserve"]["priority_weighted_uncovered"]["ties"] >= 1
    assert payload["comparisons"]["niyojan_v2_vs_fcfs_preserve"]["total_uncovered"]["losses"] >= 1

    md_text = out_md.read_text(encoding="utf-8")
    assert "Simulated" in md_text
    assert "20261217" in md_text
