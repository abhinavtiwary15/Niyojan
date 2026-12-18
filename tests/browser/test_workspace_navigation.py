"""Same-tab navigation preserves round access and respects volunteer permissions."""
from urllib.parse import parse_qs, urlsplit, urlunsplit

from playwright.sync_api import expect, sync_playwright
import pytest


@pytest.mark.browser
@pytest.mark.parametrize("scenario, start", [
    ("Blankets · Reallocate after a need changes", "Open Night Round Demo"),
    ("Blankets · Prioritize across three sites", "Start Demo (Night Hub · 30 blankets)"),
    ("Hygiene kits · Allocate in whole packs", "Open Hygiene Kits Demo"),
    ("Custom Round", "Start Custom Round"),
])
def test_round_setup_history_and_resume(live_servers: str, scenario: str, start: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.goto(live_servers)
        page.get_by_role("tab", name=scenario).click()
        page.get_by_role("button", name=start).click()
        expect(page.get_by_role("link", name="Allocation")).to_be_visible()
        round_id = page.evaluate("new URL(location.href).searchParams.get('roundId')")
        assert round_id
        page.get_by_role("link", name="Dispatch").click()
        expect(page.get_by_role("heading", name="Dispatch", exact=True)).to_be_visible()
        page.go_back()
        expect(page.get_by_role("link", name="Allocation")).to_have_attribute("aria-current", "page")
        page.go_forward()
        expect(page.get_by_role("link", name="Dispatch")).to_have_attribute("aria-current", "page")
        page.get_by_role("button", name="Back to round setup").click()
        expect(page.get_by_role("heading", name="Coordinate relief supplies")).to_be_visible()
        page.get_by_role("button", name="Resume round", exact=False).click()
        assert page.evaluate("new URL(location.href).searchParams.get('roundId')") == round_id
        expect(page.get_by_role("link", name="Dispatch")).to_have_attribute("aria-current", "page")
        browser.close()


@pytest.mark.browser
def test_volunteer_direct_link_back_stays_volunteer(live_servers: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        coordinator = browser.new_page()
        coordinator.goto(live_servers)
        coordinator.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
        coordinator.get_by_role("button", name="Open Night Round Demo").click()
        url = coordinator.get_by_role("link", name="Open V1 Tab").get_attribute("href")
        assert url
        volunteer = browser.new_page(viewport={"width": 375, "height": 780})
        volunteer.goto(url)
        volunteer.get_by_role("button", name="Site A", exact=True).click()
        volunteer.get_by_role("button", name="Back to assignments").click()
        expect(volunteer.get_by_role("button", name="Claim task")).to_have_count(0)
        volunteer.go_back()
        expect(volunteer.get_by_role("button", name="Claim task")).to_be_visible()
        volunteer.get_by_role("button", name="Back to round setup").click()
        volunteer.get_by_role("button", name="Resume round", exact=False).click()
        expect(volunteer.get_by_text("Volunteer V1", exact=True)).to_be_visible()
        expect(volunteer.get_by_role("link", name="Allocation")).to_have_count(0)
        expect(volunteer.get_by_role("link", name="Ledger")).to_have_count(0)
        assert not volunteer.evaluate("Boolean(location.hash)")
        browser.close()

@pytest.mark.browser
def test_volunteer_tabs_open_from_round_created_after_returning_home(live_servers: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        coordinator = browser.new_page()
        coordinator.goto(live_servers)
        coordinator.get_by_role("button", name="Start Custom Round").click()
        coordinator.get_by_role("button", name="Back to round setup").click()
        coordinator.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
        coordinator.get_by_role("button", name="Open Night Round Demo").click()

        for actor in ("V1", "V2"):
            link = coordinator.get_by_role("link", name=f"Open {actor} Tab")
            with coordinator.expect_popup() as new_tab:
                link.click()
            volunteer = new_tab.value
            expect(volunteer.get_by_text(f"Volunteer {actor}", exact=True)).to_be_visible()
            expect(volunteer.get_by_role("heading", name="Dispatch", exact=True)).to_be_visible()
            expect(volunteer.get_by_role("link", name="Allocation")).to_have_count(0)
            assert not volunteer.evaluate("Boolean(location.hash)")
            volunteer.close()

        # Simulate a URL copied before the fix, without printing its credential.
        link = coordinator.get_by_role("link", name="Open V1 Tab").get_attribute("href")
        assert link
        parts = urlsplit(link)
        assert not parse_qs(parts.query).keys() & {"screen", "view", "tab", "task"}
        old_invite = urlunsplit(parts._replace(query="screen=home&view=dispatch&tab=completed"))
        volunteer = browser.new_page()
        volunteer.goto(old_invite)
        expect(volunteer.get_by_text("Volunteer V1", exact=True)).to_be_visible()
        expect(volunteer.get_by_role("tab", name="Available")).to_have_attribute("aria-selected", "true")
        assert not volunteer.evaluate("Boolean(location.hash)")
        browser.close()
