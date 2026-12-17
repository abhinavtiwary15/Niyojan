# Niyojan · Night Round

A mobile-first relief-logistics coordination sandbox built on AWS. One coordinator can approve deterministic, explainable blanket reallocations across relief sites, two volunteers can compete to claim a load with optimistic concurrency, and the winning volunteer can follow revised delivery and return instructions without losing or duplicating stock.

> **Simulated data**: Every screen, API snapshot, and demo round uses synthetic sandbox data (`"simulated": true`). No real shelter names, addresses, GPS coordinates, or recipient records are collected or stored.

---

## Architecture Summary

- **Frontend (`web/`)**: Vite 6 + React 18 + TypeScript 5.7 (strict) + TanStack Query 5 + local SVG QR generation (`qrcode`). Secrets live in tab memory only; volunteer links use URL fragments (`#roundId=<id>&token=<secret>`) cleared via `history.replaceState` before any network request.
- **Contracts (`contracts/`)**: OpenAPI 3.1.0 (`Niyojan.openapi.json`), generated TypeScript types (`contracts/generated/api.ts` via `openapi-typescript`), and 23 validated JSON fixtures (`contracts/fixtures/{valid,invalid}/`).
- **Backend (`backend/`)**: Python 3.12 AWS Lambda handler (`handler.lambda_handler`) with Pydantic v2 strict DTOs, pure domain logic (`backend/src/domain/`), constant-time SHA-256 bearer capability checks (`auth.py`), and conditional `TransactWriteItems` persistence (`repository.py`) with `InMemoryRepository` parity for local testing.
- **Infrastructure (`infra/template.yaml`)**: AWS SAM template provisioning an HTTP API (API Gateway v2 with stage throttling and strict CORS), Python 3.12 Lambda (8s timeout), single-table DynamoDB (`PK`/`SK`, `PAY_PER_REQUEST`, 8h TTL on `ttlEpoch`, SSE), and 7-day CloudWatch LogGroups.
- **Tests (`tests/`)**: `pytest` + `hypothesis` (1,000-sequence property tests), OpenAPI 3.1 contract tests, concurrency/idempotency integration tests, and 3-context Playwright E2E tests.

For full details, see:
- [docs/architecture.md](docs/architecture.md)
- [docs/demo-script.md](docs/demo-script.md)
- [docs/limitations-and-credits.md](docs/limitations-and-credits.md)
- [docs/verification-results.md](docs/verification-results.md)

---

## Prerequisites & Version Pins

| Tool / Package | Tested Version | Notes |
|---|---|---|
| Python | `3.12.7` | Backend runtime & test suite |
| Node.js / npm | `v24.14.1` / `11.11.0` | Contracts tooling & Vite frontend |
| `pydantic` / `boto3` | `2.10.6` / `1.36.26` | `backend/requirements.txt` |
| `pytest` / `hypothesis` | `9.2.0` / `6.127.2` | `backend/requirements-dev.txt` |
| `jsonschema` / `openapi-core` | `4.23.0` / `0.19.4` | `backend/requirements-dev.txt` |
| `@redocly/cli` / `openapi-typescript` | `^1.34.5` / `^7.6.1` | `contracts/package.json` |
| `react` / `vite` / `typescript` | `^18.3.1` / `^6.0.5` / `^5.7.2` | `web/package.json` |
| `@tanstack/react-query` / `qrcode` | `^5.62.11` / `^1.5.4` | `web/package.json` |
| AWS SAM CLI & AWS CLI v2 | *(optional, for cloud deploy)* | Not required for local verification |
| Docker (`amazon/dynamodb-local`) | `sha256:6ada631ec7aa5fc83446855eb17233e3dad184fec47477e8140c6c569cfe0c86` | Pinned image for required DynamoDB Local tests (`NIYOJAN_REQUIRE_DB=1`) |

---

## Quickstart & Exact Commands

### 1. Install Dependencies

**Windows PowerShell**
```powershell
# Python virtual environment + backend/test dependencies + Playwright Chromium
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium

# Contracts & Frontend Node dependencies
Push-Location contracts; npm install; Pop-Location
Push-Location web; npm install; Pop-Location
```

**Linux / macOS (bash)**
```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium

(cd contracts && npm install)
(cd web && npm install)
```

### 2. Generate Types, Lint OpenAPI & Validate Fixtures

**Windows PowerShell**
```powershell
Push-Location contracts
npm run generate          # Generates contracts/generated/api.ts
npm run lint:openapi      # Lints Niyojan.openapi.json with Redocly
npm run validate:fixtures # Validates 23 valid/invalid JSON fixtures
npm run check             # Runs generate + lint:openapi + validate:fixtures
Pop-Location
```

