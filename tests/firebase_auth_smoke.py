"""Browser checks for three providers against the Firebase Auth Emulator.

Start a demo-niyojan Auth Emulator on 127.0.0.1:9099, then start Vite on port 4197
with VITE_FIREBASE_PROJECT_ID=demo-niyojan, VITE_FIREBASE_API_KEY=fake-api-key,
VITE_FIREBASE_AUTH_DOMAIN=demo-niyojan.firebaseapp.com and
VITE_FIREBASE_AUTH_EMULATOR=true. Run this script with Playwright installed.
Only the workspace API response is stubbed. Firebase handles the auth flows.
"""

from urllib.request import urlopen
from uuid import uuid4
import json
import time
from playwright.sync_api import expect, sync_playwright

origin = "http://127.0.0.1:4197"
emulator = "http://127.0.0.1:9099"
suffix = uuid4().hex[:8]

def action_link(email, request_type):
    for _ in range(30):
        with urlopen(f"{emulator}/emulator/v1/projects/demo-niyojan/oobCodes") as response:
            for item in reversed(json.load(response)["oobCodes"]):
                if item["email"] == email and item["requestType"] == request_type:
                    return item["oobLink"]
        time.sleep(.2)
    raise AssertionError(f"No {request_type} link found")

def session(browser):
    context = browser.new_context()
    context.route("https://unpkg.com/**", lambda route: route.abort())
    context.route("https://fonts.googleapis.com/**", lambda route: route.abort())
    authorizations = []
    def workspace_api(route):
        auth = route.request.headers.get("authorization", "")
        assert auth.startswith("Bearer ")
        authorizations.append(True)
        route.fulfill(json={"workspaces":[]})
    context.route("**/v1/org/workspaces", workspace_api)
    page = context.new_page()
    page.goto(origin)
    page.get_by_role("button", name="Open Workspace").click()
    expect(page.get_by_role("heading", name="Sign in to Organization Workspace")).to_be_visible()
    return context, page, authorizations

def signed_in(page, email, requests):
    expect(page.get_by_text(email, exact=False).first).to_be_visible()
    expect(page.get_by_role("heading", name="Your Organizations")).to_be_visible()
    assert requests

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    context, page, observed = session(browser)
    email = f"password-{suffix}@example.test"
    page.get_by_role("button", name="Create account").click()
    form = page.locator(".org-auth-form")
    form.get_by_label("Email").fill(email)
    form.get_by_label("Password").fill("test-password-937")
    form.get_by_role("button", name="Create account").click()
    expect(page.get_by_role("heading", name="Verify your email")).to_be_visible()
    assert not observed, "Unverified user reached workspace API"
    verify = context.new_page()
    verify.goto(action_link(email,"VERIFY_EMAIL"))
    verify.close()
    page.get_by_role("button", name="Check verification").click()
    signed_in(page, email, observed)
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="Sign in with a password").click()
    form.get_by_label("Email").fill(email)
    form.get_by_label("Password").fill("wrong-password")
    form.get_by_role("button", name="Sign in with a password").click()
    expect(page.get_by_role("alert")).to_contain_text("Unable to complete")
    form.get_by_label("Password").fill("test-password-937")
    form.get_by_role("button", name="Sign in with a password").click()
    signed_in(page, email, observed)
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="Sign in with a password").click()
    form.get_by_label("Email").fill(email)
    form.get_by_role("button", name="Reset password").click()
    action_link(email,"PASSWORD_RESET")
    context.close()
    print("Password: registration, verification gate, invalid password, sign-in, reset email passed", flush=True)

    context, page, observed = session(browser)
    email = f"link-{suffix}@example.test"
    page.get_by_role("button", name="Sign in with an email link").click()
    page.locator("#org-email-input").fill(email)
    page.get_by_role("button", name="Send sign-in link").click()
    expect(page.get_by_text("Sign-in link sent to", exact=False)).to_be_visible()
    page.goto(action_link(email,"EMAIL_SIGNIN"))
    signed_in(page, email, observed)
    assert "oobCode" not in page.url
    context.close()
    print("Email link: request, callback, authenticated workspace, URL cleanup passed", flush=True)

    context, page, observed = session(browser)
    email = f"google-{suffix}@example.test"
    with page.expect_popup() as opened:
        page.get_by_role("button", name="Continue with Google").click()
    popup = opened.value
    popup.wait_for_load_state("load")
    popup.get_by_role("button", name="Add new account").click()
    popup.locator("#email-input").fill(email)
    popup.locator("#display-name-input").fill("Demo Volunteer")
    popup.locator("#sign-in").click()
    signed_in(page, email, observed)
    page.reload()
    signed_in(page, email, observed)
    print("Google: OAuth popup, authenticated workspace, and reload passed", flush=True)
    browser.close()
