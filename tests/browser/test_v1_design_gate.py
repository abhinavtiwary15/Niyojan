"""Playwright V1 Release Gate test matching DESIGN.md (2-site V1 demo, stale, reconciliation, screenshots)."""
from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright
import pytest

SCREENSHOT_DIR = Path(
    r"C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\v1"
)


@pytest.mark.browser
def test_v1_release_gate_design_flow_and_screenshots(live_servers: str) -> None:
    base_url = live_servers
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        coord_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        coord = coord_ctx.new_page()
        coord2_ctx = None
        captured_auth: dict[str, str] = {}

        def _capture_auth(req) -> None:
            if "/v1/rounds/" in req.url and "authorization" in req.headers:
                parts = req.url.split("/v1/rounds/")[1].split("/")
                if parts[0]:
                    captured_auth["round_id"] = parts[0]
                    captured_auth["token"] = req.headers["authorization"].removeprefix("Bearer ").strip()

        coord.on("request", _capture_auth)

        try:
            # 1. Start the design_v1 2-site demo (30 blankets, Site A 20/20, Site B 15/0, Available 10)
            coord.goto(base_url, wait_until="networkidle")
            coord.get_by_role("tab", name="V1 Night Round Demo (30 blankets · 2 sites)").click()
            coord.get_by_role("button", name="Open V1 Night Round Demo").click()

            coord.get_by_text("Site B is 5 blankets short").wait_for(timeout=10000)
            coord.get_by_text("Site B needs at least 15 blankets in one trip. 10 are available.").wait_for()
            coord.get_by_text("30 of 30 accounted for").wait_for()
            assert coord.get_by_role("button", name="Approve proposal").count() == 0

            # 2. Capture v1-held-1440.png at 1440x900
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-held-1440.png"), full_page=True)

            # 3. Click Preview allocation -> Insufficient stock (Short by 5) -> capture v1-insufficient-1440.png
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_text("Insufficient stock").wait_for(timeout=10000)
            coord.get_by_text("Short by 5.").wait_for()
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-insufficient-1440.png"), full_page=True)

            # 4. Edit Site A to 8 using keyboard-only interaction + test invalid input "abc"
            edit_a_btn = coord.get_by_role("button", name="Edit need for Site A")
            edit_a_btn.focus()
            edit_a_btn.press("Enter")

            need_input = coord.get_by_label("Confirmed blankets needed")
            need_input.wait_for(timeout=5000)
            need_input.fill("abc")
            need_input.press("Enter")
            coord.get_by_text("Enter a whole number of 0 or more.").wait_for(timeout=5000)

            need_input.fill("8")
            need_input.press("Enter")
            coord.get_by_text("Site A’s confirmed need changed from 20 to 8.").wait_for(timeout=10000)

            # Committed balance still reads 20 + 0 + 10
            coord.get_by_text("20 reserved · 0 in transit · 0 delivered · 10 available = 30").wait_for()

            # 5. Preview allocation -> 8 / 15 / 7 and -12 / +15 -> capture 1440, 1280, 360
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_text("Pending approval").wait_for(timeout=10000)
            coord.get_by_text("Released 12 · Reserved 15").wait_for()
            coord.get_by_text("−12").wait_for()
            coord.get_by_text("+15").wait_for()

            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-pending-1440.png"), full_page=True)

            coord.set_viewport_size({"width": 1280, "height": 720})
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-pending-1280.png"), full_page=True)

            coord.set_viewport_size({"width": 360, "height": 780})
            overflow = coord.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Horizontal overflow detected at 360x780 in V1 pending state"
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-pending-360.png"), full_page=True)

            coord.set_viewport_size({"width": 1440, "height": 900})

            # 6. Click Approve proposal, then Cancel/Escape -> focus returns and preview survives
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("alertdialog").wait_for(timeout=5000)
            coord.get_by_role("alertdialog").get_by_text(
                "Release 12 blankets from Site A and reserve 15 for Site B. After approval, 7 blankets will be available."
            ).wait_for()
            assert coord.get_by_role("button", name="Back to review").evaluate(
                "el => document.activeElement === el"
            )
            coord.keyboard.press("Escape")
            assert coord.get_by_role("alertdialog").count() == 0
            coord.get_by_text("Pending approval").wait_for()

            # 7. Stale demo: second coordinator context saves Site A at 9; original attempts approval -> Stale proposal
            assert "round_id" in captured_auth and "token" in captured_auth
            coord_url = f"{base_url}/#roundId={captured_auth['round_id']}&token={captured_auth['token']}"
            coord2_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
            coord2 = coord2_ctx.new_page()
            coord2.goto(coord_url, wait_until="domcontentloaded")
            coord2.get_by_role("button", name="Edit need for Site A").wait_for(timeout=10000)
            coord2.get_by_role("button", name="Edit need for Site A").click()
            coord2.get_by_label("Confirmed blankets needed").fill("9")
            coord2.get_by_role("button", name="Save confirmed need").click()
            coord2.get_by_text("Site A’s confirmed need changed from 8 to 9.").wait_for(timeout=10000)

            # Original context attempts approval -> hits version conflict -> Stale proposal
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Stale proposal").first.wait_for(timeout=10000)
            coord.get_by_text("No allocation movements recorded yet").wait_for()
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-stale-1440.png"), full_page=True)

            # 8. Restore Site A to 8, refresh preview, and approve once (testing double-click / single commit)
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("8")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 9 to 8.").wait_for(timeout=10000)

            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_text("Pending approval").wait_for(timeout=10000)

            coord.get_by_role("button", name="Approve proposal").click()
            approve_btn = coord.get_by_role("button", name="Approve allocation")
            approve_btn.dblclick()

            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)
            coord.get_by_text("23 reserved · 0 in transit · 0 delivered · 7 available = 30").wait_for()
            coord.get_by_text("30 of 30 accounted for").wait_for()
            coord.locator(".v1-ledger-group").first.wait_for(timeout=10000)
            assert coord.locator(".v1-ledger-group").count() == 1
            assert coord.locator(".v1-ledger-table tbody tr").count() == 2

            # Reload via coordinator URL and verify persistence
            coord.goto(coord_url, wait_until="domcontentloaded")
            coord.get_by_text("23 reserved · 0 in transit · 0 delivered · 7 available = 30").wait_for(timeout=10000)
            coord.locator(".v1-ledger-group").first.wait_for(timeout=10000)
            assert coord.locator(".v1-ledger-group").count() == 1
            coord.screenshot(path=str(SCREENSHOT_DIR / "v1-approved-1440.png"), full_page=True)
        finally:
            if coord2_ctx is not None:
                coord2_ctx.close()
            coord_ctx.close()
            browser.close()
