# Niyojan · Architecture

Niyojan ("Night Round") is a mobile-first relief-logistics coordination sandbox built on AWS. It models a single collection point ("Night Hub"), a fixed stock of one resource (blankets), 1–12 relief sites, one coordinator, and two simulated volunteer identities (`v1`, `v2`).

## System Topology

```mermaid
flowchart TD
  H[Amplify Hosting · static React app] --> C[Coordinator browser]
  H --> V[Volunteer browsers]
  C -->|HTTPS JSON| G[API Gateway HTTP API]
  V -->|HTTPS JSON and polling| G
  G --> L[Lambda · Python 3.12 session and route checks]
  L --> D[Pure allocation and load transitions]
  D --> R[Repository · conditional transactions]
  L -->|Read snapshot| R
  R --> T[(DynamoDB · single table)]
  L --> W[CloudWatch · redacted JSON logs]
```

- **Frontend (`web/`)**: Vite + React + TypeScript (strict), TanStack Query, and responsive CSS/Tailwind. Hosted as a static bundle (AWS Amplify Hosting or static host) with no AWS credentials in the browser.
- **API & Compute (`backend/`)**: One AWS Lambda function (Python 3.12) behind Amazon API Gateway HTTP API (payload format v2), using Pydantic strict models and `boto3` low-level DynamoDB client.
- **Persistence (`infra/template.yaml`)**: Single-table Amazon DynamoDB with on-demand capacity, TTL (8-hour sandbox lifetime), and AWS-managed encryption.
- **Observability**: Structured JSON logs to Amazon CloudWatch with short retention (7 days), containing `requestId`, route, pseudonymous `roundId`, `eventId`, `version`, result code, and duration—never tokens, digests, fragments, or request bodies.

### One Decision Through the System

```mermaid
sequenceDiagram
  participant C as Coordinator
  participant A as API
  participant D as DynamoDB
  participant V as Volunteer
  C->>A: Confirm A now needs 8
  A->>D: Commit edit at current version
  C->>A: Preview allocation
  A->>D: Store plan against unchanged version
  C->>A: Approve stored plan
  A->>D: Commit state, proposal, event, receipt
  V->>A: Claim then pick up A
  A->>D: Commit each transition separately
  C->>A: Confirm A now needs 5
  A->>D: Revise instruction, keep 8 out
  V->>A: Read new load revision
  A-->>V: Deliver 5 and return 3
  V->>A: Confirm delivery, then return
  A->>D: Commit two distinct receipts
```

---

## Single-Table DynamoDB Schema

All records for a round live in one partition `PK = ROUND#<roundId>` so the server can read a coherent snapshot and guard every mutation with conditional `TransactWriteItems`.

| Sort Key (`SK`) | Contents | Lifecycle & Constraints |
|---|---|---|
| `STATE` | `schemaVersion=1`, `version`, `received`, `available`, `sites` (map keyed by site code), `loads` (map keyed by UUID), creation fingerprint, `expiresAt` / `ttlEpoch`, immutable role `tokenHashes` | Created at `version = 1`. Replaced atomically via conditional `PutItem` checking `version` and live expiry. Serialized aggregate capped at 250 KiB; retains active loads + latest terminal load per site. |
| `PLAN#<proposalId>` | `baseVersion`, server-generated target reservations, display `changes`, status (`pending` or `approved`), `approvedEventId` (if approved), `ttlEpoch` | Written on `POST /proposals` without incrementing round `version`. Multiple pending previews can coexist; approval requires `pending` + matching `baseVersion`. |
| `EVT#<0000000001>` | Immutable `Event` (10-digit zero-padded version), server UTC timestamp, `actor`, `kind`, `subject`, `details`, `stock` snapshot | One event per committed state transition (`CREATE`, `EDIT`, `APPROVE`, `CLAIM`, `PICKUP`, `DELIVER`, `RETURN`). Queried in descending order via `beforeVersion`. |
| `REQ#<actor>#<key>` | Request fingerprint (SHA-256 of canonical method, path, and normalized sorted JSON body) + stored successful response & HTTP status, `ttlEpoch` | Strongly consistent read before evaluating state. Replays stored success for identical fingerprints; returns `409 KEY_REUSED` on mismatched fingerprint. |

**TTL & Expiry**: `expiresAt` is UTC RFC3339 with milliseconds; `ttlEpoch` is `createdAt + 8 hours` in epoch seconds on every item. Expiry is enforced synchronously on every read and write condition (`410 EXPIRED`), because DynamoDB TTL deletion is asynchronous.

---

## Stock Invariants & Load Lifecycle

After every successful mutation, the server recomputes and asserts:

