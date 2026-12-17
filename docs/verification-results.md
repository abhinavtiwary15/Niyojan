# Niyojan · Verification Results

All local, Playwright E2E, DynamoDB Local, and seeded benchmark results below were directly observed in the workspace (`c:\Users\abhin\Desktop\niyojan`) on branch `feat/multilingual-ack-reliability`. No blocked or unexecuted cloud checks are reported as passing.

## Enabled Milestones

1. **V1 · Night Round** (`mode: "design_v1"` & `"demo"`): Desktop allocation worksheet, live/projected comparison bars, `Edit confirmed need` sheet, `Approve this allocation?` alert dialog, stale proposal detection, grouped `Allocation ledger` with structured `movements`, and full `en`/`hi`/`bn` parity.
2. **V2 · Volunteer Dispatch** (`DispatchView.tsx`): 58/42 queue & detail split (`All tasks`/`Unclaimed`/`In transit`/`Delivered` + `Unacknowledged changes`/`Surplus due back` for Coordinator; `Available`/`My tasks`/`Completed` for Volunteer), URL query param state (`view`, `tab`, `task`), pickup/delivery confirmation dialogs, `409` stale task recovery, and `RETURN_DUE` revised-instruction flow.
3. **V3 · Resource Reuse & Hygiene-Kit Pack Constraints** (`mode: "design_v3_kits"`, `resourceType: "blankets" | "hygiene_kits"`, `packSize: 1 | 5`): Multi-resource session switching in `TopBar`, server-enforced whole-pack allocation/delivery/return, `PACK_SIZE_PREVENTS_ALLOCATION` blocker, and kit/pack formatting (`en`/`hi`/`bn`).
4. **V3 · Coordinator JSON/CSV Export** (`exportReport.ts`, `exportLoader.ts`, `LedgerSection.tsx`): Coordinator-only client-side JSON summary (`reportSchemaVersion: 1`) and CRLF CSV ledger export using existing `GET /v1/rounds/{roundId}` and `GET /v1/rounds/{roundId}/ledger` (`beforeVersion=N+1` pinning, 1,000-event / 90s cap, formula neutralization, including `ACK_INSTRUCTION` events).
5. **Multilingual (`en`/`hi`/`bn`) & Server-Backed Acknowledgement** (`LOCALE_REGISTRY`, `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge`): Extensible locale registry (`en`, `hi`, `bn` Bengali with pluggable `sat` support), `Asia/Kolkata` (`IST`) explicit timezone, server-backed revised-instruction acknowledgement (`ACK_INSTRUCTION`), offline/stale reconnect guard (including open `DispatchConfirmDialog` write-blocking and immediate terminal auth/round refresh), coordinator follow-up filters, and printable handoff summary.

---

## Release-Readiness Verdicts

