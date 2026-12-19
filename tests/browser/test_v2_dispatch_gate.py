"""Playwright V2 Dispatch Gate test matching DESIGN.md Phase B."""
from __future__ import annotations

from pathlib import Path
import urllib.request

from playwright.sync_api import sync_playwright
import pytest

@pytest.mark.browser
def test_v2_dispatch_gate_and_screenshots(live_servers: str, tmp_path: Path) -> None:
    base_url = live_servers

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        coord_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        v1_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        v2_ctx = browser.new_context(viewport={"width": 1440, "height": 900})

        coord = coord_ctx.new_page()
        v1 = v1_ctx.new_page()
        v2 = v2_ctx.new_page()

        try:
            # 1. Start design_v1, edit Site A -> 8, preview & approve -> Site A (8), Site B (15)
            coord.goto(base_url, wait_until="domcontentloaded")
            coord.get_by_role("link", name="Explore a demo").first.click()
            coord.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
            coord.get_by_role("button", name="Open Night Round Demo").click()

            coord.get_by_role("button", name="Edit need for Site A").click()
            coord.get_by_label("Confirmed blankets needed").fill("8")
            coord.get_by_role("button", name="Save confirmed need").click()
            coord.get_by_text("Site A’s confirmed need changed from 20 to 8.").wait_for(timeout=10000)

            coord.get_by_role("button", name="Preview allocation").click()
            coord.get_by_role("button", name="Approve proposal").click()
            coord.get_by_role("button", name="Approve allocation").click()
            coord.get_by_text("Allocation approved").first.wait_for(timeout=10000)

            # Extract V1 & V2 links before switching to Dispatch
            v1_url = coord.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
            v2_url = coord.get_by_role("link", name="Open Volunteer B Tab").get_attribute("href")
            assert v1_url and "#roundId=" in v1_url and "&token=" in v1_url
            assert v2_url and "#roundId=" in v2_url and "&token=" in v2_url

            # Click Open dispatch -> Coordinator queue (All tasks, Unclaimed, In transit, Delivered)
            coord.get_by_role("button", name="Open dispatch").click()
            coord.get_by_role("tab", name="All tasks").wait_for(timeout=10000)
            coord.get_by_role("tab", name="Unclaimed").wait_for()
            coord.get_by_role("tab", name="In transit").wait_for()
            coord.get_by_role("tab", name="Delivered").wait_for()
            coord.screenshot(path=str(tmp_path / "v2-queue-1440.png"), full_page=True)

            # 2. Open V1 and V2 contexts -> V1 claims Site B (15), V2 hits stale conflict
            v1_token = v1_url.split("&token=", 1)[1]
            v1_round_id = v1_url.split("#roundId=", 1)[1].split("&", 1)[0]

            v1.goto(v1_url, wait_until="domcontentloaded")
            v2.goto(v2_url, wait_until="domcontentloaded")
            v1.wait_for_function("!window.location.hash", timeout=10000)
            v2.wait_for_function("!window.location.hash", timeout=10000)

            # Verify volunteer has no export controls and receives 403 on /ledger
            assert v1.get_by_role("button", name="Download round summary (JSON)").count() == 0
            assert v1.get_by_role("button", name="Download ledger (CSV)").count() == 0
            req = urllib.request.Request(
                f"{base_url}/v1/rounds/{v1_round_id}/ledger",
                headers={"Authorization": f"Bearer {v1_token}"},
            )
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(req, timeout=5.0)
            assert exc_info.value.code == 403

            v1_row_b = v1.locator("tr.v2-queue-row").filter(has_text="Site B").first.locator("button.v2-queue-row-btn")
            v2_row_b = v2.locator("tr.v2-queue-row").filter(has_text="Site B").first.locator("button.v2-queue-row-btn")
            v1_row_b.wait_for(timeout=15000)
            v2_row_b.wait_for(timeout=10000)
            v1_row_b.click()
            v2_row_b.click()

            v1.get_by_role("button", name="Claim task").click()
            v1.get_by_text("Claimed by you").wait_for(timeout=10000)
            v1.get_by_role("tab", name="My tasks (1)").wait_for()

            v2.get_by_role("button", name="Claim task").click()
            v2.get_by_role("alert").filter(
                has_text="This task has changed. Review the latest assignment."
            ).wait_for(timeout=10000)
            assert v2.get_by_role("button", name="Claim task").count() == 0
            v1.screenshot(path=str(tmp_path / "v2-claimed-1440.png"), full_page=True)

            # 3. Using keyboard, V1 confirms pickup -> In transit
            pickup_btn = v1.get_by_role("button", name="Confirm pickup")
            pickup_btn.focus()
            pickup_btn.press("Enter")
            v1.get_by_role("alertdialog").get_by_text(
                "Have you picked up all 15 blankets for B?"
            ).wait_for(timeout=5000)
            confirm_pickup = v1.get_by_role("alertdialog").get_by_role("button", name="Confirm pickup")
            confirm_pickup.focus()
            confirm_pickup.press("Enter")
            v1.get_by_role("button", name="Confirm delivery").wait_for(timeout=10000)
            v1.screenshot(path=str(tmp_path / "v2-in-transit-1440.png"), full_page=True)
            coord.get_by_role("link", name="Allocation").click()
            legend = coord.locator(".v1-bar-legend")
            for label in ("Site A 8", "Site B 0", "In Transit 15", "Delivered 0", "Available 7"):
                legend.get_by_text(label, exact=True).wait_for(timeout=10000)
            coord.get_by_text("8 reserved · 15 in transit · 0 delivered · 7 available = 30").wait_for()
            assert coord.get_by_role("heading", name="Allocation approved", exact=True).count() == 0

            # 4. Using keyboard, V1 confirms delivery -> Delivered in Completed
            deliver_btn = v1.get_by_role("button", name="Confirm delivery")
            deliver_btn.focus()
            deliver_btn.press("Enter")
            v1.get_by_role("alertdialog").get_by_text(
                "Have you delivered all 15 blankets to B?"
            ).wait_for(timeout=5000)
            confirm_deliver = v1.get_by_role("alertdialog").get_by_role("button", name="Confirm delivery")
            confirm_deliver.focus()
            confirm_deliver.press("Enter")

            v1.get_by_role("tab", name="Completed").click()
            v1.locator("tr.v2-queue-row").filter(has_text="Site B").first.wait_for(timeout=10000)
            v1.screenshot(path=str(tmp_path / "v2-completed-1440.png"), full_page=True)

            # 5. Coordinator sees 8 reserved, 0 in transit, 15 delivered, 7 available = 30
            coord.get_by_role("link", name="Allocation").click()
            coord.get_by_text("8 reserved · 0 in transit · 15 delivered · 7 available = 30").wait_for(timeout=10000)
            for label in ("Site A 8", "Site B 0", "In Transit 0", "Delivered 15", "Available 7"):
                legend.get_by_text(label, exact=True).wait_for()
        finally:
            coord_ctx.close()
            v1_ctx.close()
            v2_ctx.close()
            browser.close()
