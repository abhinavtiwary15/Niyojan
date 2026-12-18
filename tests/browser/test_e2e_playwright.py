"""Playwright E2E tests for Niyojan Night Round (3 contexts: Coordinator, V1, V2)."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import time

from playwright.sync_api import expect, sync_playwright
import pytest


@pytest.mark.browser
def test_e2e_30_blanket_golden_scenario_and_accessibility(live_servers: str) -> None:
    base_url = live_servers

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:
            raise RuntimeError(
                "Failed to launch Playwright Chromium. Install browser binaries with "
                "`.venv\\Scripts\\python.exe -m playwright install chromium` "
                "(or `.venv/bin/python -m playwright install chromium`)."
            ) from exc
        coord_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        v1_ctx = browser.new_context(viewport={"width": 360, "height": 800})
        v2_ctx = browser.new_context(viewport={"width": 360, "height": 800})

        coord = coord_ctx.new_page()
        v1 = v1_ctx.new_page()
        v2 = v2_ctx.new_page()

        try:
            # 1. Coordinator starts demo round
            coord.goto(base_url, wait_until="networkidle")
            coord.get_by_role("link", name="Explore a demo").first.click()
            coord.get_by_role("tab", name="Blankets · Prioritize across three sites").click()
            coord.get_by_role("button", name="Start Demo (Night Hub · 30 blankets)").click()

            coord.get_by_text("Simulated data").first.wait_for(timeout=10000)
            coord.get_by_text("Live allocation").first.wait_for(timeout=10000)

            # 2. Edit Site A need from 20 -> 8 via Edit confirmed need Sheet
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("8")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 20 to 8.").wait_for(timeout=10000)

            # 3. Create preview at v2, then open Approve dialog
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_role("button", name="Approve proposal").wait_for(timeout=10000)

            # 4. Approve preview -> v3
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)

            # 5. Extract V1 and V2 links (coordinator-only) and open on 360px mobile viewports
            v1_url = coord.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
            v2_url = coord.get_by_role("link", name="Open Volunteer B Tab").get_attribute("href")
            assert v1_url and "#roundId=" in v1_url and "&token=" in v1_url
            assert v2_url and "#roundId=" in v2_url and "&token=" in v2_url

            v1_logs: list[str] = []
            t0 = time.monotonic()
            v1.on("console", lambda m: v1_logs.append(f"{time.monotonic()-t0:.2f}s CONSOLE {m.type}: {m.text}"))
            v1.on("request", lambda r: v1_logs.append(f"{time.monotonic()-t0:.2f}s REQ {r.method} {r.url}") if "/v1/" in r.url else None)
            v1.on("requestfailed", lambda r: v1_logs.append(f"{time.monotonic()-t0:.2f}s REQFAIL {r.url}: {r.failure}"))
            v1.on("response", lambda r: v1_logs.append(f"{time.monotonic()-t0:.2f}s RESP {r.status} {r.url}") if "/v1/" in r.url else None)

            v1.goto(v1_url, wait_until="domcontentloaded")
            v2.goto(v2_url, wait_until="domcontentloaded")

            # Fragment cleared from URL before/after load
            v1.wait_for_function("!window.location.hash", timeout=10000)
            v2.wait_for_function("!window.location.hash", timeout=10000)

            # Select Site A task on both volunteers
            v1_row_a = v1.locator("tr.v2-queue-row").filter(has_text="Site A").first.locator("button.v2-queue-row-btn")
            v2_row_a = v2.locator("tr.v2-queue-row").filter(has_text="Site A").first.locator("button.v2-queue-row-btn")
            v1_row_a.wait_for(timeout=15000)
            v2_row_a.wait_for(timeout=10000)
            v1_row_a.click()
            v2_row_a.click()

            v1_claim_btn = v1.get_by_role("button", name="Claim task")
            v2_claim_btn = v2.get_by_role("button", name="Claim task")
            v1_claim_btn.wait_for(timeout=10000)
            v2_claim_btn.wait_for(timeout=10000)

            # Accessibility checks on 360px mobile viewport:
            # - >= 44px touch target
            box = v1_claim_btn.bounding_box()
            assert box is not None and box["height"] >= 44, f"Touch target too small: {box}"
            # - aria-live region exists
            assert v1.locator("[aria-live='polite']").count() >= 1
            # - No horizontal overflow at 360px
            overflow = v1.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Horizontal overflow detected at 360px width"

            # 7. Race: V1 claims first, V2 tries to claim with stale OPEN view -> sees exact message
            v1_claim_btn.click()
            v1.get_by_role("button", name="Confirm pickup").wait_for(timeout=10000)

            v2_claim_btn.click()
            v2.get_by_text("This task has changed. Review the latest assignment.").first.wait_for(timeout=10000)

            # 8. V1 picks up load A via confirmation dialog
            v1.get_by_role("button", name="Confirm pickup").click()
            v1.get_by_role("alertdialog").get_by_role("button", name="Confirm pickup").click()
            v1.get_by_role("button", name="Confirm delivery").wait_for(timeout=10000)

            # 9. Coordinator waits to sync v5, then reduces A need to 5 while OUT
            coord.get_by_text("15 reserved · 8 in transit · 0 delivered · 7 available = 30").wait_for(timeout=10000)
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("5")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 8 to 5.").wait_for(timeout=10000)

            # 10. V1 receives updated instruction, old Confirm delivery button is disabled until confirmed
            v1.get_by_text("Updated · Deliver 5 to A. Bring 3 back.").wait_for(timeout=10000)
            deliver_btn = v1.get_by_role("button", name="Confirm delivery")
            assert deliver_btn.is_disabled(), "Delivery button must be disabled until updated instruction is confirmed"

            v1.get_by_role("button", name="Confirm Updated Instruction").click()
            v1.get_by_text("Instruction acknowledged.").first.wait_for(timeout=10000)
            expect(deliver_btn).to_be_enabled(timeout=10000)
            deliver_btn.click()
            v1.get_by_role("alertdialog").get_by_role("button", name="Confirm delivery").click()

            # 11. Surplus return: "3 still with you" and "Return 3" -> Completed tab shows Site A · Closed
            v1.get_by_text("3 still with you").wait_for(timeout=10000)
            v1.get_by_role("button", name="Return 3").click()
            v1.get_by_role("tab", name="Completed").click()
            v1.locator(".v2-queue-col").get_by_text("Site A").first.wait_for(timeout=10000)
            v1.locator(".v2-queue-col").get_by_text("Closed").first.wait_for(timeout=10000)

            # 12. Offline UI blocking check on V1
            v1_ctx.set_offline(True)
            v1.evaluate("window.dispatchEvent(new Event('offline'))")
            v1.get_by_text("Offline").first.wait_for(timeout=5000)
            v1_ctx.set_offline(False)

            # 13. Coordinator sees final v7 stock (15 reserved, 0 in transit, 5 delivered, 10 available = 30) and 1 approval group
            coord.get_by_text("15 reserved · 0 in transit · 5 delivered · 10 available = 30").wait_for(timeout=10000)
            coord.locator(".v1-ledger-group").first.wait_for(timeout=10000)

            # 14. V3 Coordinator JSON & CSV export + volunteer isolation
            assert v1.get_by_role("button", name="Download round summary (JSON)").count() == 0
            assert v1.get_by_role("button", name="Download ledger (CSV)").count() == 0

            with coord.expect_download() as dl_json_info:
                coord.get_by_role("button", name="Download round summary (JSON)").click()
            dl_json = dl_json_info.value
            summary = json.loads(Path(dl_json.path()).read_text(encoding="utf-8"))
            rid = summary["roundId"]
            assert dl_json.suggested_filename == f"niyojan-round-{rid}-v9-summary.json"
            assert summary["reportSchemaVersion"] == 1
            assert summary["asOfVersion"] == 9
            assert summary["stock"] == {"received": 30, "available": 10, "reserved": 15, "inTransit": 0, "delivered": 5}
            assert [e["version"] for e in summary["ledger"]] == list(range(1, 10))

            with coord.expect_download() as dl_csv_info:
                coord.get_by_role("button", name="Download ledger (CSV)").click()
            dl_csv = dl_csv_info.value
            assert dl_csv.suggested_filename == f"niyojan-round-{rid}-v9-ledger.csv"
            csv_text = Path(dl_csv.path()).read_text(encoding="utf-8")
            rows = list(csv.reader(io.StringIO(csv_text)))
            assert rows[0] == [
                "roundId", "asOfVersion", "simulated", "version", "at",
                "actor", "kind", "subject", "details",
                "received", "available", "reserved", "inTransit", "delivered",
            ]
            assert len(rows) == 10
            assert [int(r[3]) for r in rows[1:]] == list(range(1, 10))
        except Exception:
            print("V1 BODY:", v1.inner_text("body"))
            print("V1 URL:", v1.url)
            print("V1 LOGS:", v1_logs)
            raise
        finally:
            coord_ctx.close()
            v1_ctx.close()
            v2_ctx.close()
            browser.close()


@pytest.mark.browser
def test_e2e_v2_policy_capacity_weight_and_bilingual_hindi(live_servers: str) -> None:
    base_url = live_servers

    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as exc:
            raise RuntimeError(
                "Failed to launch Playwright Chromium. Install browser binaries with "
                "`.venv\\Scripts\\python.exe -m playwright install chromium` "
                "(or `.venv/bin/python -m playwright install chromium`)."
            ) from exc

        coord_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        v1_ctx = browser.new_context(viewport={"width": 360, "height": 800})

        coord = coord_ctx.new_page()
        v1 = v1_ctx.new_page()

        try:
            # 1. Coordinator creates custom V2 round: 6 received, capacity 4, P2 weight 5 > P1 weight 1
            coord.goto(base_url, wait_until="networkidle")
            coord.get_by_role("link", name="Create a relief round").press("Enter")
            policy = coord.locator(".policy-editor")
            assert policy.get_attribute("open") is None
            expect(coord.locator("#setup-heading")).to_be_focused()
            assert coord.get_by_role("button", name="Round setup").get_attribute("aria-pressed") == "true"
            policy.locator("summary").click()
            coord.locator("#custom-received").fill("6")
            coord.locator("#custom-capacity").fill("4")
            coord.locator("#custom-weight-1").fill("1")
            coord.locator("#custom-weight-2").fill("5")
            coord.locator("#custom-weight-3").fill("1")

            coord.get_by_label("Site 1 need").fill("6")
            coord.get_by_label("Site 1 minimum").fill("3")
            coord.get_by_label("Site 1 priority").select_option("1")

            coord.get_by_label("Site 2 need").fill("6")
            coord.get_by_label("Site 2 minimum").fill("2")
            coord.get_by_label("Site 2 priority").select_option("2")

            coord.get_by_role("button", name="Start Custom Round").click()
            coord.get_by_text("6 blankets total").wait_for(timeout=10000)

            # 2. Preview allocation & approve -> B (weight 5) gets 4
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_role("button", name="Approve proposal").wait_for(timeout=10000)
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)

            # 3. V1 claims and picks up B (4) on 360px viewport in English
            v1_url = coord.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
            assert v1_url and "#roundId=" in v1_url
            v1.goto(v1_url, wait_until="domcontentloaded")
            v1.wait_for_function("!window.location.hash", timeout=10000)

            v1.locator("tr.v2-queue-row").filter(has_text="Site B").first.locator("button.v2-queue-row-btn").wait_for(timeout=15000)
            v1.locator("tr.v2-queue-row").filter(has_text="Site B").first.locator("button.v2-queue-row-btn").click()
            v1.get_by_role("button", name="Claim task").click()
            v1.get_by_role("button", name="Confirm pickup").click()
            v1.get_by_role("alertdialog").get_by_role("button", name="Confirm pickup").click()
            v1.get_by_role("button", name="Confirm delivery").wait_for(timeout=10000)

            # 4. Switch both Coordinator and V1 to Hindi via keyboard/focus and verify session preserved
            coord_language = coord.locator(".lang-select")
            coord_language.focus()
            coord_language.press("ArrowDown")
            coord.wait_for_function("document.documentElement.lang === 'hi'")
            coord.get_by_label("संसाधन").wait_for()

            v1_language = v1.locator(".lang-select")
            v1_language.focus()
            v1_language.press("ArrowDown")
            v1.wait_for_function("document.documentElement.lang === 'hi'")
            v1.get_by_role("button", name="वितरण की पुष्टि करें").wait_for(timeout=10000)

            # 5. Coordinator (in Hindi) syncs v4 (4 in transit), then edits Site B need from 6 -> 3 while OUT (4)
            coord.get_by_text("0 आरक्षित · 4 रास्ते में · 0 वितरित · 2 उपलब्ध = 6").wait_for(timeout=10000)
            coord.get_by_text("एक यात्रा में न्यूनतम 3").first.wait_for(timeout=10000)
            coord.get_by_role("button", name="साइट B की माँग संपादित करें").click()
            coord.get_by_label("पुष्ट आवश्यक कंबल").fill("3")
            coord.get_by_role("button", name="पुष्ट माँग सहेजें").click()
            coord.get_by_role("button", name="पुष्ट माँग सहेजें").wait_for(state="detached", timeout=10000)

            # 6. V1 (in Hindi) receives revised instruction, confirms, delivers 3, returns 1
            v1.get_by_text("अपडेट · B पर 3 वितरित करें। 1 वापस लाएँ।").wait_for(timeout=10000)
            deliver_hi = v1.get_by_role("button", name="वितरण की पुष्टि करें")
            assert deliver_hi.is_disabled(), "Hindi delivery button must be disabled until confirmed"
            v1.get_by_role("button", name="अपडेट किए गए निर्देश की पुष्टि करें").click()
            v1.wait_for_function(
                "() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent?.includes('वितरण की पुष्टि करें')); return Boolean(b && !b.disabled); }",
                timeout=10000,
            )
            assert not deliver_hi.is_disabled()
            deliver_hi.click()
            v1.get_by_role("alertdialog").get_by_role("button", name="वितरण की पुष्टि करें").click()

            v1.get_by_text("1 अभी भी आपके पास हैं").wait_for(timeout=10000)
            v1.get_by_role("button", name="1 वापस करें").click()
            v1.get_by_role("tab", name="पूर्ण").click()
            v1.locator(".v2-queue-col").get_by_text("साइट B").first.wait_for(timeout=10000)
            v1.locator(".v2-queue-col").get_by_text("बंद").first.wait_for(timeout=10000)

            # 360px layout & screen-reader semantics in Hindi
            assert v1.locator("[aria-live='polite']").count() >= 1
            overflow = v1.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Horizontal overflow detected at 360px width in Hindi"

            # 7. Subsequent trip preview in Hindi after B closes: A can now receive 3
            coord.get_by_text("0 आरक्षित · 0 रास्ते में · 3 वितरित · 3 उपलब्ध = 6").wait_for(timeout=10000)
            coord.get_by_role("button", name="आवंटन पूर्वावलोकन").click()
            coord.get_by_role("button", name="प्रस्ताव स्वीकृत करें").wait_for(timeout=10000)

            # 8. V3 Hindi export controls at 360px, keyboard activation, aria-live status, and canonical UTC/codes
            coord.set_viewport_size({"width": 360, "height": 800})
            json_btn_hi = coord.get_by_role("button", name="राउंड सारांश डाउनलोड करें (JSON)")
            json_btn_hi.focus()
            with coord.expect_download() as dl_hi_json_info:
                json_btn_hi.press("Enter")
            dl_hi_json = dl_hi_json_info.value
            assert dl_hi_json.suggested_filename.endswith("-v8-summary.json")
            coord.get_by_text("v8 (8 घटनाएँ) डाउनलोड हो गईं।").wait_for(timeout=10000)
            assert coord.locator("[aria-live='polite']").count() >= 1
            hi_summary = json.loads(Path(dl_hi_json.path()).read_text(encoding="utf-8"))
            assert hi_summary["asOfVersion"] == 8
            assert hi_summary["expiresAt"].endswith("Z")
            assert hi_summary["exportedAt"].endswith("Z")
            assert all(e["at"].endswith("Z") for e in hi_summary["ledger"])
            assert hi_summary["ledger"][0]["kind"] == "CREATE"

            with coord.expect_download() as dl_hi_csv_info:
                coord.get_by_role("button", name="लेज़र डाउनलोड करें (CSV)").click()
            dl_hi_csv = dl_hi_csv_info.value
            assert dl_hi_csv.suggested_filename.endswith("-v8-ledger.csv")
        finally:
            coord_ctx.close()
            v1_ctx.close()
            browser.close()
