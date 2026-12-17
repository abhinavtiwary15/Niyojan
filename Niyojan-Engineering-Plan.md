# Niyojan · Night Round
**Engineering handoff | Winter Hacks | 16 December 2026 | Two builders | Contract 1.0**

## Goal for Codex

> Read this document and Niyojan.openapi.json in full. At or after kickoff, build Niyojan from a fresh event repository. Deliver a mobile-first simulated blanket round on AWS where one coordinator can approve an explainable reallocation, two volunteers can compete for one load, and the winner can follow a revised delivery instruction without losing or duplicating stock. Implement the milestones in order. Use the supplied HTTP contract, shared fixtures and invariants. Run each gate, fix failures and repeat. Continue through a signed-out demo rehearsal, tests and handoff. Keep actual results separate from targets. If cloud access is missing, finish local work, record the exact blocked verification and provide reproducible deployment commands. Never fabricate a passing run, silently weaken a test, expose credentials, purchase infrastructure or submit the entry on our behalf. Respect repository instructions, existing user changes and the event window.

**Timing.** Planning only until Thursday 17 Dec 2026, 08:00 IST. Create the repo and implementation then. Target submission Sunday 20 Dec, 18:00 IST ahead of the midnight close. Keep this pre-event brief outside the implementation history as planning input. Write and test the implementation during the window. Credit planning and coding tools actually used in the write-up.

**Decision order.** Event rules govern eligibility. This engineering brief resolves gaps in Plan v2. The OpenAPI document governs wire shapes. The rules and examples below govern behavior. If either changes, update both and contract tests in one change. The original eight-page plan supplies design context. Ignore its optional versions for this release.

## 1 · Scope and assumptions

One round has one collection point, a fixed stock of one resource, 1–12 sites, one coordinator and two simulated volunteer identities. Start with a seeded round or create a small custom round. Never allow arbitrary starting reservations in user input. Site labels are short codes. A site contact tells the coordinator a revised total outside the app. The coordinator records it. The app does not independently verify a shelter report. Every view and video carries “Simulated data”. No names, addresses, GPS or recipient records.

**Product test.** A stranger should explain why B is held, predict what Approve changes, claim A on a second device, and tell you where the last three blankets are. Interview a volunteer organizer if available. Ask what happened on their last changed delivery, how they set the minimum trip size, and who authorized a diversion. Record assumptions separately from observations.

**Deliberate boundaries.** No route optimization, multi-depot transfers, permanent accounts, chat, push delivery, offline writes, background jobs, additional item types or claim expiry. An abandoned claim stays reserved. In this sandbox a fresh round recovers a stuck demo. A real pilot would need reassignment, verified identities, a correction process and field testing.

## 2 · Architecture

```mermaid
flowchart TD
  H[Amplify Hosting · static React app] --> C[Coordinator browser]
  H --> V[Volunteer browsers]
  C -->|HTTPS JSON| G[API Gateway HTTP API]
  V -->|HTTPS JSON and polling| G
  G --> L[Lambda · session and route checks]
  L --> D[Pure allocation and load transitions]
  D --> R[Repository · conditional transactions]
  L -->|Read snapshot| R
  R --> T[(DynamoDB · single table)]
  L --> W[CloudWatch · redacted events]
```

**Stack.** Vite + React + TypeScript strict, TanStack Query, native CSS or Tailwind. One Python 3.12 Lambda with HTTP API payload v2, Pydantic strict models, boto3 low-level DynamoDB client and AWS SAM. Prefer one router and one deployment unit. Keep the domain pure, inject time and ID generation, wrap boto3 serialization in one repository. Use UTC RFC3339 timestamps with milliseconds and integer counters throughout. Use IST for display. All AWS resources in ap-south-1 where supported. Lock tested package versions. No AWS keys in the browser.

**Layout after kickoff**