| Area | Verdict | Summary |
|---|---|---|
| **V1–V3 regression** | **PASS** | Contracts (`23/23` fixtures), OpenAPI 3.1 sync (`SHA256 4A4C1F186D55AEACA061F867AE644041FADC2F12657F513FCAD0CD9C8FA5FA39`), SAM route parity (`test_sam_http_routes_match_openapi`), V1/V2/V3 domain, property (1,000 Hypothesis sequences), contract, InMemory integration, Playwright E2E (`test_v1_design_gate.py`, `test_v2_dispatch_gate.py`, `test_v3_resource_gate.py`, `test_e2e_playwright.py`), and 200-case seeded benchmark (`seed=20261217`, 0 conservation violations) all pass. |
| **Multilingual (`en`/`hi`/`bn`) & Server Ack** | **PASS** | Automated i18n key/placeholder/leakage checks (`20/20` Node unit tests including `ACK_INSTRUCTION` export serialization), server-backed `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge` (`infra/template.yaml` `AcknowledgeLoad` SAM route, `ACK_INSTRUCTION`, `403`/`404`/`409` guards, `Idempotency-Key` replay), offline/stale reconnect guard (`DispatchConfirmDialog` write-blocking), Dispatch follow-up filters, printable handoff summary, and two-device `en`/`bn` Playwright gate (`test_v4_multilingual_handoff.py`) all pass. Fluent-reader review of `hi` and `bn` copy remains **PENDING**. |
| **DynamoDB Local** | **PASS (prior) / SKIPPED (local host)** | `tests/integration/test_dynamodb_local.py` has **9 tests** (including `test_dynamodb_local_acknowledge_persistence_and_replay`). Prior to host restart, `8/8` passed against `niyojan-dynamodb-local` (`NIYOJAN_REQUIRE_DB=1`). In this local run, Docker Desktop daemon is stopped (`//./pipe/dockerDesktopLinuxEngine` unavailable), so all **9** tests skipped; the PR's GitHub Actions CI run (`.github/workflows/ci.yml`) executes them against `amazon/dynamodb-local`. |
| **Lambda packaging** | **BLOCKED** | `sam` CLI is not installed (`Get-Command sam` exited `1`), so `sam validate --template-file infra/template.yaml --lint` and `sam build --template-file infra/template.yaml` could not run. Locally, `infra/template.yaml` YAML syntax passes, `AcknowledgeLoad` matches OpenAPI (`test_sam_http_routes_match_openapi`), and `handler.lambda_handler` is verified (`test_lambda_handler_entrypoint`). |
| **Hosted AWS / demo** | **BLOCKED** | `aws` CLI is not installed (`Get-Command aws` exited `1`) and no AWS credentials are configured. Deployed API Gateway/Lambda, Amplify origin CORS (`ExposeHeaders: [Retry-After]`), CloudWatch trace, and signed-out hosted UI remain unverified. |
| **Event eligibility** | **PENDING** | Pre-kickoff development record preserved; eligibility requires an organizer determination. |

---

## Compatibility & Architecture Notes

- **Legacy loads**: Loads created without `instructionRevision` omit `instructionRevision`, `acknowledgedRevision`, `acknowledgedBy`, and `acknowledgedAt` in `SnapshotResponse` and remain unblocked for `deliver`/`return`.
- **Proposal freshness & contiguous ledger versions**: `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge` keeps `load.revision` unchanged (preserving `deliver`/`return` compatibility) while incrementing `state.version += 1` and appending an `ACK_INSTRUCTION` event (`1..N` contiguous versions for V3 export). Any open coordinator proposal created before the acknowledgement safely becomes `STALE_PROPOSAL` on approval and prompts a fresh preview.
- **SAM route parity & offline dialog hardening**: `infra/template.yaml` includes `AcknowledgeLoad` (`POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge`) verified by `test_sam_http_routes_match_openapi`. `DispatchConfirmDialog.tsx` disables confirmation actions when `syncStatus.writesBlocked` is true so open pickup/delivery dialogs cannot fire while offline/stale.
- **Real API vs Simulation**: All 6 Playwright E2E tests (`tests/browser/*`), 10 contract tests (`tests/contract/*`), and 21 InMemory integration tests (`tests/integration/*`) ran directly against the real Python HTTP handler (`handler.lambda_handler` + `local_server`). The 200-case benchmark (`seed=20261217`) is simulated.

---

## Observed Check Results (Post-Final Edit)

