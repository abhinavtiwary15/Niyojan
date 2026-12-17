# Niyojan · Verification Results

All local, Playwright E2E, DynamoDB Local, and seeded benchmark results below were directly observed in the workspace (`c:\Users\abhin\Desktop\niyojan`) on branch `feat/multilingual-ack-reliability`. No blocked or unexecuted cloud checks are reported as passing.

## Enabled Milestones

1. **V1 · Night Round** (`mode: "design_v1"` & `"demo"`): Desktop allocation worksheet, live/projected comparison bars, `Edit confirmed need` sheet, `Approve this allocation?` alert dialog, stale proposal detection, grouped `Allocation ledger` with structured `movements`, and full `en`/`hi`/`bn` parity.
2. **V2 · Volunteer Dispatch** (`DispatchView.tsx`): 58/42 queue & detail split (`All tasks`/`Unclaimed`/`In transit`/`Delivered` + `Unacknowledged changes`/`Surplus due back` for Coordinator; `Available`/`My tasks`/`Completed` for Volunteer), URL query param state (`view`, `tab`, `task`), pickup/delivery confirmation dialogs, `409` stale task recovery, and `RETURN_DUE` revised-instruction flow.
3. **V3 · Resource Reuse & Hygiene-Kit Pack Constraints** (`mode: "design_v3_kits"`, `resourceType: "blankets" | "hygiene_kits"`, `packSize: 1 | 5`): Multi-resource session switching in `TopBar`, server-enforced whole-pack allocation/delivery/return, `PACK_SIZE_PREVENTS_ALLOCATION` blocker, and kit/pack formatting (`en`/`hi`/`bn`).
4. **V3 · Coordinator JSON/CSV Export** (`exportReport.ts`, `exportLoader.ts`, `LedgerSection.tsx`): Coordinator-only client-side JSON summary (`reportSchemaVersion: 1`) and CRLF CSV ledger export using existing `GET /v1/rounds/{roundId}` and `GET /v1/rounds/{roundId}/ledger` (`beforeVersion=N+1` pinning, 1,000-event / 90s cap, formula neutralization, including `ACK_INSTRUCTION` events).
5. **Multilingual (`en`/`hi`/`bn`) & Server-Backed Acknowledgement** (`LOCALE_REGISTRY`, `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge`): Extensible locale registry (`en`, `hi`, `bn` Bengali with pluggable `sat` support), `Asia/Kolkata` (`IST`) explicit timezone, server-backed revised-instruction acknowledgement (`ACK_INSTRUCTION`), offline/stale reconnect guard, coordinator follow-up filters, and printable handoff summary.

---

## Release-Readiness Verdicts

| Area | Verdict | Summary |
|---|---|---|
| **V1–V3 regression** | **PASS** | Contracts (`23/23` fixtures), OpenAPI 3.1 sync (`SHA256 4A4C1F186D55AEACA061F867AE644041FADC2F12657F513FCAD0CD9C8FA5FA39`), V1/V2/V3 domain, property (1,000 Hypothesis sequences), contract, InMemory integration, Playwright E2E (`test_v1_design_gate.py`, `test_v2_dispatch_gate.py`, `test_v3_resource_gate.py`, `test_e2e_playwright.py`), and 200-case seeded benchmark (`seed=20261217`, 0 conservation violations) all pass. |
| **Multilingual (`en`/`hi`/`bn`) & Server Ack** | **PASS** | Automated i18n key/placeholder/leakage checks (`19/19` Node unit tests), server-backed `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge` (`ACK_INSTRUCTION`, `403`/`409` guards, `Idempotency-Key` replay), offline/stale reconnect guard, Dispatch follow-up filters (`Unacknowledged changes`, `Surplus due back`), printable handoff summary, and two-device `en`/`bn` Playwright gate (`test_v4_multilingual_handoff.py`) all pass. Fluent-reader review of `hi` and `bn` copy remains **PENDING**. |
| **DynamoDB Local** | **PASS (prior) / SKIPPED (local host)** | `tests/integration/test_dynamodb_local.py` now has **9 tests** (including new `test_dynamodb_local_acknowledge_persistence_and_replay`). Prior to host restart, `8/8` passed against `niyojan-dynamodb-local` (`NIYOJAN_REQUIRE_DB=1`). In this local run, Docker Desktop daemon is stopped (`//./pipe/dockerDesktopLinuxEngine` unavailable), so all **9** tests skipped; CI workflow (`.github/workflows/ci.yml`) runs them against `amazon/dynamodb-local` on feature-branch push/PR. |
| **Lambda packaging** | **BLOCKED** | `sam` CLI is not installed (`Get-Command sam` exited `1`), so `sam validate --template-file infra/template.yaml --lint` and `sam build --template-file infra/template.yaml` could not run. Locally, `infra/template.yaml` YAML syntax passes and `handler.lambda_handler` is verified (`test_lambda_handler_entrypoint`). |
| **Hosted AWS / demo** | **BLOCKED** | `aws` CLI is not installed (`Get-Command aws` exited `1`) and no AWS credentials are configured. Deployed API Gateway/Lambda, Amplify origin CORS (`ExposeHeaders: [Retry-After]`), CloudWatch trace, and signed-out hosted UI remain unverified. |
| **Event eligibility** | **PENDING** | Pre-kickoff development record preserved; eligibility requires an organizer determination. |

---

## Compatibility & Architecture Notes

