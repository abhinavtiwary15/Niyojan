"""Playwright V3 Resource Reuse & Hygiene-Kit Pack Constraints Gate test."""
from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright
import pytest

SCREENSHOT_DIR = Path(
    r"C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\v3"
)


@pytest.mark.browser
def test_v3_resource_reuse_pack_constraints_and_screenshots(live_servers: str) -> None:
    base_url = live_servers
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        coord_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        coord = coord_ctx.new_page()

        try:
            # 1. Start design_v3_kits (40 kits, packSize=5, Site A 20, Site B 15, Available 20)
            coord.goto(base_url, wait_until="domcontentloaded")
            coord.get_by_role("tab", name="V3 Hygiene Kits Demo (40 kits · 5/pack)").click()
            coord.get_by_role("button", name="Open V3 Hygiene Kits Demo").click()

            coord.get_by_text("Whole packs only · 5 kits per pack").wait_for(timeout=10000)
            coord.get_by_text("40 kits · 8 packs").first.wait_for(timeout=10000)

            # Preview & approve 3 packs (15 kits) for Site B, leaving 5 kits available
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_text("15 kits (3 packs)").first.wait_for(timeout=10000)
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)
            coord.get_by_text("35 reserved · 0 in transit · 0 delivered · 5 available = 40").wait_for(timeout=10000)
            coord.screenshot(path=str(SCREENSHOT_DIR / "v3-kits-approved-1440.png"), full_page=True)

            # Verify hygiene_kits JSON export includes resourceType & packSize
            with coord.expect_download() as dl_json_info:
                coord.get_by_role("button", name="Download round summary (JSON)").click()
            dl_json = dl_json_info.value
            summary = json.loads(Path(dl_json.path()).read_text(encoding="utf-8"))
            assert summary["resourceType"] == "hygiene_kits"
            assert summary["packSize"] == 5

            # 2. Resource switching between Hygiene kits and Blankets clears preview & prevents cross-resource leakage
            resource_select = coord.get_by_label("Resource")
            resource_select.select_option("blankets")
            coord.get_by_role("tab", name="V1 Night Round Demo (30 blankets · 2 sites)").click()
            coord.get_by_role("button", name="Open V1 Night Round Demo").click()
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("8")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 20 to 8.").wait_for(timeout=10000)
            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_text("Pending approval").wait_for(timeout=10000)

            # Switch to Hygiene kits -> sees 40-kit round, no blanket preview
            coord.get_by_label("Resource").select_option("hygiene_kits")
            coord.get_by_text("Whole packs only · 5 kits per pack").wait_for(timeout=10000)
            assert coord.get_by_text("Pending approval").count() == 0

            # Switch back to Blankets -> preview was cleared
            coord.get_by_label("Resource").select_option("blankets")
            coord.get_by_text("30 of 30 accounted for").wait_for(timeout=10000)
            assert coord.get_by_text("Pending approval").count() == 0

            # 3. Switch to Hygiene kits in Hindi at 360x780 -> capture v3-kits-hindi-360.png
            coord.get_by_label("Resource").select_option("hygiene_kits")
            coord.get_by_text("Whole packs only · 5 kits per pack").wait_for(timeout=10000)
            coord.get_by_role("button", name="हिन्दी").click()
            coord.wait_for_function("document.documentElement.lang === 'hi'")
            coord.set_viewport_size({"width": 360, "height": 780})
            overflow = coord.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Horizontal overflow detected at 360x780 in Hindi V3 kits view"
            coord.screenshot(path=str(SCREENSHOT_DIR / "v3-kits-hindi-360.png"), full_page=True)

            # 4. Pack blocker test in fresh context: custom hygiene_kits round with need=16, min=16
            coord2_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            coord2 = coord2_ctx.new_page()
            try:
                coord2.goto(base_url, wait_until="domcontentloaded")
                coord2.get_by_role("tab", name="Custom Round").click()
                coord2.get_by_label("Resource Type").select_option("hygiene_kits")
                coord2.locator("#custom-received").fill("20")
                coord2.get_by_label("Site 1 need").fill("16")
                coord2.get_by_label("Site 1 minimum").fill("16")
                coord2.get_by_label("Site 2 need").fill("0")
                coord2.get_by_label("Site 2 minimum").fill("1")
                coord2.get_by_role("button", name="Start Custom Round").click()

                coord2.get_by_text("Whole packs only · 5 kits per pack").wait_for(timeout=10000)
                coord2.get_by_role("button", name="Preview allocation").click()
                coord2.get_by_text("Pack size prevents allocation").first.wait_for(timeout=10000)
                coord2.get_by_text("16 kits cannot be supplied in whole packs of 5.").first.wait_for()
                coord2.screenshot(path=str(SCREENSHOT_DIR / "v3-pack-blocker-1440.png"), full_page=True)
            finally:
                coord2_ctx.close()
        finally:
            coord_ctx.close()
            browser.close()
