# Niyojan · Verification Results

All local, Playwright E2E, contract, frontend, and domain results below were directly observed in the workspace (`c:\Users\abhin\Desktop\niyojan`) on branch `feat/organization-edition`. No blocked or unexecuted cloud/DB checks are reported as passing.

## Enabled Milestones

### Legacy Demo Edition (V1–V4, `/v1/rounds/*`)
1. **V1 · Night Round** (`mode: "design_v1"` & `"demo"`): Desktop allocation worksheet, live/projected comparison bars, `Edit confirmed need` sheet, `Approve this allocation?` alert dialog, stale proposal detection, grouped `Allocation ledger`, and `en`/`hi`/`bn`/`mr`/`ta` support.
2. **V2 · Volunteer Dispatch** (`DispatchView.tsx`): 58/42 queue & detail split, pickup/delivery confirmation dialogs, `409` stale task recovery, and `RETURN_DUE` revised-instruction flow.
3. **V3 · Resource Reuse & Hygiene-Kit Pack Constraints** (`mode: "design_v3_kits"`, `resourceType: "blankets" | "hygiene_kits"`, `packSize: 1 | 5`): Multi-resource session switching, whole-pack allocation/delivery/return, and `PACK_SIZE_PREVENTS_ALLOCATION` blocker.
4. **V3 · Coordinator JSON/CSV Export** (`exportReport.ts`, `exportLoader.ts`): Coordinator-only JSON summary (`reportSchemaVersion: 1`) and CRLF CSV ledger export (`beforeVersion=N+1` pinning, formula neutralization, `ACK_INSTRUCTION` events).
5. **Multilingual & Server-Backed Acknowledgement** (`en`, `hi`, `bn`, `mr`, `ta`; `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge`).