- `reserved = sum(units)` for loads in `OPEN` and `CLAIMED`
- `inTransit = sum(units)` for loads in `OUT` and `RETURN_DUE`
- `delivered = sum(site.delivered)` across all sites (monotonically non-decreasing)
- `received == available + reserved + inTransit + delivered` (all nonnegative integers)
- At most one active load (`OPEN`, `CLAIMED`, `OUT`, `RETURN_DUE`) per site.
- `OPEN` has `owner = "none"`; `CLAIMED`, `OUT`, and `RETURN_DUE` require `owner` in `{"v1", "v2"}`.
- On `OUT` loads, `toDeliver + toReturn == units`. On `RETURN_DUE`, `toDeliver == 0` and `toReturn == units`. Terminal loads (`CLOSED`, `CANCELLED`) have `units == 0`.

### Load Transitions

| Action | Required Condition | Atomic Result |
|---|---|---|
| `claim` | `OPEN`, fresh `revision`, no excess (`units <= outstanding`) | `CLAIMED` by caller, `revision + 1`, stock unchanged |
| `pickup` | `CLAIMED` by caller, fresh `revision`, no excess | `OUT`, move `units` from `reserved` to `inTransit`, compute `toDeliver`/`toReturn`, `revision + 1` |
| `editNeed` | Coordinator, current round `version`, `need >= delivered` | Update `need` & `confirmedAt`, bump active load `revision`, recompute `OUT` instruction (0 delivery -> `RETURN_DUE`) |
| `deliver` | `OUT` by owner, current `revision` | Deliver `toDeliver`, increment `site.delivered`, reduce `units`. If surplus remains -> `RETURN_DUE`, else `CLOSED` |
| `return` | `RETURN_DUE` by owner, current `revision` | Move remaining `units` to `available`, set `units = 0`, `CLOSED` |

---

## Deterministic Allocation Policy

V1 uses purely deterministic rules and templated explanations—no LLM or ML inference is involved in allocation:

1. **Release excess**: For each site, `outstanding = need - delivered`. For `OPEN` or `CLAIMED` loads, `target = min(reserved, outstanding)`. Any released units return to a temporary `pool`. If `target == 0`, the load is marked for cancellation on approval.
2. **Preserve in-transit**: `OUT` and `RETURN_DUE` loads keep their physical `units` fixed and are skipped for new allocations until the trip closes.
3. **Priority allocation**: Eligible sites are sorted by `(priority ASC, confirmedAt ASC, site ASC)`. For each site with `gap = outstanding - target > 0`, `grant = min(pool, gap)` is awarded only if `grant >= minimum`; otherwise the site is skipped and `shortBy = max(0, minimum - grant)` is recorded.
4. **Explainability**: Each site receives a `Proposal` line with `before`, `after`, `remaining`, `shortBy`, and `reason` (`IN_TRANSIT`, `RELEASE`, `PARTIAL`, `ALLOCATE`, `HELD`, `UNCHANGED`), plus projected `availableAfter`.
5. **Approval**: Applies only the stored `PLAN#<proposalId>` targets at matching `baseVersion`, preserving existing claim owners on resized loads, bumping `revision` on changed loads, and creating new `OPEN` loads at `revision = 1`.

---

## Security & Capability-Token Model

- **Client-generated secrets**: On explicit Start, the browser generates a UUID v4 `roundId` and three 32-byte secrets via `crypto.getRandomValues`, encoded as unpadded base64url. Only lowercase hex SHA-256 digests (`tokenHashes`) are sent to `POST /v1/rounds`.
- **In-memory only**: Secrets are never stored in `localStorage` or `sessionStorage`. Volunteer links pass `#roundId=<id>&token=<secret>` in the URL fragment (`rel="noopener noreferrer"`), parsed once and immediately stripped via `history.replaceState` before any network request.
- **Server verification**: Protected endpoints require `Authorization: Bearer <secret>`. The server hashes the token and constant-time compares it against the round's stored `tokenHashes` (`coordinator`, `v1`, `v2`).
  - Missing/malformed header -> `401 UNAUTHENTICATED`
  - Unknown `roundId` or invalid token -> `404 NOT_FOUND` (uniform to prevent round enumeration)
  - Expired round -> `410 EXPIRED`
  - Insufficient role permissions or non-owner action -> `403 FORBIDDEN`
- **HTTP & Gateway hardening**: Strict `additionalProperties: false` Pydantic/OpenAPI validation, 16 KiB body size limit, `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and strict CORS locked to the hosted origin.

---

## AWS SAM Deployment Topology

Defined in `infra/template.yaml` (target region `ap-south-1`):

- **DynamoDB Table**: Single table (`PK`, `SK`), `PAY_PER_REQUEST`, TTL enabled on `ttlEpoch`, SSE enabled.
- **Lambda Function**: Python 3.12, 8-second timeout, table-scoped IAM policy (`GetItem`, `Query`, `PutItem`, `UpdateItem`, `ConditionCheckItem` only—no `Scan`, no `DeleteItem`).
- **HTTP API (API Gateway v2)**: Stage throttling (default 20 req/s, burst 60), strict CORS (`GET`, `PUT`, `POST`, `OPTIONS`; headers `Authorization`, `Content-Type`, `Idempotency-Key`), and structured access logs.
- **Parameters**: Stage name, `AllowedOrigin`, `CreationEnabled` kill-switch, `LogLevel`, and `RoundTtlHours` (default `8`).