| Path | Responsibility |
|---|---|
| contracts/ | OpenAPI source, valid and invalid fixtures, generated frontend types |
| web/src/api, features, ui | Transport and cache, role screens, accessible components |
| backend/src/handler.py, auth.py, models.py | HTTP adaptation, identity checks, strict DTOs |
| backend/src/domain/ | Allocator, instructions, transitions, invariants, fixture factory |
| backend/src/repository.py | Consistent reads, transactional commit, replay handling |
| infra/template.yaml | SAM HTTP API, function, table, logs, permissions and outputs |
| tests/domain, contract, integration, browser | Pure tests, schema checks, database races, Playwright |
| docs/ | Architecture, demo script, measured results, limitations and credits |

### One decision through the system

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

## 3 · State model and accounting

Use one small round aggregate so the server can read a coherent snapshot and guard every mutation with one comparison. This trades write throughput for simple correctness at demo scale. Partition key ROUND#<roundId>. Sort keys below. DynamoDB strings for IDs, numbers for integers, maps for sites and loads, lists only for ordered proposal lines. Preserve deterministic ordering in API arrays. Never return the raw database item.

| Sort key | Contents |
|---|---|
| STATE | schemaVersion=1, version, received, available, sites keyed by site, loads keyed by UUID, creation fingerprint, expiry, role digests |
| PLAN#<proposalId> | Base version, server-generated target reservations, display lines, pending or approved, approved event ID if any, expiry |
| EVT#<10-digit zero-padded version> | Immutable event matching Event schema, server time, actual actor, affected ID, before/after details and stock after commit |
| REQ#<actor>#<key> | Request fingerprint and original successful response including HTTP status, same expiry as round |

Start at version 1 with a CREATE event. Set expiresAt on the wire to UTC and ttlEpoch on every item to creation + 8 hours in epoch seconds. Enforce expiry during reads and in write conditions. TTL cleanup is asynchronous. On expiry start a new sandbox. Never reuse an old round ID. Reject aggregate serialization above 250 KiB. Bound growth by retaining only active loads and the latest terminal load per site in STATE. Previous terminal receipts and details remain in events. Use a fresh UUID for every new load. A retired load returns 404 for a fresh action. Existing request keys still replay.

**Stock invariant after each successful mutation**

- Reserved = sum of units on OPEN and CLAIMED loads. In transit = sum on OUT and RETURN_DUE. Delivered = sum of immutable delivered increments held cumulatively per site. Terminal loads have zero units. Available is explicit.
- Received = available + reserved + in transit + delivered. Every value is a nonnegative integer. Recompute totals on the server. Reject the entire commit and raise an internal alarm on any mismatch. Never adjust available to conceal an error.
- Each site has at most one active load. Each load has one site. OPEN has owner none. CLAIMED, OUT and RETURN_DUE require a volunteer owner. Claims change ownership only. Instructions on OUT sum to units. RETURN_DUE holds only surplus. Other states have zero instruction amounts.
- Need means total requested this round, inclusive of delivered. Reject a reduction below delivered with 422 BELOW_DELIVERED. Changing a need may leave excess reservations until approval. Mark those loads “Review required” and block claim and pickup while units exceed outstanding need. If the site has an OUT load, update its instruction in the edit transaction. No stock changes on edit.

## 4 · Deterministic allocation policy

1. Read the state once. For each site compute outstanding = need − delivered. For OPEN or CLAIMED set target = min(reserved, outstanding). Add all released units to a temporary pool before allocating. When target falls to zero cancel the load on approval. A reduction below minimum is valid.
2. Keep OUT and RETURN_DUE quantities fixed. Skip these sites for new loads until the current trip closes. For OUT set toDeliver = min(units, outstanding), toReturn = units − toDeliver. A zero delivery goes directly to RETURN_DUE on edit. Once a return is due it stays due even if demand rises again. Replan after return.
3. For eligible sites sort priority ascending (1 first), confirmedAt ascending, then ASCII site code. An edit changes confirmedAt only for that site. Preserve existing commitments except excess. For each gap = outstanding − target, grant min(pool, gap) only if that increment meets the site's minimum. Otherwise skip and continue. The minimum applies to the increment on a top-up. A gap smaller than the minimum remains held. Never exceed demand. No global optimality claim.
4. Output one line per site in site order. Before and after mean reserved units. Remaining = max(0, outstanding − after − planned delivery on OUT). For HELD use shortBy = max(0, minimum − min(pool at decision, gap)), otherwise zero. Explain whether stock or the small remaining gap caused the hold. Reason precedence IN_TRANSIT, RELEASE, PARTIAL (positive grant with remaining demand), ALLOCATE, HELD (positive unfilled gap with no grant), UNCHANGED. Show availableAfter. A preview with no changes is valid for explanation. Disable approval and reject it with NO_CHANGES.
5. Approval applies stored targets only. Preserve owner on resized claims, bump revision on any changed load, create new OPEN loads at revision 1. Require the owner to read the latest quantity before pickup. Preview storage leaves the round version unchanged.