**Linux / macOS (bash)**
```bash
(cd contracts && npm run check)
```

### 3. Frontend Typecheck, Lint & Production Build

**Windows PowerShell**
```powershell
Push-Location web
npm run typecheck
npm run lint
npm run build
Pop-Location
node --test web/src/i18n/messages.test.ts web/src/features/export/exportReport.test.ts web/src/features/export/exportLoader.test.ts
```

**Linux / macOS (bash)**
```bash
(cd web && npm run typecheck && npm run lint && npm run build)
node --test web/src/i18n/messages.test.ts web/src/features/export/exportReport.test.ts web/src/features/export/exportLoader.test.ts
```

### 4. Run Tests (Unit, Property, Contract, Integration, Playwright E2E)

**Windows PowerShell**
```powershell
# Full suite (domain + contract + integration + Playwright E2E)
.\.venv\Scripts\python.exe -m pytest

# Or run individual layers by marker:
.\.venv\Scripts\python.exe -m pytest -m domain       # Allocator unit + 1,000 Hypothesis sequences
.\.venv\Scripts\python.exe -m pytest -m contract     # OpenAPI 3.1 & negative request tests
.\.venv\Scripts\python.exe -m pytest -m integration  # 30-blanket golden flow, 50-claim race, idempotency
.\.venv\Scripts\python.exe -m pytest -m browser      # 3-context Playwright E2E (local_server + Vite dev)
```

**Linux / macOS (bash)**
```bash
.venv/bin/python -m pytest
# Individual layers: -m domain | -m contract | -m integration | -m browser
```

### 4b. Unified Verification Entry Point & Disposable DynamoDB Local

Start the pinned disposable DynamoDB Local container, run the full verification script with required database checks (`NIYOJAN_REQUIRE_DB=1`, which fails rather than skipping if DynamoDB Local is unreachable), and tear down the container when finished:

**Windows PowerShell**
```powershell
# Start pinned disposable DynamoDB Local
docker run -d --name niyojan-dynamodb-local -p 127.0.0.1:8000:8000 `
  amazon/dynamodb-local@sha256:6ada631ec7aa5fc83446855eb17233e3dad184fec47477e8140c6c569cfe0c86 `
  -jar DynamoDBLocal.jar -sharedDb -inMemory

# Run unified verification (fails if DynamoDB Local is unreachable)
.\scripts\verify.ps1 -RequireDb

# Teardown disposable container
docker rm -f niyojan-dynamodb-local
```

**Linux / macOS (bash)**
```bash
# Start pinned disposable DynamoDB Local
docker run -d --name niyojan-dynamodb-local -p 127.0.0.1:8000:8000 \
  amazon/dynamodb-local@sha256:6ada631ec7aa5fc83446855eb17233e3dad184fec47477e8140c6c569cfe0c86 \
  -jar DynamoDBLocal.jar -sharedDb -inMemory

# Run unified verification (fails if DynamoDB Local is unreachable)
./scripts/verify.sh --require-db

# Teardown disposable container
docker rm -f niyojan-dynamodb-local
```

### 5. Run Locally for Manual Demo Rehearsal

Open two terminals:

**Terminal 1 — Local Python HTTP API v2 server (`http://127.0.0.1:8000`)**
```powershell
# Windows PowerShell
$env:PYTHONPATH = "backend\src"
.\.venv\Scripts\python.exe -m local_server --port 8000
```
```bash
# Linux / macOS
PYTHONPATH=backend/src .venv/bin/python -m local_server --port 8000
```

**Terminal 2 — Vite Dev Server (`http://localhost:5173`, proxies `/v1` to `127.0.0.1:8000`)**
```powershell
# Windows PowerShell / bash
cd web
npm run dev
```

---

## Coordinator Round Summary Export (V3)

During an active coordinator session (before round expiry), the **Audit Ledger** section provides **Download round summary (JSON)** and **Download ledger (CSV)** buttons with **Cancel** support. Exports run entirely in the browser using the existing `GET /v1/rounds/{roundId}` and `GET /v1/rounds/{roundId}/ledger` endpoints (no new backend endpoints or stored secrets).

