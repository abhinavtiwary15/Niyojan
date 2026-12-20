"""Route history and capability boundaries from the public page to dispatch."""
from urllib.parse import parse_qs, urlsplit, urlunsplit

import pytest
from playwright.sync_api import expect, sync_playwright


def route(page, key):
    return parse_qs(urlsplit(page.url).query).get(key, [None])[0]


def start_demo(page, base_url):
    page.goto(base_url)
    page.get_by_role("link", name="Explore a demo").first.click()
    page.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
    expect(page.get_by_role("heading", name="Review scenario")).to_be_visible()
    page.get_by_role("button", name="Open Night Round Demo").click()
    expect(page.get_by_role("link", name="Allocation", exact=True)).to_be_visible()


def back(page):
    page.get_by_role("button", name="Back", exact=True).click()


def current(page, name):
    expect(page.get_by_role("link", name=name, exact=True)).to_have_attribute("aria-current", "page")


@pytest.mark.browser
def test_repeated_back_from_ledger_to_public_page(production_servers):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        start_demo(page, production_servers)
        round_id = route(page, "roundId")
        page.get_by_role("link", name="Dispatch", exact=True).click()
        page.get_by_role("link", name="Ledger", exact=True).click()
        current(page, "Ledger")
        back(page)
        current(page, "Dispatch")
        back(page)
        current(page, "Allocation")
        assert route(page, "roundId") == round_id
        back(page)
        expect(page.get_by_role("heading", name="Review scenario")).to_be_visible()
        back(page)
        expect(page.get_by_role("button", name="Sample scenarios")).to_have_attribute("aria-pressed", "true")
        back(page)
        expect(page.get_by_role("heading", name="Coordinate relief. Account for every resource.")).to_be_visible()
        expect(page.locator("#custom-received")).to_have_count(0)
        for _ in range(5):
            page.go_forward()
        current(page, "Ledger")
        assert route(page, "roundId") == round_id
        with page.expect_popup() as popup:
            page.get_by_role("link", name="Open Volunteer A Tab").click()
        volunteer = popup.value
        expect(volunteer.get_by_text("Volunteer A", exact=True)).to_be_visible()
        expect(volunteer.get_by_role("link", name="Ledger", exact=True)).to_have_count(0)
        current(page, "Ledger")
        browser.close()


@pytest.mark.browser
def test_reported_edit_approve_dispatch_and_claim_history(production_servers):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        start_demo(page, production_servers)
        round_id = route(page, "roundId")
        page.get_by_role("button", name="Edit need for Site A").click()
        assert route(page, "site") == "A"
        page.get_by_label("Confirmed blankets needed").fill("8")
        page.get_by_role("button", name="Save confirmed need").click()
        expect(page.get_by_text("Site A’s confirmed need changed from 20 to 8.")).to_be_visible()
        page.get_by_role("button", name="Preview Allocation", exact=True).click()
        page.get_by_role("button", name="Approve proposal", exact=True).click()
        page.get_by_role("button", name="Approve allocation", exact=True).click()
        page.get_by_role("button", name="Open dispatch", exact=True).click()
        current(page, "Dispatch")
        page.get_by_role("link", name="Allocation", exact=True).click()
        page.get_by_role("button", name="Open dispatch", exact=True).click()
        page.get_by_role("button", name="Site A", exact=True).click()
        selected = route(page, "task")
        assert selected

        with page.expect_popup() as popup:
            page.get_by_role("link", name="Open Volunteer A Tab").click()
        volunteer = popup.value
        expect(volunteer.get_by_text("Volunteer A", exact=True)).to_be_visible()
        volunteer.get_by_role("button", name="Site A", exact=True).click()
        volunteer.get_by_role("button", name="Claim task", exact=True).click()
        expect(volunteer.get_by_role("tab", name="My tasks (1)")).to_have_attribute("aria-selected", "true")
        back(volunteer)
        expect(volunteer.get_by_role("tab", name="Available")).to_have_attribute("aria-selected", "true")
        assert route(volunteer, "task") == selected
        back(volunteer)
        expect(volunteer.get_by_role("button", name="Back", exact=True)).to_be_disabled()
        expect(volunteer.get_by_role("link", name="Allocation", exact=True)).to_have_count(0)
        volunteer.go_forward()
        volunteer.go_forward()
        expect(volunteer.get_by_role("tab", name="My tasks (1)")).to_have_attribute("aria-selected", "true")
        expect(volunteer.get_by_role("button", name="Confirm pickup")).to_be_visible()

        # The invitation opened in a separate tab. The coordinator's task history stays here.
        assert route(page, "task") == selected
        back(page)
        current(page, "Dispatch")
        assert route(page, "task") is None
        back(page)
        current(page, "Allocation")
        back(page)
        current(page, "Dispatch")
        assert route(page, "roundId") == round_id
        page.get_by_role("link", name="Ledger", exact=True).click()
        current(page, "Ledger")
        back(page)
        current(page, "Dispatch")
        browser.close()