### Load transitions

| Action | Required condition | Atomic result |
|---|---|---|
| claim | OPEN, fresh revision, no excess | CLAIMED by caller, stock unchanged |
| pickup | CLAIMED by caller, fresh revision, no excess | OUT, move reserved to transit, compute instruction |
| need edit | Coordinator, current version | Update need and timestamp, bump active load revision even if instruction unchanged, recompute OUT instruction |
| deliver | OUT by owner, current revision | Deliver exactly toDeliver, increment site delivered, reduce units. Surplus goes to RETURN_DUE, otherwise CLOSED |
| return | RETURN_DUE by owner, current revision | Add remaining units to available, set units zero, CLOSED |

Bump load revision once per successful transition. A changed need never silently changes physical custody. The server supplies all movement quantities. A volunteer confirms the displayed instruction in full. No partial manual delivery entry in this release.

## 5 · Authentication, authorization and public demo

Use temporary bearer capabilities for simulated roles. There is no proof of a real person's identity. Anyone can start their own demo. The creator can act as all three demo roles and must never see another round's data. A real deployment would replace this with managed sign-in, membership checks and revocation.

1. On explicit Start, generate a random UUID v4 roundId and three independent 32-byte secrets with browser Web Crypto. Encode as unpadded base64url. Hash the ASCII token strings with SHA-256 to lowercase hex. Send only three distinct digests in Create over HTTPS. Preserve the same request for retry. Create conditionally. Same ID and canonical body replays Created, different body returns 409 ROUND_EXISTS. The creation response never returns tokens.
2. Keep secrets in tab memory. Render two separate volunteer links or locally generated QR codes containing only that volunteer's token in a URL fragment with the round ID. Open with noopener and noreferrer. Parse the fragment once, remove via history.replaceState before any analytics or network call, keep only the volunteer secret in memory. No third-party scripts. Explicitly tell users refresh loses the session. Reopen a volunteer link or start a new demo. Keep the coordinator tab open while recording.
3. Every protected request uses Authorization Bearer with the active secret. Strongly read the path round, hash and constant-time compare against its role digests. Only allow the matched actor. Missing or malformed token gives 401. Unknown round or wrong token gives the same 404. Matched expired round gives 410. Reject client actor, owner, totals, status, plan targets and extra fields. A valid role with insufficient rights gives 403. Check ownership on every pickup, delivery and return. Never use a role selector or CORS as authorization.
4. Reset means creating a fresh seeded round with fresh tokens, then switching the local UI after success. Confirm before switching. Old links affect only the old sandbox until expiry. Close old volunteer tabs and issue new links. No global reset route.
5. Enforce HTTPS on deployed hosts, no-store on API responses, Referrer-Policy no-referrer, nosniff, framing denied, CSP restricted to self plus the specific API connect origin. Bundle icons and fonts locally. No unsafe HTML. Never log tokens, digests, fragments, request bodies or raw user headers. Avoid localStorage and secrets in build variables.
6. Configure gateway CORS for the exact Amplify origin, GET/PUT/POST/OPTIONS and Authorization, Content-Type, Idempotency-Key. No credentials mode. Use separate localhost origin only in dev. Preflight is public. Reject bodies above 16 KiB in Lambda. Start with gateway stage 20 requests/sec burst 60 and creation 1/sec burst 3, adjust using actual test results. These are shared throttles. Use an isolated test stage or repository integration test for stress traffic. Disable public creation via deployment flag if abused. Use a budget notification and remove the demo after the judging period with owner approval.
7. Lambda role needs table-scoped GetItem, Query, PutItem, UpdateItem and ConditionCheckItem as required by the transaction operations, plus writes to its own log group. No Scan, DeleteItem, admin policies or client AWS credentials. Separate deployment credentials. Limit invocation to the intended API. Keep credentials and local env files out of Git. Use a short log retention period, e.g. seven days.

