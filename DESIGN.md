# Niyojan · Humanitarian Operations

Local implementation record for Night Round on `fix/release-readiness`, based on 7d0bc8e with existing local changes. The working tree includes the earlier shadcn/ui migration, reliability fixes and offline work. This record describes the combined interface. No change to the allocation engine, API contract or export schema was needed for the redesign.

## Operating model

- **Start** with a clearly labelled simulated round. Keep the supplied blanket, hygiene kit, three-site and custom options together. Show the selected starting conditions before opening the round. Keep temporary access links private. No separate landing page or illustration.
- **Coordinator** uses Allocation, Dispatch and Ledger. A volunteer has Dispatch only. Keep the coordinator tab open. A refresh can lose the in-memory session. Do not add a shortcut that grants a volunteer coordinator privileges.
- **Allocation** places committed stock above the preview, with the decision at right and site needs directly below. At narrow widths stack the decision and stock. Use the actual quantity divided by total received for each stock segment. Retain zero values in the legend, a no-stock state, the patterned available segment and labels independent of colour. For additional sites the strip groups other reservations, while the worksheet keeps individual rows.
- **Night Round acceptance example** starts at 20 reserved for A, 0 for B, 10 available. B is held because its single trip requires 15. Edit A to 8, save and preview. Show release of 12, reservation of 15 and remaining 7. Committed amounts stay unchanged until approval. Edit a need again before approving to test a stale preview. Require a fresh proposal. Review the exact quantities in the confirmation dialog. On approval show 8 + 15 + 7 and reconcile all 30. Whole-pack rules for hygiene kits come from the round.
- **Dispatch** keeps the queue beside task detail on wide screens. Stack on narrow screens. Keep refresh near the heading, print after the task, and saved-device controls after stock actions. Guard claim collisions, pickup, delivery and return independently.
- **Revisions** show the round version and the current instruction. For an outbound load with a return, pair delivery and return amounts. Compare each changed amount with the last observed outbound instruction for that load only when its instruction revision changed. A fresh session may lack history. Never infer previous demand from the original load. The acknowledgment appears before the checklist. It does not move stock. Another revision invalidates prior acknowledgment. Confirm delivery and return separately.
- **Offline** requires a handoff saved online on the same device and profile. Reopen the original volunteer link. The card shows saved quantities, version, IST time and a persistent warning. Never allow stock writes from this card. Reconnect and wait for server data before confirming anything. Connection alone proves nothing about freshness. There is no offline mutation queue. A bare refresh after access credentials leave the URL is outside this recovery path.
- **Ledger** retains timestamps, references, quantities and current reconciliation. Keep tabular regions scrollable where needed. Coordinator JSON and CSV stay client-side. Print retains the selected handoff summary and omits queue controls, saved-device actions and access links.

## Visual and interaction rules

Use web/src/index.css and the existing shadcn/ui primitives. The legacy CSS variable names remain for compatibility. Use mineral #F5F7F6, white surfaces, ink #18262C, muted #53656D, petrol #173D47 and #102F38 on hover, line #D5DEDF, positive #26734D, warning #93510D, critical #B33E35 and focus #176C87. Pair colour with labels. Use borders, 8px control corners and restrained overlays. Reserve motion for changes and disable it for reduced motion.

IBM Plex Sans Latin, Noto Sans Devanagari, Bengali and Tamil subsets ship locally via Vite. Licenses live in web/public/licenses. Keep tabular quantities, native language names and device-local selection. Use the compact desktop header at 1101–1320px with the time still accessible to assistive technology. At narrow widths allow reflow. Use visible keyboard focus, modal focus return and readable Indic line spacing. Add message keys to all five catalogs with matching placeholders.

## Local verification

Run in PowerShell from D:\Niyojan using an installed Chromium and the local virtual environment. Use a fresh unused pytest temporary directory for each run. Keep builds sequential with browser tests to avoid hot reload.

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = 'C:\Users\KRITI KUMARI\Documents\Codex\2026-12-16\role-be-my-ongoing-design-and\work\browsers'
$env:TEMP = $env:TMP = 'D:\Niyojan\.venv\test-tmp'
Set-Location web
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
Set-Location ..
node --test web/src/i18n/messages.test.ts web/src/features/export/exportReport.test.ts web/src/features/export/exportLoader.test.ts
.\.venv\Scripts\python.exe -m pytest tests/contract -q --tb=short
.\.venv\Scripts\python.exe -m pytest tests/browser -q --tb=short --basetemp=.venv/rundesign4
git diff --check
git status --short --branch
```

Baseline browser suite passed 8/8, then expanded offline checks passed 2/2. First redesign run passed 7/8 and found Tamil overflow at 360px. The fix retains responsive unit text and stacks offline quantities on phones. Frontend unit tests passed 20/20, contracts 10/10. Production JS grew from 627.51 to 628.62 kB and CSS from 78.22 to 81.39 kB. Added local Latin and Bengali subsets total 153.43 kB. Vite warns about the main chunk. Lint reports two Fast Refresh warnings in locale.tsx.

## Preview

In one terminal at the repository root set `$env:PYTHONPATH = 'backend/src'` and run `.\.venv\Scripts\python.exe -m local_server --port 8000`. In a second terminal under web run `npm.cmd run preview -- --host 127.0.0.1 --port 4174` after the production build. Open http://127.0.0.1:4174. Use the production preview for offline testing.

## Final checkpoint

Final local Chromium run passed 8/8 in 93.39 seconds. No skips or failures across the 38 final tests. Typecheck, build and git diff whitespace checks passed. The English 1280×720 preview kept header controls on one line, with Site B and Approve proposal visible. Checked approved worksheet overflow in five languages at 320, 375, 390, 640, 768, 1024, 1279, 1280, 1281 and 1440 CSS pixels. Checked keyboard dialog behavior and sampled reduced motion. Dispatch tests cover competing claims, revised 8 to 5 and 3 returned, acknowledgment invalidation and Bengali print media with PDF generation. Production handoff tests check Marathi and Tamil after first offline selection, saved warning and metadata, reconnect and acknowledgment. The same tests visit English, Hindi and Bengali offline.

Still open are fluent-reader review, physical devices and airplane mode, true browser zoom at 200%, comprehensive assistive-technology and contrast review, full print pagination inspection, SAM build and hosted AWS checks. Database integration was not rerun in this frontend pass. Browser offline emulation uses the original volunteer link on a warmed profile. Do not publish volunteer links or QR codes with demo captures.

Tools used here include Codex, the existing Taste and Web Design Guidelines guidance, Chromium via Playwright, Node, Vite and pytest. No external design skill installed.
