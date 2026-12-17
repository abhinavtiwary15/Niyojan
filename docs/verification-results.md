# Niyojan · Verification Results

All local, Playwright E2E, DynamoDB Local, and seeded benchmark results below were directly observed in the workspace (`c:\Users\abhin\Desktop\niyojan`). No blocked or unexecuted cloud checks are reported as passing.

## Enabled Milestones

1. **V1 · Night Round** (`mode: "design_v1"` & `"demo"`): Desktop allocation worksheet, live/projected comparison bars, `Edit confirmed need` sheet, `Approve this allocation?` alert dialog, stale proposal detection, grouped `Allocation ledger` with structured `movements`, and full `en`/`hi` parity.
2. **V2 · Volunteer Dispatch** (`DispatchView.tsx`): 58/42 queue & detail split (`All tasks`/`Unclaimed`/`In transit`/`Delivered` for Coordinator; `Available`/`My tasks`/`Completed` for Volunteer), URL query param state (`view`, `tab`, `task`), pickup/delivery confirmation dialogs, `409` stale task recovery, and `RETURN_DUE` revised-instruction flow.
3. **V3 · Resource Reuse & Hygiene-Kit Pack Constraints** (`mode: "design_v3_kits"`, `resourceType: "blankets" | "hygiene_kits"`, `packSize: 1 | 5`): Multi-resource session switching in `TopBar`, server-enforced whole-pack allocation/delivery/return, `PACK_SIZE_PREVENTS_ALLOCATION` blocker, and kit/pack formatting (`en`/`hi`).
4. **V3 · Coordinator JSON/CSV Export** (`exportReport.ts`, `exportLoader.ts`, `LedgerSection.tsx`): Coordinator-only client-side JSON summary (`reportSchemaVersion: 1`) and CRLF CSV ledger export using existing `GET /v1/rounds/{roundId}` and `GET /v1/rounds/{roundId}/ledger` (`beforeVersion=N+1` pinning, 1,000-event / 90s cap, formula neutralization).

## Release-Readiness Verdicts (V1–V3)

| Area | Verdict | Summary |
|---|---|---|
| **V1 · Night Round** | **PASS** | Contracts (`23/23` fixtures), OpenAPI 3.1 sync (`SHA256 0991916B2718E4C6F8C05E932A6D0B2CADD7262EEFABC3E203952D821B372A88`), `test_v1_design_gate.py` + `test_e2e_playwright.py`, and 7 V1 screenshots (`1440x900`, `1280x720`, `360x780`) pass. |
| **V2 · Volunteer Dispatch** | **PASS** | Policy capacity & priority weights, `test_v2_dispatch_gate.py` + `test_e2e_playwright.py` (English & Hindi, 360px, keyboard confirmation, `409` stale claim, volunteer `403` on `/ledger`), 4 V2 screenshots, and 200-case seeded benchmark (`seed=20261217`, 0 conservation violations) pass. |
| **V3 · Resource Reuse & Export** | **PASS** | `design_v3_kits` & whole-pack domain/contract/integration tests, `test_v3_resource_gate.py` (3 V3 screenshots), and `15/15` `node --test` export unit tests pass. |
| **DynamoDB Local** | **PASS (Prior Run) / SKIPPED (Post-Restart)** | Real `DynamoDBRepository` verified against `niyojan-dynamodb-local` (`127.0.0.1:8000`) with `NIYOJAN_REQUIRE_DB=1` (**`8/8` passed, `0` skipped in `5.44s`** prior to host restart). In the latest post-final-edit run, Docker Desktop daemon was stopped (`//./pipe/dockerDesktopLinuxEngine` unavailable), so `test_dynamodb_local.py` reported **8 skipped**. |
| **Lambda packaging** | **BLOCKED** | `Get-Command sam` exited `1` (`sam` CLI not installed); Docker `python:3.12-slim-bookworm` (`linux/amd64`) `pip install` timed out (`>8m`) and was cancelled. Locally, `infra/template.yaml` YAML passes and `handler.lambda_handler` is verified (`test_lambda_handler_entrypoint`). |
| **Hosted AWS / demo** | **BLOCKED** | `Get-Command aws` exited `1` (`aws` CLI not installed and no AWS credentials configured). Deployed API Gateway/Lambda, Amplify CORS, CloudWatch trace, and signed-out hosted UI remain unverified. |
| **Event eligibility** | **PENDING** | Pre-kickoff development record preserved; eligibility requires an organizer determination. |