@pytest.mark.browser
def test_home_preserves_round_and_reload_requires_invitation(production_servers):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        start_demo(page, production_servers)
        before = route(page, "roundId")
        invite_url = page.get_by_role("link", name="Open Volunteer A Tab").get_attribute("href")
        assert invite_url
        page.get_by_role("link", name="Niyojan", exact=True).click()
        expect(page.get_by_role("link", name="Create a relief round")).to_be_visible()
        page.get_by_role("link", name="Create a relief round").click()
        page.get_by_role("button", name="Resume round", exact=False).click()
        assert route(page, "roundId") == before
        page.on("dialog", lambda dialog: dialog.accept())
        page.reload()
        expect(page.get_by_role("link", name="Create a relief round")).to_be_visible()
        expect(page.get_by_role("button", name="Resume round", exact=False)).to_have_count(0)

        parts = urlsplit(invite_url)
        legacy = urlunsplit(parts._replace(query="screen=home&view=dispatch&tab=completed"))
        volunteer = browser.new_page()
        volunteer.goto(legacy)
        expect(volunteer.get_by_text("Volunteer A", exact=True)).to_be_visible()
        expect(volunteer.get_by_role("tab", name="Available")).to_have_attribute("aria-selected", "true")
        expect(volunteer.get_by_role("button", name="Back", exact=True)).to_be_disabled()
        assert not urlsplit(volunteer.url).fragment
        volunteer.on("dialog", lambda dialog: dialog.accept())
        volunteer.reload()
        expect(volunteer.get_by_role("link", name="Create a relief round")).to_be_visible()
        volunteer.goto(invite_url)
        expect(volunteer.get_by_text("Volunteer A", exact=True)).to_be_visible()
        browser.close()


@pytest.mark.browser
def test_new_round_and_fresh_demo_have_separate_stock_and_history(production_servers):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        start_demo(page, production_servers)
        initial = route(page, "roundId")
        page.get_by_role("button", name="Edit need for Site A").click()
        page.get_by_label("Confirmed blankets needed").fill("8")
        page.get_by_role("button", name="Save confirmed need").click()
        expect(page.get_by_text("Site A’s confirmed need changed from 20 to 8.")).to_be_visible()
        page.get_by_role("button", name="Fresh demo", exact=True).click()
        page.get_by_role("button", name="Confirm Fresh Round").click()
        page.wait_for_function("(old) => new URL(location.href).searchParams.get('roundId') !== old", arg=initial)
        fresh = route(page, "roundId")
        expect(page.get_by_text("30 of 30 accounted for", exact=False)).to_be_visible()
        back(page)
        assert route(page, "roundId") == initial
        expect(page.get_by_role("row").filter(has_text="Site A").get_by_text("8", exact=True)).to_be_visible()
        page.go_forward()
        assert route(page, "roundId") == fresh
        page.get_by_role("button", name="New round", exact=True).click()
        page.locator("#custom-resource").select_option("hygiene_kits")
        page.locator("#custom-received").fill("40")
        page.get_by_role("button", name="Start Custom Round").click()
        expect(page.locator(".v3-resource-select")).to_have_value("hygiene_kits")
        kits = route(page, "roundId")
        assert kits not in (initial, fresh)
        back(page)
        expect(page.locator("#custom-received")).to_have_value("40")
        back(page)
        expect(page.locator(".v3-resource-select")).to_have_value("blankets")
        assert route(page, "roundId") == fresh
        page.go_forward()
        page.go_forward()
        expect(page.locator(".v3-resource-select")).to_have_value("hygiene_kits")
        assert route(page, "roundId") == kits
        browser.close()


@pytest.mark.browser
def test_round_creation_recovers_after_api_failure(production_servers):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(production_servers)
        page.get_by_role("link", name="Explore a demo").first.click()
        page.get_by_role("tab", name="Blankets · Reallocate after a need changes").click()
        expect(page.get_by_role("heading", name="Review scenario")).to_be_visible()

        def temporary_failure(request_route):
            request_route.fulfill(
                status=503,
                json={"code": "INTERNAL", "message": "Temporary failure", "requestId": "test"},
            )

        page.route("**/v1/rounds", temporary_failure, times=1)
        page.get_by_role("button", name="Open Night Round Demo").click()
        expect(page.get_by_role("alert")).to_be_visible()
        expect(page.get_by_role("heading", name="Review scenario")).to_be_visible()

        page.get_by_role("button", name="Retry Create Round").click()
        expect(page.get_by_role("link", name="Allocation", exact=True)).to_be_visible()
        assert route(page, "roundId")
        browser.close()