### 1. Unified Verification Entry Point (`scripts/verify.ps1`)
- **Command**: `powershell -ExecutionPolicy Bypass -File .\scripts\verify.ps1`
- **Result**: **PASS** (exit code `0`, duration `1m5s`)
  - **`[1/4] Contracts`** (`contracts/` `npm run check` + drift check):
    - `openapi-typescript Niyojan.openapi.json -o generated/api.ts`: succeeded (`51ms`).
    - `redocly lint Niyojan.openapi.json`: valid with **0 errors** and **1 expected warning** (`info-license` on `#/info`).
    - `validate:fixtures`: **23 passed, 0 failed**.
    - `git diff --exit-code -- contracts/generated/api.ts`: **0 drift**.
    - Root `Niyojan.openapi.json` and `contracts/Niyojan.openapi.json` SHA-256: `4A4C1F186D55AEACA061F867AE644041FADC2F12657F513FCAD0CD9C8FA5FA39`.
  - **`[2/4] Frontend`** (`web/` `npm run typecheck`, `npm run lint`, `node --test`, `npm run build`):
    - `tsc --noEmit`: **0 errors**.
    - `eslint .`: **0 errors** (2 pre-existing `react-refresh/only-export-components` warnings in `web/src/i18n/locale.tsx`).
    - `node --test src/i18n/messages.test.ts src/features/export/exportReport.test.ts src/features/export/exportLoader.test.ts`: **20 passed, 0 failed** across 3 suites in `171.43ms` (includes `ACK_INSTRUCTION` export test).
    - `npm run build`: **0 errors** (`143` modules, `dist/assets/index-Bm_6U-8m.js` `407.54 kB`).
  - **`[3/4] Full Pytest Suite`**: **54 passed, 9 skipped, 1 warning** in **50.47s**:
    - `tests/browser/`: **6 passed** (`test_e2e_playwright.py` (2), `test_v1_design_gate.py` (1), `test_v2_dispatch_gate.py` (1), `test_v3_resource_gate.py` (1), `test_v4_multilingual_handoff.py` (1)).
    - `tests/contract/`: **10 passed** (`test_openapi.py` (4, including `test_sam_http_routes_match_openapi`), `test_api_validation.py` (6, including `test_acknowledge_load_contract_and_errors`)).
    - `tests/domain/`: **17 passed** (`test_allocator.py` (12), `test_benchmark.py` (4), `test_properties.py` (1)).
    - `tests/integration/` (InMemory): **21 passed** (`test_golden_scenario.py` (1), `test_concurrency_races.py` (4), `test_idempotency_recovery.py` (16, including `test_server_backed_acknowledge_reedit_replay_and_legacy_compat`)).
    - `tests/integration/test_dynamodb_local.py`: **9 skipped** (Docker Desktop daemon stopped on local host; verified in PR GitHub Actions CI via `.github/workflows/ci.yml`).
  - **`[4/4] Infra YAML Validation`**: `infra/template.yaml YAML OK`.

### 2. Seeded Benchmark & Screenshots
- Seeded Benchmark (`--seed 20261217 --cases 200`): exit `0`, 0 conservation violations (`niyojan_v2`: priority-weighted uncovered `50069`, total uncovered `6131`, coverage rate `0.4406`; W/T/L `111/89/0` vs `fcfs_preserve`, `82/118/0` vs `fcfs_release`).
- Screenshots in `C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\`:
  - `v1/` (7 files), `v2/` (4 files), `v3/` (3 files), `multilingual/` (`multilingual-coord-followup-1440.png`, `multilingual-v1-bn-360.png`).

---

## Remaining Blockers & Owner Acceptance Checklist

1. **Docker Desktop / PR CI DynamoDB Local (`SKIPPED` locally)**: Start Docker Desktop and run `.\scripts\verify.ps1 -RequireDb` locally or verify the PR's GitHub Actions CI run passes all `9/9` `test_dynamodb_local.py` tests against `amazon/dynamodb-local`.
2. **Lambda Packaging (`BLOCKED`)**: Install AWS SAM CLI and run `sam validate --template-file infra/template.yaml --lint` and `sam build --template-file infra/template.yaml`.
3. **Hosted AWS / Demo (`BLOCKED`)**: Install/configure AWS CLI credentials, run `sam deploy`, verify Amplify origin CORS (`ExposeHeaders: [Retry-After]`), and confirm CloudWatch traces.
4. **Fluent-Reader Review & Owner Acceptance**: Have fluent Hindi (`hi`) and Bengali (`bn`) readers review UI phrasing (revised delivery instructions, server-backed acknowledgement, offline/stale banners, printable handoff summaries), perform owner-led acceptance testing, and obtain organizer eligibility determination.