---

## Real API vs Simulation Breakdown

- **Real Backend API (`handler.lambda_handler` + `local_server` with `InMemoryRepository`)**: All 5 Playwright E2E tests (`tests/browser/*`), all 8 contract tests (`tests/contract/*`), and all 20 InMemory integration tests (`tests/integration/*`) ran directly against the real Python HTTP handler, Pydantic validation, SHA-256 bearer auth, and domain engine.
- **Real DynamoDB Local (`DynamoDBRepository` + `amazon/dynamodb-local`)**: `8/8` tests in `tests/integration/test_dynamodb_local.py` passed prior to host restart; `8 skipped` in the latest run because Docker Desktop daemon is stopped.
- **Simulated Benchmark (`backend/src/benchmark.py`)**: 200 synthetic snapshots (`seed=20261217`) comparing `niyojan_v2`, `fcfs_preserve`, and `fcfs_release` (non-field data; labeled **Simulated data** in UI and outputs).

---

## Criterion-by-Criterion `DESIGN.md` Verification Matrix

| Area / Criterion | Implementation | Automated Test | Screenshot(s) |
|---|---|---|---|
| **V1 · Midnight rail, 64px header, 1280px max width, tokens** | `web/src/index.css`, `CoordinatorDashboard.tsx` | `test_v1_design_gate.py` | `screenshots/v1/v1-held-1440.png` |
| **V1 · Opening shortage (`Site B is 5 blankets short`), `Held` row, no Approve** | `fixture.py` (`design_v1`), `CoordinatorDashboard.tsx` | `test_v1_design_gate.py`, `test_api_validation.py` | `screenshots/v1/v1-held-1440.png` |
| **V1 · `Insufficient stock` (`Short by 5.`) on opening preview** | `allocator.py`, `CoordinatorDashboard.tsx` | `test_v1_design_gate.py` | `screenshots/v1/v1-insufficient-1440.png` |
| **V1 · `Edit confirmed need` 420px Sheet, whole-number validation, focus return** | `EditNeedSheet.tsx` | `test_v1_design_gate.py` | — |
| **V1 · 62/38 split, 24px proportional bars, `After approval` glacier band, `1280x720` & `360x780` no horizontal scroll** | `StockComparisonBar.tsx`, `CoordinatorDashboard.tsx` | `test_v1_design_gate.py` | `screenshots/v1/v1-pending-1440.png`, `v1-pending-1280.png`, `v1-pending-360.png` |
| **V1 · `Approve this allocation?` 460px Alert Dialog, `Back to review` focus, Escape preserves preview** | `ApproveAlertDialog.tsx` | `test_v1_design_gate.py` | — |
| **V1 · Second-session stale edit -> `Stale proposal`, zero new movements** | `transitions.py`, `CoordinatorDashboard.tsx` | `test_v1_design_gate.py`, `test_concurrency_races.py` | `screenshots/v1/v1-stale-1440.png` |
| **V1 · Single-flight approval, grouped ledger (`movements`), `30 of 30 accounted for`, reload persistence** | `transitions.py` (`movements`), `LedgerSection.tsx` | `test_v1_design_gate.py`, `test_api_validation.py` | `screenshots/v1/v1-approved-1440.png` |
| **V2 · `Open dispatch`, Coordinator queue (`All tasks`, `Unclaimed`, `In transit`, `Delivered`), URL params** | `CoordinatorDashboard.tsx`, `DispatchView.tsx` | `test_v2_dispatch_gate.py` | `screenshots/v2/v2-queue-1440.png` |
| **V2 · Volunteer `Available`/`My tasks`/`Completed`, `Claim task`, `409` stale claim recovery, `403` on `/ledger`** | `DispatchView.tsx`, `VolunteerView.tsx`, `handler.py` | `test_v2_dispatch_gate.py`, `test_idempotency_recovery.py` | `screenshots/v2/v2-claimed-1440.png` |
| **V2 · Keyboard pickup & delivery confirmation dialogs (`In transit` -> `Delivered`)** | `DispatchConfirmDialog.tsx`, `DispatchView.tsx` | `test_v2_dispatch_gate.py` | `screenshots/v2/v2-in-transit-1440.png`, `v2-completed-1440.png` |
| **V2 · Bilingual `en`/`hi` parity, 360px layout, revised `RETURN_DUE` instruction** | `messages.ts`, `DispatchView.tsx`, `CoordinatorDashboard.tsx` | `test_e2e_playwright.py` | — |
| **V3 · Resource selector (`Blankets` / `Hygiene kits`), multi-resource tab sessions, preview clear on switch** | `App.tsx`, `StartScreen.tsx`, `CoordinatorDashboard.tsx` | `test_v3_resource_gate.py` | `screenshots/v3/v3-kits-approved-1440.png` |
| **V3 · Whole-pack constraints (`packSize=5`, `40` kits), `Kits`/`किट` ledger header, `PACK_SIZE_PREVENTS_ALLOCATION`** | `allocator.py`, `transitions.py`, `invariants.py`, `LedgerSection.tsx` | `test_allocator.py`, `test_api_validation.py`, `test_idempotency_recovery.py`, `test_v3_resource_gate.py` | `screenshots/v3/v3-pack-blocker-1440.png`, `v3-kits-hindi-360.png` |
| **V3 · Coordinator JSON/CSV export (`reportSchemaVersion: 1`, `beforeVersion=N+1`, formula neutralization)** | `exportReport.ts`, `exportLoader.ts`, `LedgerSection.tsx` | `exportReport.test.ts` (8), `exportLoader.test.ts` (7), `test_e2e_playwright.py`, `test_v3_resource_gate.py` | — |

