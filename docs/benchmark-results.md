# Niyojan V2 Seeded Allocator Benchmark (Simulated)

> **Simulated evaluation notice:** All 200 scenarios are synthetic snapshots generated deterministically from seed `20261217` and do not represent field deployments.

## Summary

- **Seed:** `20261217`
- **Cases:** `200`
- **Policies compared:** `niyojan_v2` (actual shared V2 allocator), `fcfs_preserve` (first-confirmed-first-served preserving existing reservations including excess), `fcfs_release` (first-confirmed-first-served releasing excess as a control).

## Overall Metrics (Simulated)

| Policy | Total Uncovered | Priority-Weighted Uncovered | Coverage Rate | Mean Site Coverage | Unused Stock | Res. Changes (Count / Units) | Conservation Violations |
|---|---:|---:|---:|---:|---:|---:|---:|
| `niyojan_v2` | 6131 | 50069 | 0.4406 | 0.4878 | 456 | 519 / 4469 | 0 |
| `fcfs_preserve` | 6572 | 66276 | 0.4003 | 0.4894 | 463 | 447 / 3594 | 0 |
| `fcfs_release` | 6127 | 59303 | 0.4409 | 0.5236 | 452 | 538 / 4473 | 0 |

## Win / Tie / Loss Counts (`niyojan_v2` vs Baselines)

| Comparison | Metric | Wins | Ties | Losses |
|---|---|---:|---:|---:|
| vs `fcfs_preserve` | Priority-weighted uncovered | 111 | 89 | 0 |
| vs `fcfs_preserve` | Total uncovered | 43 | 132 | 25 |
| vs `fcfs_preserve` | Unused available stock | 24 | 145 | 31 |
| vs `fcfs_release` | Priority-weighted uncovered | 82 | 118 | 0 |
| vs `fcfs_release` | Total uncovered | 8 | 165 | 27 |
| vs `fcfs_release` | Unused available stock | 8 | 165 | 27 |

## Scenario Categories (Simulated)

| Category | Cases | `niyojan_v2` Weighted Uncov. | `fcfs_release` Weighted Uncov. | `fcfs_preserve` Weighted Uncov. | W/T/L vs `fcfs_preserve` (Weighted) | W/T/L vs `fcfs_release` (Weighted) |
|---|---:|---:|---:|---:|---|---|
| `scarcity_priority` | 40 | 13256 | 18791 | 18791 | 21/19/0 | 21/19/0 |
| `excess_release_reallocation` | 40 | 19932 | 21208 | 28181 | 38/2/0 | 9/31/0 |
| `capacity_constrained` | 40 | 3924 | 4248 | 4248 | 14/26/0 | 14/26/0 |
| `in_transit_mixed` | 40 | 12263 | 14287 | 14287 | 18/22/0 | 18/22/0 |
| `baseline_tie_or_advantage` | 40 | 694 | 769 | 769 | 20/20/0 | 20/20/0 |

## Notable Simulated Cases

- **largest_niyojan_weighted_gain** (`case-146`, `scarcity_priority`): Scarce stock (65/106) across 6 sites with mixed priorities. Weighted uncovered: `niyojan_v2=351`, `fcfs_release=1700`, `fcfs_preserve=1700`; Total uncovered: `niyojan_v2=41`, `fcfs_release=41`, `fcfs_preserve=41`.
- **observed_tie_with_baselines** (`case-001`, `scarcity_priority`): Scarce stock (24/52) across 3 sites with mixed priorities. Weighted uncovered: `niyojan_v2=717`, `fcfs_release=717`, `fcfs_preserve=717`; Total uncovered: `niyojan_v2=48`, `fcfs_release=48`, `fcfs_preserve=48`.
- **observed_baseline_favored_total_uncovered** (`case-010`, `baseline_tie_or_advantage`): Minimum-fill trade-off where Niyojan wins weighted uncovered and FCFS wins raw uncovered. Weighted uncovered: `niyojan_v2=12`, `fcfs_release=15`, `fcfs_preserve=15`; Total uncovered: `niyojan_v2=6`, `fcfs_release=5`, `fcfs_preserve=5`.