### Organization Edition (Features 1–10, `/v1/org/*`)
1. **Feature 1 · Firebase Email-Link Auth & Org Workspaces** (`org_auth.py`, `org_repository.py`, `org_handler.py`, `firebaseAuth.ts`, `OrgWorkspace.tsx`): RS256 Google JWKS verification + local/CI `NIYOJAN_TEST_AUTH_SECRET` HS256 test mode (blocked on `AWS_LAMBDA_FUNCTION_NAME` unless `NIYOJAN_ALLOW_TEST_AUTH=1`), `email_verified` enforcement (`403 EMAIL_UNVERIFIED`), demo/org token isolation, `GET/POST /org/workspaces`, `POST /org/workspaces/{orgId}/invites`, `POST /org/invites/accept`, `GET /org/workspaces/{orgId}/members`, `PATCH /org/workspaces/{orgId}/members/{uid}`.
2. **Feature 2 · Collection-Point Inventory & Intake** (`org_ops_handler.py`, `OrgInventoryPanel.tsx`): `GET/POST /org/workspaces/{orgId}/locations`, `GET /org/workspaces/{orgId}/inventory` (`usable`, `reserved`, `inTransit`, `quarantined`, `writtenOff`), idempotent `POST /org/workspaces/{orgId}/locations/{locationId}/intake` (`new`/`good` -> `usable`, `damaged` -> `quarantined`, location-scoped for `intake` role), shared across trips/rounds.
3. **Feature 3 · Jackets, Sizes, Mixed Trips & Substitutions** (`org_ops_handler.py`, `OrgTripsPanel.tsx`): `GET/POST /org/workspaces/{orgId}/trips` and `POST /org/workspaces/{orgId}/trips/{tripId}/cancel` with atomic cross-line `usable <-> reserved` transactions, `hygiene_kit:pack5` multiples-of-5 validation, and required `substitutionConsentBy` when `substitutionOf` is set.
4. **Feature 4 · Shelter Request Portal** (`org_ops_handler.py`, `OrgRequestsPanel.tsx`): `GET/POST /org/workspaces/{orgId}/requests`, `PUT /org/workspaces/{orgId}/requests/{requestId}`, `POST /org/workspaces/{orgId}/requests/{requestId}/close` with strict `shelterId` isolation for `shelter` role, `requested`/`committed`/`accepted`/`unmet` tracking, optimistic `version` checks, and explicit commitment reconciliation.
5. **Feature 5 · Explainable Pickup Matching** (`org_dispatch_handler.py`, `OrgRequestsPanel.tsx`): `GET /org/workspaces/{orgId}/requests/{requestId}/matches` filtering hubs by usable stock, variant, `openHours`, and `capacity`, ranking by fulfillable units then Haversine `distanceKm`, and returning `reason` + `fulfillableLines`.
6. **Feature 6 · Volunteer Board, Claim/Pickup & Abandoned Claims** (`org_dispatch_handler.py`, `OrgDispatchPanel.tsx`): `POST .../claim` (30m default TTL, atomic `409 ALREADY_CLAIMED`), `POST .../pickup` (`now < claimExpiresAt` else `409 CLAIM_EXPIRED`, `reserved -> inTransit`), and `POST .../release-expired` (`CLAIMED -> OPEN` when expired; `409 INVALID_STATE` on `IN_TRANSIT`).
7. **Feature 7 · Mid-Route Mixed-Trip Changes & Acknowledgement** (`org_ops_handler.py`, `org_dispatch_handler.py`): `PUT .../requests/{requestId}` demand reductions and `POST .../trips/{tripId}/revise` update `toDeliver`/`toReturn` and bump `instructionRevision`; `POST .../trips/{tripId}/acknowledge` enforces assigned volunteer + exact `instructionRevision` (`409 STALE_INSTRUCTION`) with idempotent `ORG_ACK_INSTRUCTION` replay.
8. **Feature 8 · Partial Delivery, Shelter Receipt & Discrepancy Reconciliation** (`org_receipt_handler.py`, `OrgDispatchPanel.tsx`): `POST .../deliver` (`409 ACK_REQUIRED` if unacknowledged, preserves volunteer-reported quantities separately), `POST .../receipt` (enforces `accepted + damaged + refused + returned <= picked_up`, updates request `accepted`/`unmet`, sets `disputed=True` / `DISPUTED_PENDING_RECONCILIATION` on discrepancy), and `POST .../reconcile` (`inTransit -> usable/quarantined/writtenOff`, `ORG_RECONCILE`, closes trip).
9. **Feature 9 · Signed-In Offline Handoff & Drafts** (`orgOfflineHandoff.ts`, `offline-worker.js`, `OrgDispatchPanel.tsx`): `/v1/` service-worker cache bypass; `(uid, orgId, tripId)`-scoped drafts with `reportRequestId` (`Idempotency-Key`) cleared on sign-out/org switch; offline submission disabled; reconnect review check.
10. **Feature 10 · Exceptions & Shift Handover Export** (`org_receipt_handler.py`, `OrgHandoverPanel.tsx`): `GET /org/workspaces/{orgId}/exceptions` (`urgentUnmetDemand`, `expiringClaims`, `overdueTrips`, `unacknowledgedChanges`, `disputedReceipts`) and `GET /org/workspaces/{orgId}/handover-export` (`coordinator`/`organizer` only, `reportSchemaVersion: 1`).

---

## Release-Readiness Verdicts

| Area | Verdict | Summary |
|---|---|---|
| **Contracts & OpenAPI 3.1** | **PASS** | `contracts/ npm run check` passed (`openapi-typescript` `245.7ms`, `redocly lint` 0 errors / 1 `info-license` warning, `validate:fixtures` **23 passed, 0 failed**). `Niyojan.openapi.json` and `contracts/Niyojan.openapi.json` synced; `test_sam_http_routes_match_openapi` passed across all `/rounds/*` and `/org/*` routes. |
| **Frontend (`web/`)** | **PASS** | `tsc --noEmit` (**0 errors**), `eslint .` (**0 errors**, 4 warnings), `node --test` (**20 passed, 0 failed** across 3 suites), and `npm run build` (**0 errors**, `2507` modules, `10.23s`). |
| **Backend, Domain, Contract & Browser E2E (`pytest`)** | **PASS** | **73 passed, 14 skipped, 1 warning** in **177.97s** (`tests/browser/` **15 passed** including `test_org_combined_acceptance_e2e`; `tests/contract/` **10 passed**; `tests/domain/` **17 passed**; `tests/integration/` InMemory **31 passed** across V1–V4 + Org Gates 1–5). |
| **DynamoDB Local** | **SKIPPED (local host)** | `tests/integration/test_dynamodb_local.py` (**14 tests**, including 4 Organization Edition tests) skipped because Docker Desktop daemon is stopped locally (`127.0.0.1:8000` unreachable); executed in PR GitHub Actions CI (`.github/workflows/ci.yml`). |
| **Unified `scripts/verify.ps1` Drift Gate** | **BLOCKED (uncommitted branch)** | `scripts/verify.ps1` exited at line 45 (`git diff --exit-code -- contracts/generated/api.ts`) because `feat/organization-edition` changes are uncommitted in the working tree; all 4 underlying verification stages ran and passed directly. |
| **Lambda / SAM / Hosted AWS** | **BLOCKED** | `sam` CLI and `aws` CLI are not installed locally (`infra/template.yaml` YAML syntax validated via Python `CFNLoader`: `infra/template.yaml YAML OK`). Deployed API Gateway/Lambda, Firebase production JWKS, and Amplify CORS remain unverified until cloud deploy. |