## 6 · API contract and failure behavior

Use Niyojan.openapi.json as the machine-readable design. Base /v1, JSON UTF-8, camelCase, UUID v4 identifiers. Enforce formats, reject unknown fields, floats, booleans as integers, duplicate site codes and nonmatching path IDs. Site codes match the contract. Confirmed quantity and stock can be 0–9999. Minimum is 1–9999 even if need drops below it. GET snapshot returns the role, all simulated site/load data and totals, never the secret material. Coordinator only for ledger.

| Method and path relative to /v1 | Input → response | Caller |
|---|---|---|
| POST /rounds | Create → 201 Created | Public, creation fingerprint handles retries |
| GET /rounds/{roundId} | → Snapshot | Any member |
| GET /rounds/{roundId}/ledger | Optional beforeVersion → Events, 25 descending | Coordinator |
| PUT /rounds/{roundId}/needs/{site} | Edit → Receipt | Coordinator |
| POST /rounds/{roundId}/proposals | Version → Proposal | Coordinator |
| POST /rounds/{roundId}/proposals/{proposalId}/approve | Version matching plan base → Receipt | Coordinator |
| POST /rounds/{roundId}/loads/{loadId}/claim | Action → Receipt | Either volunteer |
| POST /rounds/{roundId}/loads/{loadId}/pickup | Action → Receipt | Owner |
| POST /rounds/{roundId}/loads/{loadId}/deliver | Action → Receipt | Owner |
| POST /rounds/{roundId}/loads/{loadId}/return | Action → Receipt | Owner |

Every protected write requires a UUID Idempotency-Key. Success is 200 except creation. Use a fresh key per intent. Retry identical payload and key after timeout. Version body means {"version":2}, Edit means {"version":1,"need":8}, Action means {"revision":2}. Never auto-resubmit a rejected action with a newer revision. The user must confirm the new instruction. New proposal IDs are server generated. GET ledger omits nextBeforeVersion on the last page, otherwise use the last returned version as exclusive cursor. Keep all ledger queries within the caller's partition and EVT# prefix.

**Failure envelope** e.g. {"code":"STALE_INSTRUCTION","message":"The load changed. Review the latest instruction.","requestId":"req-123"}. Return safe messages and a correlation ID. Handle gateway errors without JSON.

| Status | Codes and recovery |
|---|---|
| 400 / 413 / 415 | BAD_REQUEST, MISSING_KEY, TOO_LARGE, JSON_REQUIRED. Fix request |
| 401 / 403 / 404 / 410 | UNAUTHENTICATED, FORBIDDEN, NOT_FOUND, EXPIRED. Stop polling and show recovery |
| 409 | ROUND_EXISTS, KEY_REUSED, STALE_ROUND, STALE_PROPOSAL, ALREADY_APPROVED, ALREADY_CLAIMED, STALE_INSTRUCTION, REVIEW_REQUIRED, INVALID_STATE, NO_CHANGES. Refresh and explain |
| 422 | INVALID_INPUT, BELOW_DELIVERED, UNCHANGED_NEED, ROUND_LIMIT. Show inline reason |
| 429 / 503 | THROTTLED, BUSY, CREATION_PAUSED. Respect Retry-After, bounded jitter, same key |
| 500 | INTERNAL. Preserve request ID, refresh state before another attempt, alert on invariant failure |

### Atomic writes and concurrency