---

## Observed Check Results (Post-Final Edit)

### 1. V3 Export Unit Tests (`node --test`)
- **Command**: `node --test web/src/features/export/exportReport.test.ts web/src/features/export/exportLoader.test.ts`
- **Result**: **PASS** (**15 passed, 0 failed** across 2 suites in `185.80ms`).

### 2. Unified Verification Entry Point (`scripts/verify.ps1`)
- **Command**: `powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1`
- **Result**: **PASS** (exit code `0`, duration `48s`)
  - **`[1/4] Contracts`** (`contracts/` `npm run check`):
    - `openapi-typescript Niyojan.openapi.json -o generated/api.ts`: succeeded (`65.9ms`).
    - `redocly lint Niyojan.openapi.json`: valid with **0 errors** and **1 expected warning** (`info-license` on `#/info`).
    - `validate:fixtures`: **23 passed, 0 failed**.
    - Root `Niyojan.openapi.json` and `contracts/Niyojan.openapi.json` SHA-256 verified identical (`0991916B2718E4C6F8C05E932A6D0B2CADD7262EEFABC3E203952D821B372A88`).
  - **`[2/4] Frontend`** (`web/` `npm run typecheck`, `npm run lint`, `npm run build`):
    - `tsc --noEmit`: 0 errors.
    - `eslint .`: 0 errors (2 pre-existing `react-refresh/only-export-components` warnings in `web/src/i18n/locale.tsx`).
    - `tsc -b && vite build`: built `dist/index.html` (`0.78 kB`), `dist/assets/index-BWG6NxCt.css` (`24.32 kB`), `dist/assets/index-sWyrNTxb.js` (`360.92 kB`, 142 modules) in `716ms`.
  - **`[3/4] Pytest Suite`**: **50 passed, 8 skipped** in **32.95s**:
    - `tests/browser/`: **5 passed** (`test_e2e_playwright.py` (2), `test_v1_design_gate.py` (1), `test_v2_dispatch_gate.py` (1), `test_v3_resource_gate.py` (1)).
    - `tests/contract/`: **8 passed** (`test_openapi.py` (3), `test_api_validation.py` (5)).
    - `tests/domain/`: **17 passed** (`test_allocator.py` (12), `test_benchmark.py` (4), `test_properties.py` (1)).
    - `tests/integration/` (InMemory): **20 passed** (`test_golden_scenario.py` (1), `test_concurrency_races.py` (4), `test_idempotency_recovery.py` (15)).
    - `tests/integration/test_dynamodb_local.py`: **8 skipped** (Docker Desktop daemon not running on host; `8/8` passed prior to host restart).
  - **`[4/4] Infra YAML Validation`**: `infra/template.yaml YAML OK`.