---

## Observed Check Results (Post-Final Edit)

- **Contracts** (`cd contracts; npm run check`): `openapi-typescript` (`245.7ms`), `redocly lint` (**0 errors**), `validate:fixtures` (**23 passed, 0 failed**).
- **Frontend** (`cd web`):
  - `npm run typecheck`: **0 errors**.
  - `npm run lint`: **0 errors** (4 warnings: 2 in `locale.tsx`, 1 in `OrgInventoryPanel.tsx`, 1 in `OrgDispatchPanel.tsx`).
  - `node --test src/i18n/messages.test.ts src/features/export/exportReport.test.ts src/features/export/exportLoader.test.ts`: **20 passed, 0 failed** (`343.93ms`).
  - `npm run build`: **0 errors** (`2507` modules, `10.23s`).
- **Full Pytest Suite** (`.\.venv\Scripts\python.exe -m pytest -v`): **73 passed, 14 skipped, 1 warning** in **177.97s**:
  - `tests/browser/`: **15 passed** (includes `test_org_acceptance_e2e.py::test_org_combined_acceptance_e2e` exercising 2 coordinators, 2 volunteers, 1 shelter, anonymous demo + `org2` isolation, offline draft + reconnect replay, and final balances/handover export).
  - `tests/contract/`: **10 passed** (`test_openapi.py` 4, `test_api_validation.py` 6).
  - `tests/domain/`: **17 passed** (`test_allocator.py` 12, `test_benchmark.py` 4, `test_properties.py` 1).
  - `tests/integration/` (InMemory): **31 passed** (`test_golden_scenario.py` 1, `test_concurrency_races.py` 4, `test_idempotency_recovery.py` 16, `test_org_identity.py` 3, `test_org_inventory_requests.py` 3, `test_org_matching_dispatch.py` 3, `test_org_receipt_handover.py` 1).
  - `tests/integration/test_dynamodb_local.py`: **14 skipped** (Docker Desktop stopped).
- **Infra YAML**: `infra/template.yaml YAML OK`.
- **Screenshots** (`C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\org\`):
  - `org-matching-1440.png`
  - `org-handover-1440.png`
  - `org-mobile-360.png`

---

## Remaining Blockers & Owner Acceptance Checklist

1. **Commit `contracts/generated/api.ts` & re-run `.\scripts\verify.ps1`**: Once `feat/organization-edition` changes are committed, `git diff --exit-code -- contracts/generated/api.ts` will pass.
2. **DynamoDB Local (`SKIPPED` locally)**: Start Docker Desktop and run `.\scripts\verify.ps1 -RequireDb` locally or verify PR CI passes all `14/14` tests in `tests/integration/test_dynamodb_local.py`.
3. **SAM / AWS Deployment (`BLOCKED` locally)**: Install AWS SAM & AWS CLI, run `sam validate --lint`, `sam build`, `sam deploy`, and verify Firebase production project ID (`NIYOJAN_FIREBASE_PROJECT_ID`) and CORS (`PATCH`, `PUT`, `POST`, `GET`, `OPTIONS`).
