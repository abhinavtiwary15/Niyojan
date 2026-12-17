# Niyojan · Limitations, Pilot Requirements & Credits

## Simulated Data Disclosure

Every screen, API snapshot (`"simulated": true`), and demo recording carries a **"Simulated data"** indicator. All sites (`A`, `B`, `C`), stock counts (30 blankets at Night Hub), and volunteer identities (`v1`, `v2`) are synthetic sandbox data. No real shelter names, addresses, GPS coordinates, or recipient records are collected or stored.

---

## Deliberate Boundaries (V1 Sandbox)

To keep the hackathon build focused on atomic inventory conservation and deterministic explainability, the following are intentionally out of scope:

- **No route optimization or multi-depot transfers**: Single collection point ("Night Hub") and single resource type (blankets).
- **No permanent accounts or identity verification**: Uses ephemeral 32-byte bearer capability tokens in browser tab memory with an 8-hour round TTL. Refreshing a tab loses the session.
- **No claim expiry or automatic reassignment**: An abandoned `CLAIMED` or `OUT` load stays reserved/in-transit; in the sandbox, starting a fresh round recovers a stuck demo.
- **No partial manual delivery entry**: Volunteers confirm the exact server-computed `toDeliver` and `toReturn` quantities.
- **No offline write queue, push notifications, or chat**: Clients poll active tabs every 2 seconds and block writes when stale (>6s without fresh snapshot) or offline.
- **No LLM in the allocation loop**: Allocation and reason strings are 100% deterministic.

---

## Requirements for a Real-World Pilot

Before deploying Niyojan for real relief operations, a production pilot would require:

1. **Verified identities & RBAC**: Replace ephemeral bearer tokens with managed authentication, organization membership checks, and token revocation.
2. **Claim timeouts & reassignment**: Allow coordinators to release or reassign abandoned `CLAIMED` loads and handle partial/damaged returns.
3. **Correction & audit workflows**: Support verified shelter intake confirmation and post-delivery discrepancy reconciliation.
4. **Field testing**: Measure real-world mobile connectivity, instruction-refresh latency, and shelter-contact confirmation workflows with volunteer organizers.

---

## Third-Party & AI Tool Credits

### Core Stack & Libraries
- **Frontend**: React, Vite, TypeScript, TanStack Query, Tailwind CSS / CSS, QR code generation (local), Playwright (E2E).
- **Backend & Contracts**: Python 3.12, Pydantic v2, `boto3`, `pytest`, `hypothesis` (property-based testing), OpenAPI 3.1.
- **Infrastructure**: AWS SAM, Amazon API Gateway (HTTP API v2), AWS Lambda, Amazon DynamoDB, Amazon CloudWatch.

### AI Coding Assistance Disclosure
- Engineering planning, contract drafting, code implementation, test generation, and documentation were assisted by AI coding agents (Antigravity / Gemini-based coding agents) under human-defined specifications (`Niyojan-Engineering-Plan.md` and `Niyojan.openapi.json`). All generated code and documentation were verified against automated test suites and contract checks.
