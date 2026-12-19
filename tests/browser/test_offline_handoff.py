"""A production build can reopen a saved volunteer assignment without a network."""
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright
import pytest


@pytest.mark.browser
@pytest.mark.parametrize(
    "native_name, code, offline_heading, unit, font, ack, confirm, revised",
    [
        (
            "मराठी", "mr", "ऑफलाइन कामाच्या सूचना", "कांबळी", "Niyojan Devanagari",
            "नवीन सूचनेची पुष्टी करा", "वितरणाची पुष्टी करा", "स्थळ A येथे 5 पोहोचवा",
        ),
        (
            "தமிழ்", "ta", "இணைப்பில்லா பணியின் வழிமுறை", "போர்வைகள்", "Niyojan Tamil",
            "புதுப்பித்த வழிமுறையை உறுதிசெய்யவும்", "வழங்கியதை உறுதிசெய்யவும்", "இடம் Aக்கு 5 வழங்கவும்",
        ),
    ],
    ids=["marathi", "tamil"],
)
def test_saved_handoff_reopens_and_refreshes_after_reconnect(
    production_servers: str, native_name: str, code: str, offline_heading: str, unit: str,
    font: str, ack: str, confirm: str, revised: str,
) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        coordinator = browser.new_page()
        volunteer_context = browser.new_context(viewport={"width": 360, "height": 780})
        try:
            coordinator.goto(production_servers)
            coordinator.get_by_role("link", name="Explore a demo").first.click()
            coordinator.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
            coordinator.get_by_role("button", name="Open Night Round Demo").click()

            def edit_need(count: int) -> None:
                coordinator.get_by_role("button", name="Edit need for Site A").click()
                coordinator.get_by_label("Confirmed blankets needed").fill(str(count))
                coordinator.get_by_role("button", name="Save confirmed need").click()
                coordinator.get_by_text(f"to {count}.", exact=False).first.wait_for()

            edit_need(8)
            coordinator.get_by_role("button", name="Preview allocation").click()
            coordinator.get_by_role("button", name="Approve proposal").click()
            coordinator.get_by_role("button", name="Approve allocation").click()
            coordinator.get_by_role("heading", name="Allocation approved").wait_for()
            invite = coordinator.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
            other_invite = coordinator.get_by_role("link", name="Open Volunteer B Tab").get_attribute("href")
            assert invite and other_invite

            volunteer = volunteer_context.new_page()
            volunteer.goto(invite)
            volunteer.on("dialog", lambda dialog: dialog.accept() if dialog.type == "beforeunload" else dialog.dismiss())
            volunteer.get_by_role("button", name="Site A", exact=True).click()
            volunteer.get_by_role("button", name="Claim task").click()
            volunteer.get_by_role("button", name="Confirm pickup").click()
            volunteer.get_by_role("alertdialog").get_by_role("button", name="Confirm pickup").click()
            expect(volunteer.get_by_role("button", name="Confirm delivery")).to_be_enabled()
            volunteer.get_by_role("button", name="Save handoff for offline use").click()
            expect(volunteer.get_by_text("Saved on this device.", exact=False)).to_be_visible()
            assert volunteer.evaluate("Boolean(navigator.serviceWorker.controller)")
            data = volunteer.evaluate("localStorage.getItem('niyojan.volunteer.handoff.v1')")
            raw_token = parse_qs(urlsplit(invite).fragment)["token"][0]
            assert data and raw_token not in data
            volunteer.close()

            volunteer_context.set_offline(True)
            volunteer = volunteer_context.new_page()
            response = volunteer.goto(invite, wait_until="domcontentloaded")
            assert response and response.from_service_worker
            expect(volunteer.get_by_role("heading", name="Offline handoff")).to_be_visible()
            expect(volunteer.locator(".offline-handoff-quantities").get_by_text("8 blankets")).to_be_visible()
            expect(volunteer.get_by_role("button", name="Confirm delivery")).to_have_count(0)
            assert volunteer.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            volunteer.locator(".lang-select").select_option("bn")
            expect(volunteer.get_by_role("heading", name="অফলাইন কাজের নির্দেশনা")).to_be_visible()
            volunteer.locator(".lang-select").select_option("hi")
            expect(volunteer.get_by_role("heading", name="ऑफ़लाइन कार्य निर्देश")).to_be_visible()
            volunteer.locator(".lang-select").select_option("en")
            unrelated = volunteer_context.new_page()
            unrelated.goto(other_invite, wait_until="domcontentloaded")
            expect(unrelated.get_by_role("heading", name="No saved handoff for this link")).to_be_visible()
            unrelated.close()

            # Switch for the first time after disconnecting, with fonts served from the offline cache.
            volunteer.locator(".lang-select").select_option(code)
            expect(volunteer.locator("html")).to_have_attribute("lang", code)
            expect(volunteer.get_by_role("heading", name=offline_heading)).to_be_visible()
            assert volunteer.evaluate(
                """async ([family, sample]) => {
                    const faces = await document.fonts.load('600 16px "' + family + '"', sample);
                    return faces.length > 0 && faces.every(face => face.status === 'loaded');
                }""",
                [font, native_name],
            )
            assert volunteer.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            for width in (320, 375, 390, 768, 1280, 360):
                volunteer.set_viewport_size({"width": width, "height": 780})
                assert volunteer.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), (code, width)
            coordinator.bring_to_front()
            expect(coordinator.get_by_text(
                "15 reserved · 8 in transit · 0 delivered · 7 available = 30"
            )).to_be_visible(timeout=10000)
            edit_need(5)
            expect(volunteer.locator(".offline-handoff-quantities").get_by_text(f"8 {unit}")).to_be_visible()
            volunteer.bring_to_front()
            volunteer_context.set_offline(False)
            expect(volunteer.get_by_role("button", name=ack)).to_be_enabled(timeout=15000)
            expect(volunteer.locator(".v2-detail-col").get_by_text(revised, exact=False).first).to_be_visible()
            expect(volunteer.get_by_role("button", name=confirm)).to_be_disabled()
            volunteer.wait_for_function(
                """() => JSON.parse(localStorage.getItem('niyojan.volunteer.handoff.v1'))?.toDeliver === 5"""
            )
            volunteer.close()

            volunteer_context.set_offline(True)
            volunteer = volunteer_context.new_page()
            volunteer.goto(invite, wait_until="domcontentloaded")
            expect(volunteer.get_by_role("heading", name=offline_heading)).to_be_visible()
            warning = "इंटरनेट जोडणी नाही" if code == "mr" else "இணைப்பில்லை"
            expect(volunteer.get_by_role("status")).to_contain_text(warning)
            metadata = volunteer.locator(".offline-handoff-card .muted").filter(has_text="IST")
            version = volunteer.evaluate("JSON.parse(localStorage.getItem('niyojan.volunteer.handoff.v1')).version")
            expect(metadata).to_contain_text(f"v{version} ·")
            expect(volunteer.get_by_role("button", name=confirm)).to_have_count(0)
            amounts = volunteer.locator(".offline-handoff-quantities")
            expect(amounts.get_by_text(f"5 {unit}")).to_be_visible()
            expect(amounts.get_by_text(f"3 {unit}")).to_be_visible()
            volunteer_context.set_offline(False)
            volunteer.get_by_role("button", name=ack).click(timeout=15000)
            expect(volunteer.get_by_role("button", name=confirm)).to_be_enabled()
            coordinator.bring_to_front()
            coordinator.get_by_role("link", name="Dispatch").click()
            coordinator.get_by_role("tab", name="All tasks").click()
            coordinator.get_by_role("button", name="Site A", exact=True).click()
            expect(coordinator.locator(".v2-detail-col")).to_contain_text("Acknowledged (", timeout=15000)
            volunteer.close()
            volunteer_context.set_offline(True)
            volunteer = volunteer_context.new_page()
            volunteer.goto(invite, wait_until="domcontentloaded")
            expect(volunteer.get_by_role("heading", name=offline_heading)).to_be_visible()
            volunteer.locator(".lang-select").select_option("en")
            volunteer.get_by_role("button", name="Remove saved handoff").click()
            expect(volunteer.get_by_role("heading", name="No saved handoff for this link")).to_be_visible()
        finally:
            volunteer_context.close()
            browser.close()