- **Filenames**: `niyojan-round-<round-uuid>-v<N>-summary.json` and `niyojan-round-<round-uuid>-v<N>-ledger.csv`
- **JSON Summary**: UTF-8 JSON with top-level keys `reportSchemaVersion: 1`, `roundId`, `asOfVersion`, `exportedAt` (UTC), `expiresAt` (UTC), `simulated`, `policy`, `stock`, `sites`, `loads`, and `ledger` (ordered oldest-to-newest `1..N`).
- **CSV Ledger**: UTF-8 CRLF (`\r\n`) CSV with header `roundId,asOfVersion,simulated,version,at,actor,kind,subject,details,received,available,reserved,inTransit,delivered` and RFC 4180 quoting.
- **Safety & Bounds**: Capped at 1,000 events (40 ledger requests) and a 90-second deadline; validates descending `N..1` sequence, cursor continuity, and stock conservation before download; neutralizes spreadsheet formula prefixes (`=`, `+`, `-`, `@`, and leading `\t`/`\r` or leading whitespace/control characters before formula prefixes) in text cells while keeping numeric inventory columns unquoted.

---

## Multilingual Support, Server-Backed Acknowledgement & Reliability

- **Locale Registry (`web/src/i18n/registry.ts`)**: Supports English (`en`, `English`), Hindi (`hi`, `हिन्दी`), and Bengali (`bn`, `বাংলা`) with per-device independent preference (`localStorage`), `<html lang>` + `dir` management, `Intl` formatting in the explicit `Asia/Kolkata` (`IST`) round timezone, and a pluggable registry ready for Santali (`sat`) or additional locales. Language parity (`0` missing keys, matching placeholders, no English leakage) is verified by `web/src/i18n/messages.test.ts`.
- **Server-Backed Instruction Acknowledgement**: `POST /v1/rounds/{roundId}/loads/{loadId}/acknowledge` records `acknowledgedRevision`, `acknowledgedBy`, and `acknowledgedAt` on the load, appends an `ACK_INSTRUCTION` ledger event, and advances the round `version` (keeping `load.revision` unchanged for `deliver`/`return` compatibility, preserving contiguous `1..N` export versions, and keeping legacy loads without `instructionRevision` unblocked). Re-editing an `OUT` load advances `instructionRevision` so the UI returns to **Awaiting acknowledgement** while keeping prior `ACK_INSTRUCTION` events in the ledger.
- **Offline / Stale Reconnect Guard & Coordinator Follow-Up**: When offline or when a snapshot is stale, the volunteer view preserves and displays the last confirmed instruction (`vN` + timestamp) and disables acknowledgement/stock actions until a fresh snapshot arrives. Coordinators can filter Dispatch by **Unacknowledged changes** and **Surplus due back**, and print a clean handoff summary (**Print handoff summary**, `@media print`).

### Two-Device Multilingual Demo Script (`en` Coordinator + `bn` Volunteer)

1. Start a 30-blanket `demo` round in Device 1 (Coordinator, `English`).
2. Open the Volunteer `V1` link on Device 2 (mobile `360px` or second browser context) and switch its language to **বাংলা** (`bn`).
3. On Device 2 (`bn`), claim and pick up Site A (`8` blankets).
4. On Device 1 (`en`), edit Site A's confirmed need from `8` to `5`; open **Dispatch** -> **Unacknowledged changes** / **Surplus due back** to see Site A marked **Awaiting acknowledgement**.
5. On Device 2 (`bn`), tap **আপডেট করা নির্দেশনা নিশ্চিত করুন** (`Confirm Updated Instruction`) and verify Device 1 updates to **Acknowledged** with an IST timestamp, then complete delivery (`5`) and surplus return (`3`).

---

## AWS SAM Deployment & Teardown

Target region: `ap-south-1`. Keep `dev`, `test`, and `demo` stages distinct.

### Deploy Backend (`infra/template.yaml`)

```bash
# 1. Validate and build the SAM application
sam validate --template-file infra/template.yaml --lint
sam build --template-file infra/template.yaml

# 2. Deploy (first time use --guided, or pass parameters explicitly)
sam deploy \
  --template-file .aws-sam/build/template.yaml \
  --stack-name niyojan-demo \
  --region ap-south-1 \
  --capabilities CAPABILITY_NAMED_IAM \
  --resolve-s3 \
  --parameter-overrides \
    Stage=demo \
    AllowedOrigin=https://main.<appId>.amplifyapp.com \
    CreationEnabled=true \
    LogLevel=INFO \
    TtlHours=8
```

After deployment, note the `ApiBaseUrl` stack output (`https://<apiId>.execute-api.ap-south-1.amazonaws.com/demo`) and set `VITE_API_BASE_URL` when building `web/` for static hosting (e.g., AWS Amplify Hosting with SPA rewrite rules).

### Teardown

```bash
# Permanently delete the SAM stack (API Gateway, Lambda, IAM role, DynamoDB table, LogGroups)
sam delete --stack-name niyojan-demo --region ap-south-1 --no-prompts
```