### 3. Screenshot Artifacts
All screenshots saved under `C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\`:
- `v1/`: `v1-held-1440.png`, `v1-insufficient-1440.png`, `v1-pending-1440.png`, `v1-pending-1280.png`, `v1-pending-360.png`, `v1-stale-1440.png`, `v1-approved-1440.png` (7 files).
- `v2/`: `v2-queue-1440.png`, `v2-claimed-1440.png`, `v2-in-transit-1440.png`, `v2-completed-1440.png` (4 files).
- `v3/`: `v3-kits-approved-1440.png`, `v3-pack-blocker-1440.png`, `v3-kits-hindi-360.png` (3 files).

### 4. Seeded Allocator Benchmark (Simulated)
- **Command**: `$env:PYTHONPATH = "backend/src"; .\.venv\Scripts\python.exe -m benchmark --seed 20261217 --cases 200 --out-md docs/benchmark-results.md --out-json docs/benchmark-results.json`
- **Result**: **PASS** (exit code `0`, 200 synthetic cases, 0 conservation violations):
  - `niyojan_v2`: priority-weighted uncovered `50069`, total uncovered `6131`, coverage rate `0.4406`, mean site coverage `0.4878`, unused stock `456`, res. changes `519 / 4469`.
  - `fcfs_preserve`: priority-weighted uncovered `66276`, total uncovered `6572`, coverage rate `0.4003`.
  - `fcfs_release`: priority-weighted uncovered `59303`, total uncovered `6127`, coverage rate `0.4409`.
  - W/T/L `niyojan_v2`: `111/89/0` vs `fcfs_preserve` (priority-weighted), `82/118/0` vs `fcfs_release` (priority-weighted).

---

## Remaining Blockers & Owner Acceptance Checklist

1. **Docker Desktop / DynamoDB Local Re-run**: Start Docker Desktop and run `powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1 -RequireDb` to re-verify `test_dynamodb_local.py` (`8/8` passed prior to host restart; `8 skipped` in latest run).
2. **Lambda Packaging (`BLOCKED`)**: Install AWS SAM CLI and run `sam validate --template-file infra/template.yaml --lint` and `sam build --template-file infra/template.yaml`.
3. **Hosted AWS / Demo (`BLOCKED`)**: Install/configure AWS CLI credentials, run `sam deploy`, verify Amplify origin CORS (`ExposeHeaders: [Retry-After]`), and confirm CloudWatch traces.
4. **Human & Event Acceptance**: Native Hindi reader review of `hi` UI copy (V1 worksheet, V2 dispatch, V3 kits/packs & export), owner-led acceptance testing, and organizer determination on pre-kickoff development record.
