# Niyojan · 2:45 Hackathon Demo Rehearsal Script

This script follows Section 10 of `Niyojan-Engineering-Plan.md` using the seeded **Night Hub** 30-blanket fixture.

## Pre-Demo Setup (Before Recording)

1. Open the deployed (or local) app in **three clean browser contexts** (Coordinator desktop window + two 360 px mobile-viewport windows for **V1** and **V2**).
2. Verify the **"Simulated data"** badge is visible on all screens.
3. Click **Start Demo (Night Hub · 30 blankets)** in the Coordinator window.
4. Open the **V1** and **V2** volunteer links in the two mobile viewports (URL fragments are stripped immediately on load).

---

## 0:00 – 0:15 · Night Hub & Site B Short by 5

- **Show**: Coordinator dashboard at `version = 1`.
  - Stock strip: `Received: 30` | `Available: 10` | `Reserved: 20` | `In Transit: 0` | `Delivered: 0`.
  - Sites: **A** (`need: 20`, `min: 5`, `priority: 1`, `OPEN` load for 20 at `rev 1`), **B** (`need: 15`, `min: 15`, `priority: 1`), **C** (`need: 12`, `min: 12`, `priority: 2`).
- **Narration / Caption**: *"Night Hub starts with 30 blankets: 20 reserved for A, 10 available. B needs 15 with a minimum trip of 15, so B is held—short by 5."*

## 0:15 – 0:50 · Edit Site A, Preview Twice & Approve

1. In Coordinator, edit **A's need** from `20` to **`8`** (`PUT /needs/A` -> `version = 2`, A load `rev 2`, stock still `10 / 20 / 0 / 0`).
2. Click **Preview Allocation** (`POST /proposals` -> creates Preview #1 at `baseVersion = 2`).
   - Point out the deterministic explanation:
     - **A**: `20 -> 8` (`RELEASE`, 12 units returned to pool)
     - **B**: `0 -> 15` (`ALLOCATE`)
     - **C**: `0 -> 0` (`HELD`, `shortBy: 5` — 7 available, minimum 12)
     - Projected `availableAfter: 7`
3. *(For the 2:00 stale demo)* Open a second Coordinator tab or trigger a second **Preview Allocation** (`POST /proposals` -> creates Preview #2 at `baseVersion = 2`) and keep it visible.
4. Click **Approve** on Preview #1 (`POST /approve` -> `version = 3`, A `rev 3`).
   - Stock strip updates: `Available: 7`, `Reserved: 23`, `In Transit: 0`, `Delivered: 0`.

## 0:50 – 1:20 · Race Two Phones & AWS Trace

1. Position **V1** and **V2** mobile viewports side-by-side; both show **Site A · 8 blankets · OPEN**.
2. Tap **Claim** on **V1**, then immediately tap **Claim** on **V2** (or trigger simultaneously).
   - **V1** wins (`version = 4`, A `rev 4`, `CLAIMED` by `v1`).
   - **V2** receives `409 ALREADY_CLAIMED` and displays: **"Another volunteer claimed this load."**
3. Briefly show the **requestId** / AWS CloudWatch JSON log or DynamoDB conditional transaction trace confirming one winner and zero duplicate claims.
4. On **V1**, tap **Pick Up** (`version = 5`, A `rev 5`, `OUT`, `toDeliver: 8`, `toReturn: 0`).
   - Stock strip: `Available: 7`, `Reserved: 15`, `In Transit: 8`, `Delivered: 0`.

## 1:20 – 2:00 · Revise After Pickup, Deliver 5, Return 3

1. In Coordinator, edit **A's need** from `8` to **`5`** while the load is `OUT` (`version = 6`, A `rev 6`, `toDeliver: 5`, `toReturn: 3`).
2. On **V1's phone** (within the 2s poll), the card updates to:
   **"Updated · Deliver 5 to A. Bring 3 back."**
   - Previous actions are disabled until V1 explicitly confirms from the updated instruction card.
3. On **V1**, tap **Confirm Delivery (5)** (`version = 7`, A `rev 7`, `RETURN_DUE`, `units: 3`).
   - V1 sees: **"3 still with you"** and the **Return 3** button.
   - Stock strip: `Available: 7`, `Reserved: 15`, `In Transit: 3`, `Delivered: 5`.
4. On **V1**, tap **Confirm Return (3)** (`version = 8`, A `rev 8`, `CLOSED`, `units: 0`).
   - Stock strip: `Available: 10`, `Reserved: 15`, `In Transit: 0`, `Delivered: 5`.

## 2:00 – 2:25 · Reject Stale Preview & Inspect Ledger

1. Switch to the stale **Preview #2** (created at `baseVersion = 2`) and attempt to **Approve** it.
   - The server rejects it with `409 STALE_PROPOSAL` and the UI displays the stale banner (**Recalculate**).
2. Scroll to the **Ledger** section on the Coordinator dashboard:
   - Show the immutable audit trail from `CREATE` (`v1`) through `RETURN` (`v8`), with `B` reserved at `15` and `C` still held (`shortBy: 2` since `10` are available for `min 12`).

## 2:25 – 2:45 · Stored Event & Honest Limits

1. Highlight a stored `EVT#0000000008` / CloudWatch log entry showing `roundId`, `eventId`, `version`, `actor`, and balanced stock totals (`10 + 15 + 0 + 5 = 30`), with zero secrets logged.
2. State the honest boundaries:
   - Simulated data only; no real volunteer accounts, GPS, or route optimization.
   - Abandoned claims stay reserved in this sandbox; a production pilot would add claim timeouts, verified identities, and field testing.