- Authenticate and authorize route first. Check a strongly consistent REQ read before evaluating current state. Fingerprint = SHA-256 of canonical validated method, path and normalized sorted JSON body. A matching receipt returns the stored success even after subsequent actions. A different fingerprint on an existing key returns KEY_REUSED. Never replay across actors or rounds.
- Create transaction conditionally puts STATE and EVT#0000000001. Custom rounds start entirely available, confirmed times equal, zero deliveries and no loads. Demo fixture is server owned. On collision reread STATE and compare creation fingerprint.
- Preview transaction checks STATE version and expiry, puts new PLAN and REQ. No round increment or stock event. Multiple pending previews can coexist. On approval check approved status first for a fresh key, then compare request version, plan base and current state. Double approval with a new key returns ALREADY_APPROVED. A different pending preview after mutation returns STALE_PROPOSAL.
- Every business mutation uses TransactWriteItems. Replace STATE with a conditional Put requiring the version just read and live expiry, increment version once, put a unique event and REQ with absence conditions. Approval also updates PLAN conditioned on pending and matching base. Put the version check directly on the STATE write. DynamoDB prohibits checking and writing the same item in two actions. All roles and token digests are immutable for the round.
- After a cancellation, reread receipt first, then state and relevant plan consistently. If already claimed, return ALREADY_CLAIMED before checking old claim revision. Owner mismatch precedes revision check for later actions. Other stale revisions give STALE_INSTRUCTION. Re-evaluate a load action after unrelated round writes only when its original revision and preconditions still match. Never rebase an approval or edit. For transient conflicts use three bounded jittered retries, then BUSY. Fail closed on permission, serialization or invariant errors. A timeout can hide a successful commit. Resolve with the same key.
- One successful state transition yields one event. Include short actor, time, subject, numeric deltas and final totals. No audit event for a failed action or replay. Monitor failures separately. Do not mix historical event totals with a fresher snapshot in one display.

## 7 · Client behavior and AI engineering

**Coordinator.** Start demo or configure stock and site rows. Persistent simulation badge, round expiry and last refresh. Stock strip shows Received separately above available, reserved, in transit and delivered. Make the proposal the main action. Show “B needs 15. Only 10 available. Short by 5.” Show each before/after value and reason, projected stock, then Approve. A stale banner replaces Approve with Recalculate. Keep pending previews visible as stale after updates. Show the newest ledger entries and offer older pages. Expose volunteer links only to the coordinator.

**Volunteer.** One large button per valid transition. Show source, destination, quantity, claimed status and current instruction. On change show “Updated · Deliver 5 to A. Bring 3 back.” Require explicit confirmation from the new card. Disable previous actions on revision change. After delivery show “3 still with you” and Return 3. Show the losing phone “Another volunteer claimed this load.” Never show a successful movement before the server confirms it.

**Synchronization.** Query keys include round ID and role, never tokens. Poll active tabs every 2 seconds, refetch on focus, reconnect and mutation. Pause background tabs. Discard older versions and abort requests on role or round change. Mark stale and block writes after 6 seconds without a fresh snapshot, while offline or when pending. Refresh before enabling actions. Server checks always apply. Keep a retry key through uncertain responses. Clear cached round data on session exit. No offline queues. Test at 360 px width, keyboard-only navigation, 44 px controls, visible focus, text alongside color, live status announcements, reduced motion and AA contrast.

**AI decision.** V1 uses deterministic rules and templated explanations. No model, prompt, embedding store or inference credentials are needed. Each reason maps to exact before/after values. Never ask a model to choose a recipient, move stock or approve a transaction. Use AI coding assistance for drafting tests and reviewing edge cases, verify outputs, disclose tools. If field interviews later justify free-text intake, evaluate it separately on synthetic ambiguous messages. Extract only a draft site and quantity, flag uncertainty, require human confirmation and use the same validated edit endpoint. Give the model no write credentials. Measure exact field accuracy and unsafe guesses before any pilot.

## 8 · Golden scenario and acceptance gates

Seed one depot named Night Hub with 30 blankets. A needs 20, minimum 5, priority 1, with an existing OPEN load for 20 at revision 1. B needs 15, minimum 15, priority 1. C needs 12, minimum 12, priority 2. Confirm in A, B, C order using server time minus 2 minutes, minus 1 minute, then now. These priorities and times complete unspecified fixture details. The initial reservation represents a prior commitment. Never rerun allocation automatically on seed or edit.

