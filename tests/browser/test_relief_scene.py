"""Production builds render the relief scene and retain a lightweight fallback."""
import pytest
from playwright.sync_api import expect, sync_playwright


@pytest.mark.browser
def test_landing_renders_webgl_at_phone_width_with_reduced_motion(production_servers: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(
            viewport={"width": 390, "height": 844}, device_scale_factor=3, reduced_motion="reduce"
        )
        page.goto(production_servers)
        hero = page.locator(".relief-hero-art")
        expect(hero).to_have_attribute("data-rendered", "3d", timeout=15000)
        canvas = hero.locator("canvas")
        expect(canvas).to_be_visible()
        assert canvas.evaluate("(node) => node.width <= Math.ceil(node.clientWidth * 1.5)")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        play = page.get_by_role("button", name="Run the delivery sequence")
        play.click()
        expect(page.locator(".scene-note")).to_have_text("Supplies delivered to the site")
        expect(play).to_be_visible()
        page.get_by_role("link", name="Explore a demo").first.click()
        page.get_by_role("tab", name="Blankets", exact=False).first.click()
        expect(page.get_by_role("button", name="Open Night Round Demo")).to_be_visible()
        browser.close()


@pytest.mark.browser
def test_landing_falls_back_without_fetching_3d_on_unsupported_device(production_servers: str) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 320, "height": 880})
        page.add_init_script("""
            const getContext = HTMLCanvasElement.prototype.getContext;
            HTMLCanvasElement.prototype.getContext = function(type, ...args) {
                return type === 'webgl2' ? null : getContext.call(this, type, ...args);
            };
        """)
        requested = []
        page.on("request", lambda request: requested.append(request.url))
        page.goto(production_servers, wait_until="networkidle")
        hero = page.locator(".relief-hero-art")
        expect(hero).to_have_attribute("data-rendered", "static")
        expect(hero.locator("img")).to_be_visible()
        assert not any("ReliefSceneRenderer-" in url for url in requested)
        page.keyboard.press("Tab")
        expect(page.locator(".skip-link").first).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.locator("#start-heading")).to_be_focused()
        for locale in ("hi", "bn", "mr", "ta", "en"):
            page.locator(".lang-select").select_option(locale)
            expect(page.locator("html")).to_have_attribute("lang", locale)
            page.evaluate("document.fonts.ready")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), locale
        page.get_by_role("link", name="Create a relief round").press("Enter")
        expect(page.locator("#setup-heading")).to_be_focused()
        expect(page.locator("#custom-received")).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        row = page.locator(".site-input-row").first
        assert row.evaluate("(element) => getComputedStyle(element).gridTemplateColumns.split(' ').filter((track) => track !== '0px').length") == 2
        page.set_viewport_size({"width": 1520, "height": 960})
        editor = page.locator(".relief-round-editor")
        layout = page.locator(".setup-custom")
        assert editor.bounding_box()["width"] >= layout.bounding_box()["width"] * 0.95
        assert row.evaluate("(element) => getComputedStyle(element).gridTemplateColumns.split(' ').filter((track) => track !== '0px').length") == 5
        browser.close()
