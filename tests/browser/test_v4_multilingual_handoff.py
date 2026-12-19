"""Playwright Two-Device Multilingual (English + Bengali) Handoff & Reliability Gate."""
from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright
import pytest


@pytest.mark.browser
def test_v4_two_device_multilingual_handoff_and_offline_reliability(
    live_servers: str, tmp_path: Path,
) -> None:
    base_url = live_servers
    screenshot_dir = Path(os.environ.get("NIYOJAN_SCREENSHOT_DIR", str(tmp_path)))
    screenshot_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        coord_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        v1_ctx = browser.new_context(viewport={"width": 360, "height": 780})

        coord = coord_ctx.new_page()
        v1 = v1_ctx.new_page()

        try:
            # 1. Start 30-blanket demo round; edit A 20 -> 8, preview & approve so A=8, B=15
            coord.goto(base_url, wait_until="domcontentloaded")
            coord.get_by_role("link", name="Explore a demo").first.click()
            coord.get_by_role("tab", name="Blankets · Prioritize across three sites").click()
            coord.get_by_role("button", name="Start Demo (Night Hub · 30 blankets)").click()
            coord.get_by_text("Live allocation").first.wait_for(timeout=10000)

            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("8")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 20 to 8.").wait_for(timeout=10000)

            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)

            v1_url = coord.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
            assert v1_url and "#roundId=" in v1_url and "&token=" in v1_url

            # Open V1 in second context and switch V1 to Bengali (bn)
            v1.goto(v1_url, wait_until="commit")
            v1.wait_for_function("!window.location.hash", timeout=15000)
            v1.locator(".lang-select").select_option("bn")
            v1.wait_for_function("document.documentElement.lang === 'bn'")
            v1.wait_for_function("document.documentElement.dir === 'ltr'")

            # Switch Coordinator to Dispatch (English) and verify both see Site A (8)
            coord.get_by_role("link", name="Dispatch").click()
            coord.locator("tr.v2-queue-row").filter(has_text="Site A").first.wait_for(timeout=10000)
            v1_row_a = v1.locator("tr.v2-queue-row").filter(has_text="সাইট A").first.locator("button.v2-queue-row-btn")
            v1_row_a.wait_for(timeout=10000)

            # 2. V1 claims and picks up Site A (8 blankets) in Bengali
            v1_row_a.click()
            v1.get_by_role("button", name="কাজ দাবি করুন").click()
            v1.get_by_role("button", name="পিকআপ নিশ্চিত করুন").click()
            v1.get_by_role("alertdialog").get_by_role("button", name="পিকআপ নিশ্চিত করুন").click()
            v1.get_by_role("button", name="বিতরণ নিশ্চিত করুন").wait_for(timeout=10000)

            # Coordinator edits Site A need from 8 -> 5
            coord.get_by_role("link", name="Allocation").click()
            coord.get_by_text("15 reserved · 8 in transit · 0 delivered · 7 available = 30").wait_for(timeout=10000)
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("5")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 8 to 5.").wait_for(timeout=10000)

            # 3. Verify Coordinator Dispatch "Unacknowledged changes" and "Surplus due back" show Site A (Awaiting acknowledgement)
            coord.get_by_role("link", name="Dispatch").click()
            coord.get_by_role("tab", name="Unacknowledged changes").click()
            coord.locator("tr.v2-queue-row").filter(has_text="Site A").first.locator("button.v2-queue-row-btn").click()
            coord.locator(".v2-detail-col").get_by_text("Awaiting acknowledgement").first.wait_for(timeout=10000)

            coord.get_by_role("tab", name="Surplus due back").click()
            coord.locator("tr.v2-queue-row").filter(has_text="Site A").first.locator("button.v2-queue-row-btn").click()
            coord.locator(".v2-detail-col").get_by_text("Awaiting acknowledgement").first.wait_for(timeout=10000)

            # 4. Capture multilingual-coord-followup-1440.png & multilingual-v1-bn-360.png
            coord.screenshot(path=str(screenshot_dir / "multilingual-coord-followup-1440.png"), full_page=True, mask=[coord.locator(".links-grid")])

            v1.locator(".v2-detail-col").get_by_text("স্বীকৃতির অপেক্ষায়").first.wait_for(timeout=10000)
            deliver_bn = v1.get_by_role("button", name="বিতরণ নিশ্চিত করুন")
            assert deliver_bn.is_disabled()
            comparison = v1.locator(".instruction-comparison")
            assert comparison.locator("strong").all_text_contents() == ["5", "3"]
            comparison.locator("small").filter(has_text="আগে 8").wait_for()
            v1.emulate_media(media="print")
            assert v1.locator(".v2-print-only").is_visible()
            assert v1.locator(".dispatch-panel button:visible").count() == 0
            assert len(v1.pdf(format="A4")) > 1000
            v1.emulate_media(media="screen")
            overflow = v1.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Horizontal overflow detected at 360x780 in Bengali V1 view"
            v1.screenshot(path=str(screenshot_dir / "multilingual-v1-bn-360.png"), full_page=True)

            # 5. V1 clicks Confirm Updated Instruction -> Coordinator Dispatch updates to Acknowledged
            v1.get_by_role("button", name="আপডেট করা নির্দেশনা নিশ্চিত করুন").click()
            v1.get_by_text("নির্দেশনা স্বীকৃত হয়েছে।").first.wait_for(timeout=10000)
            assert not deliver_bn.is_disabled()

            coord.get_by_role("button", name="Refresh tasks").click()
            coord.get_by_role("tab", name="All tasks").click()
            coord.locator("tr.v2-queue-row").filter(has_text="Site A").first.locator("button.v2-queue-row-btn").click()
            coord.locator(".v2-detail-col").get_by_text("Acknowledged (").first.wait_for(timeout=10000)

            # 6. Coordinator edits Site A need again (5 -> 4) -> V1 returns to Awaiting acknowledgement, ACK_INSTRUCTION stays in ledger
            coord.get_by_role("link", name="Allocation").click()
            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("4")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 5 to 4.").wait_for(timeout=10000)

            v1.locator(".v2-detail-col").get_by_text("স্বীকৃতির অপেক্ষায়").first.wait_for(timeout=10000)
            assert v1.get_by_role("button", name="বিতরণ নিশ্চিত করুন").is_disabled()

            # 7. Disconnect V1 offline, Coordinator edits A (4 -> 5), V1 refresh shows offline/stale + disabled actions
            v1_ctx.set_offline(True)
            v1.evaluate("window.dispatchEvent(new Event('offline'))")

            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("5")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 4 to 5.").wait_for(timeout=10000)

            v1.get_by_role("button", name="কাজ রিফ্রেশ করুন").click()
            v1.get_by_text("সর্বশেষ নিশ্চিত নির্দেশনা").first.wait_for(timeout=10000)
            assert v1.get_by_role("button", name="আপডেট করা নির্দেশনা নিশ্চিত করুন").is_disabled()
            assert v1.get_by_role("button", name="বিতরণ নিশ্চিত করুন").is_disabled()

            # Reconnect V1, refresh -> fresh state arrives and ack re-enables
            v1_ctx.set_offline(False)
            v1.evaluate("window.dispatchEvent(new Event('online'))")
            v1.get_by_role("button", name="কাজ রিফ্রেশ করুন").click()
            ack_btn = v1.get_by_role("button", name="আপডেট করা নির্দেশনা নিশ্চিত করুন")
            v1.wait_for_function(
                "() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent?.includes('আপডেট করা নির্দেশনা নিশ্চিত করুন')); return Boolean(b && !b.disabled); }",
                timeout=10000,
            )

            # 8. V1 acknowledges, delivers 5, returns 3 -> round ends at 15 reserved, 0 in transit, 5 delivered, 10 available = 30
            ack_btn.click()
            v1.get_by_text("নির্দেশনা স্বীকৃত হয়েছে।").first.wait_for(timeout=10000)
            deliver_bn.click()
            v1.get_by_role("alertdialog").get_by_role("button", name="বিতরণ নিশ্চিত করুন").click()
            v1.get_by_role("button", name="3টি ফেরত দিন").click()

            coord.get_by_text("15 reserved · 0 in transit · 5 delivered · 10 available = 30").wait_for(timeout=10000)
            legend = coord.locator(".v1-bar-legend")
            for label in ("Site A 0", "Site B 15", "In Transit 0", "Delivered 5", "Available 10"):
                legend.get_by_text(label, exact=True).wait_for()
        finally:
            coord_ctx.close()
            v1_ctx.close()
            browser.close()