| Committed action | Round | A revision | Available | Reserved | Transit | Delivered |
|---|---:|---:|---:|---:|---:|---:|
| Create | 1 | 1 | 10 | 20 | 0 | 0 |
| Edit A to 8 | 2 | 2 | 10 | 20 | 0 | 0 |
| Preview only | 2 | 2 | 10 | 20 | 0 | 0 |
| Approve A 8 and B 15 | 3 | 3 | 7 | 23 | 0 | 0 |
| Winning claim A | 4 | 4 | 7 | 23 | 0 | 0 |
| Pickup A | 5 | 5 | 7 | 15 | 8 | 0 |
| Edit A to 5 | 6 | 6 | 7 | 15 | 8 | 0 |
| Confirm delivery 5 | 7 | 7 | 7 | 15 | 3 | 5 |
| Confirm return 3 | 8 | 8 | 10 | 15 | 0 | 5 |

C stays held, short by 2 at the end. B is reserved throughout the trip. Create two previews at version 2 with separate keys. Approve one. A fresh attempt on the other must be stale. Use the actual stale request in a test or second tab. Never simulate a server rejection with a UI-only flag.

### Required tests

| Layer | Pass condition |
|---|---|
| Allocator | Exact fixture results, deterministic ties, zero stock, skip unfillable high priority, minimum on increments, release to zero, below-minimum remainder, partial grant, no-op proposal |
| State properties | Run at least 1,000 generated sequences with Hypothesis. Check conservation, nonnegative units, single active load per site, monotonic delivered, actor ownership and unchanged state on rejection. Record failing seed |
| API | Validate OpenAPI 3.1, generated types and real responses. Cover every operation, bad UUID, wrong JSON type, unknown field, oversized input, malformed auth, wrong round and expired session |
| Claims | Two browser contexts with distinct tokens, one success and one ALREADY_CLAIMED. Stress 50 requests using alternating v1/v2 and 50 distinct keys at the same revision against a test table. Expect one commit, 49 logical conflicts after bounded transport retries. Record raw throttles separately |
| Races | Two approvals at same version, edit versus approval, claim versus release, pickup versus reduction. Assert a legal serial outcome. A stale delivery at revision 5 after edit to 5 returns 409, same totals, then revision 6 succeeds |
| Recovery | Drop success response, replay identical delivery and return, verify one event each. Same key different body fails. Force a transaction condition failure and verify no partial items. Replay after terminal load retirement |
| Edge cases | Need drops to zero in transit, full return, increase while out, need below delivered, unauthorized delivery, old link after reset, two visitors concurrently, state near size cap |
| Browser | Three contexts on a clean browser, offline and resume, disabled stale actions, screen reader status, 360 px and desktop. Outsider can complete the trip without coaching |
| AWS | Run integration suite on disposable cloud test resources after local checks. Trace one action by request ID from UI to Lambda log to stored event. Verify deployed CORS preflight and failure paths, no tokens in logs |

**Success evidence.** Record commit, environment, UTC time, count passed/failed/skipped, exact race results, observed instruction refresh delay and any limitations. Aim for the changed instruction within 4 seconds on two active connected phones. Measure across ten edits and report the range. Never present simulated outcomes as field results.

## 9 · Build order, deployment and operations

| Gate in IST | Frontend owner | Backend owner | Required evidence |
|---|---|---|---|
| Thu 08:00–10:00 | Scaffold, publish shell, generate types | SAM stack, first Lambda write/read, CORS | Public app creates a sandbox, GET succeeds, log visible |
| Thu by 23:00 | Coordinator, custom setup, proposal | Domain tests, edit, preview and commit | Deployed 8/15/7 split |
| Fri by 13:00 | Volunteer skeleton and two links | Claim, owner guard, pickup | Two contexts produce one winner |
| Fri by 18:00 | Ledger, stale state, reconnect | Idempotency, conflicts, audit | Tag v1-core after green checks |
| Sat by 14:00 | Updated instructions, return, reset | Delivery, return, race and replay tests | Full 30-unit replay on phones |
| Sat by 20:00 | Usability pass, rough recording | Stress run, permissions, deployment replay | Freeze tested candidate |
| Sun by 14:00 | Record, caption, signed-out playback | Clean checkout verification, README | Public repo, working URL, YouTube under 3 minutes |
| Sun by 18:00 | Write-up and submission review | Verify commit and results | Team submits once, save confirmation |