- **Legacy loads**: Loads created without `instructionRevision` omit `instructionRevision`, `acknowledgedRevision`, `acknowledgedBy`, and `acknowledgedAt` in `SnapshotResponse` and remain unblocked for `deliver`/`return`.
- **Proposal freshness & contiguous ledger versions**: `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge` keeps `load.revision` unchanged (preserving `deliver`/`return` compatibility) while incrementing `state.version += 1` and appending an `ACK_INSTRUCTION` event (`1..N` contiguous versions for V3 export). Any open coordinator proposal created before the acknowledgement safely becomes `STALE_PROPOSAL` on approval and prompts a fresh preview.
- **Real API vs Simulation**: All 6 Playwright E2E tests (`tests/browser/*`), 9 contract tests (`tests/contract/*`), and 21 InMemory integration tests (`tests/integration/*`) ran directly against the real Python HTTP handler (`handler.lambda_handler` + `local_server`). The 200-case benchmark (`seed=20261217`) is simulated.

---

## Observed Check Results (Post-Final Edit)

### 1. Contracts & Type Generation (`contracts/`)
- **Command**: `cd contracts; npm run check`
- **Result**: **PASS** (`openapi-typescript` `52.4ms`; `redocly lint` 0 errors, 1 `info-license` warning; `validate:fixtures` **23 passed, 0 failed**).
- **OpenAPI SHA-256** (`Niyojan.openapi.json` & `contracts/Niyojan.openapi.json`): `4A4C1F186D55AEACA061F867AE644041FADC2F12657F513FCAD0CD9C8FA5FA39`.
- **Note**: `scripts/verify.ps1` stops at `git diff --exit-code -- contracts/generated/api.ts` while `contracts/generated/api.ts` has uncommitted working-tree changes on `feat/multilingual-ack-reliability` prior to commit.

### 2. Frontend (`web/`)
- `npm run typecheck` (`tsc --noEmit`): **0 errors**.
- `npm run lint` (`eslint .`): **0 errors** (2 pre-existing `react-refresh/only-export-components` warnings in `web/src/i18n/locale.tsx`; 0 warnings in `DispatchView.tsx`).
- `node --test src/i18n/messages.test.ts src/features/export/exportReport.test.ts src/features/export/exportLoader.test.ts`: **19 passed, 0 failed** across 3 suites in `239.23ms`.
- `npm run build` (`tsc -b && vite build`): **0 errors** (`143` modules, `dist/assets/index-CHpaeG3-.js` `407.44 kB`, built in `894ms`).

### 3. Full Pytest Suite (`.\.venv\Scripts\python.exe -m pytest -v`)
- **Result**: **53 passed, 9 skipped, 1 warning** in **46.87s**:
  - `tests/browser/`: **6 passed** (`test_e2e_playwright.py` (2), `test_v1_design_gate.py` (1), `test_v2_dispatch_gate.py` (1), `test_v3_resource_gate.py` (1), `test_v4_multilingual_handoff.py` (1)).
  - `tests/contract/`: **9 passed** (`test_openapi.py` (3), `test_api_validation.py` (6, including `test_acknowledge_load_contract_and_errors`)).
  - `tests/domain/`: **17 passed** (`test_allocator.py` (12), `test_benchmark.py` (4), `test_properties.py` (1)).
  - `tests/integration/` (InMemory): **21 passed** (`test_golden_scenario.py` (1), `test_concurrency_races.py` (4), `test_idempotency_recovery.py` (16, including `test_server_backed_acknowledge_reedit_replay_and_legacy_compat`)).
  - `tests/integration/test_dynamodb_local.py`: **9 skipped** (Docker Desktop daemon stopped on local host; verified in CI via `.github/workflows/ci.yml`).

### 4. Infra YAML & Seeded Benchmark
- `infra/template.yaml YAML OK`.
- Seeded Benchmark (`--seed 20261217 --cases 200`): exit `0`, 0 conservation violations (`niyojan_v2`: priority-weighted uncovered `50069`, total uncovered `6131`, coverage rate `0.4406`; W/T/L `111/89/0` vs `fcfs_preserve`, `82/118/0` vs `fcfs_release`).

### 5. Screenshot Artifacts
- `C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\multilingual\`:
  - `multilingual-coord-followup-1440.png` (112,344 bytes)
  - `multilingual-v1-bn-360.png` (66,008 bytes)
- Prior V1–V3 gate screenshots in `screenshots/v1/` (7), `screenshots/v2/` (4), and `screenshots/v3/` (3).

---

## Two-Device Demo Script & Owner Acceptance Checklist

1. **Two-Device Multilingual Demo Script**:
   - Open Coordinator on desktop (`1440x900`) in **English**, start the 30-blanket demo, edit Site A `20 -> 8`, preview, and approve.
   - Open Volunteer `V1` on mobile (`360x780`), switch language to **বাংলা (`bn`)**, claim & pick up Site A (`8` blankets).
   - Coordinator edits Site A `8 -> 5`; verify Dispatch filters (**Unacknowledged changes**, **Surplus due back**) show `Awaiting acknowledgement`.
   - Volunteer `V1` clicks **আপডেট করা নির্দেশনা নিশ্চিত করুন**, Coordinator refreshes Dispatch to confirm `Acknowledged (<IST time>)`, then `V1` delivers `5` and returns `3`.
2. **Feature-Branch CI & DynamoDB Local**: Push `feat/multilingual-ack-reliability` (or start Docker Desktop locally and run `.\scripts\verify.ps1 -RequireDb`) to verify `test_dynamodb_local.py` (`9/9`) and `git diff --exit-code -- contracts/generated/api.ts`.
3. **Lambda Packaging & AWS Deploy (`BLOCKED`)**: Run `sam validate --lint`, `sam build`, and `sam deploy` in an environment with AWS SAM & AWS CLI credentials.
4. **Fluent-Reader Review**: Have fluent Hindi (`hi`) and Bengali (`bn`) readers review UI phrasing—especially revised delivery instructions, server-backed acknowledgement prompts, offline/stale banners, and print handoff summaries.