**Coordination.** One owner edits the contract, the other reviews. Start with shared response fixtures and generated frontend types. Keep main deployable. Integrate at each gate. Maintain a small status file listing last green gate, commands, evidence, blockers and next action. Never overwrite the other builder's work. If only one Codex session is used, work in vertical slices in the order above.

**Local and CI requirements for Codex.** Provide a README with exact tested Windows PowerShell and Linux commands, prerequisites and version pins. Provide reproducible commands for installing locked dependencies, generating types, linting OpenAPI, strict typecheck, lint, unit tests, integration tests, Vite build and Playwright. Use pytest, Hypothesis, a local DynamoDB endpoint and SAM local or an HTTP adapter invoking the same handler. Verify Docker availability early. If unavailable, use a pure in-memory test repository for domain tests and verify transactions on a separate AWS test table. Never treat mocks as concurrency proof. CI runs offline-safe checks on pull requests, excludes cloud secrets on forks and fails on contract drift. Keep separate cloud smoke and test commands.

**Deployment sequence**

1. Confirm AWS identity, service access, region, budget alert and quotas. Keep dev, test and demo resource names distinct. Use SAM parameters for stage, exact allowed origin, creation switch, log level and TTL duration. Use on-demand DynamoDB, TTL, managed encryption, HTTP API access logs with request ID, route, status and latency only. Set Lambda timeout around 8 seconds and client timeout around 12 seconds. Ensure database retries fit the function budget.
2. Publish the static shell to obtain the origin. Validate and build SAM, review the change set and deploy to an authorized account. Export API base URL. Set only the public API URL in the frontend build, configure SPA fallback, rebuild and deploy. Verify the browser network path from the actual hosted origin. If hosting is delayed, run the local UI against a dedicated dev stage with explicit local CORS. Preserve real AWS evidence.
3. Emit JSON application logs containing request ID, route, pseudonymous round ID, event ID, version, result code and duration. Watch 5xx, throttles, elevated latency and invariant errors. Expected 409s are domain outcomes. Redact console captures. Keep the last green frontend artifact and matching backend commit. Roll back both together on a regression, preserve table contents and avoid incompatible schema changes during the event.
4. From a clean checkout repeat setup and golden scenario using a fresh round. Test public links signed out. Document teardown commands for resources owned by this stack. Separate permanent deletion from normal deploys. Keep the demo available for review.

**Cut order.** Drop cosmetic work and custom setup UI before sacrificing the core trip. Keep custom creation API tests. If behind Saturday at 14:00, defer the return button, display 5 delivered and 3 still in transit, disclose the gap and keep the stock balanced. Record all omissions. Never cut ownership, stale checks, the race, stock conservation or visible AWS evidence.

## 10 · Submission and release checklist

- 0:00–0:15 show Night Hub and B short by 5. 0:15–0:50 edit A, explain and approve. 0:50–1:20 race two phones, show the winning request and AWS trace. 1:20–2:00 revise after pickup, deliver 5 and return 3. 2:00–2:25 reject the other pending preview and show the ledger. 2:25–2:45 show the stored event and honest limits. Use actual footage and captions.
- Public repository with truthful history, license and third-party credits, architecture, setup and test evidence. Short write-up explains the user, the decision, AWS behavior, every AI coding tool used, simulated data and known limitations. YouTube public or unlisted under three minutes. Check links signed out. Both teammates must meet registration and verification requirements.
- Report completed features, tested revision, URLs, tests actually run, failures, unverified assumptions and remaining owner actions. No claim of real-world impact without measurements.

## Reference material

- [Winter Hacks brief, schedule and judging](https://www.wemakedevs.org/aws/winter)
- [Official rules](https://www.wemakedevs.org/aws/winter/rules)
- [DynamoDB constraints](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Constraints.html) and [transactions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/transaction-apis.html)
- [DynamoDB TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html)
- [HTTP API CORS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-cors.html)
- [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)

This is a pre-build specification. The limits, implementation choices and test thresholds are engineering decisions. No runtime, cloud deployment or real volunteer outcome has been verified by this document.

