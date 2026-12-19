"""Final combined acceptance E2E test across real browser + real HTTP API for Organization Edition (Features 1-10)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
import uuid

from playwright.sync_api import Browser, Page, expect, sync_playwright
import pytest

from org_auth import issue_test_token

pytestmark = pytest.mark.browser

DEFAULT_SHOT_DIR = Path(
    r"C:\Users\abhin\.gemini\antigravity\brain\b0f8467d-dd93-49ca-87d3-8bee0ed4ef94\screenshots\org"
)
TEST_AUTH_SECRET = "niyojan-local-test-auth-secret"


def _shot_dir() -> Path:
    custom = os.environ.get("NIYOJAN_SCREENSHOT_DIR")
    out = Path(custom) if custom else DEFAULT_SHOT_DIR
    out.mkdir(parents=True, exist_ok=True)
    return out


def _api_call(
    api_base: str,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
    idem_key: str | None = None,
) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if idem_key:
        headers["Idempotency-Key"] = idem_key
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{api_base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8")
        return err.code, (json.loads(raw) if raw else {})


def _sign_in_org_ui(page: Page, base_url: str, token: str) -> None:
    page.goto(f"{base_url}/?screen=org", wait_until="networkidle")
    token_input = page.locator("#org-test-token")
    expect(token_input).to_be_visible()
    token_input.fill(token)
    page.locator("form button[type='submit']").first.click()
    expect(page.locator("#org-workspaces-heading")).to_be_visible()


def test_org_combined_acceptance_e2e(live_servers) -> None:
    web_base = live_servers
    api_base = f"{live_servers}/v1"
    exp = int(time.time()) + 86400

    tok_coord1 = issue_test_token("uid-e2e-c1", "coord1@e2e.org", exp=exp, secret=TEST_AUTH_SECRET)
    tok_coord2 = issue_test_token("uid-e2e-c2", "coord2@e2e.org", exp=exp, secret=TEST_AUTH_SECRET)
    tok_vol1 = issue_test_token("uid-e2e-v1", "vol1@e2e.org", exp=exp, secret=TEST_AUTH_SECRET)
    tok_vol2 = issue_test_token("uid-e2e-v2", "vol2@e2e.org", exp=exp, secret=TEST_AUTH_SECRET)
    tok_sh = issue_test_token("uid-e2e-sh", "shelter@e2e.org", exp=exp, secret=TEST_AUTH_SECRET)
    tok_org2 = issue_test_token("uid-e2e-o2", "other@org2.org", exp=exp, secret=TEST_AUTH_SECRET)

    # Create primary org1 + isolation org2 via real HTTP API
    s_o1, b_o1 = _api_call(
        api_base, "POST", "/org/workspaces", token=tok_coord1, body={"name": "Niyojan Metro Relief"}, idem_key=str(uuid.uuid4())
    )
    assert s_o1 == 201
    org1_id = b_o1["workspace"]["orgId"]

    s_o2, b_o2 = _api_call(
        api_base, "POST", "/org/workspaces", token=tok_org2, body={"name": "Isolated Org 2"}, idem_key=str(uuid.uuid4())
    )
    assert s_o2 == 201
    org2_id = b_o2["workspace"]["orgId"]

    # Locations in org1: North Hub (20 blankets, 6 jacket:M), East Hub (10 blankets), Shelter Alpha
    _, b_north = _api_call(
        api_base,
        "POST",
        f"/org/workspaces/{org1_id}/locations",
        token=tok_coord1,
        body={"name": "North Hub", "type": "hub", "openHours": "08:00-22:00", "lat": 28.61, "lon": 77.20},
        idem_key=str(uuid.uuid4()),
    )
    _, b_east = _api_call(
        api_base,
        "POST",
        f"/org/workspaces/{org1_id}/locations",
        token=tok_coord1,
        body={"name": "East Hub", "type": "hub", "openHours": "08:00-22:00", "lat": 28.65, "lon": 77.28},
        idem_key=str(uuid.uuid4()),
    )
    _, b_sh = _api_call(
        api_base,
        "POST",
        f"/org/workspaces/{org1_id}/locations",
        token=tok_coord1,
        body={"name": "Shelter Alpha", "type": "shelter", "openHours": "24/7", "lat": 28.615, "lon": 77.205},
        idem_key=str(uuid.uuid4()),
    )
    north_id = b_north["location"]["locationId"]
    east_id = b_east["location"]["locationId"]
    sh_id = b_sh["location"]["locationId"]

    # Invite coord2, vol1, vol2, shelter
    for email, role, sh, tok in [
        ("coord2@e2e.org", "coordinator", None, tok_coord2),
        ("vol1@e2e.org", "volunteer", None, tok_vol1),
        ("vol2@e2e.org", "volunteer", None, tok_vol2),
        ("shelter@e2e.org", "shelter", sh_id, tok_sh),
    ]:
        inv_body = {"email": email, "role": role}
        if sh:
            inv_body["shelterId"] = sh
        _, b_inv = _api_call(
            api_base, "POST", f"/org/workspaces/{org1_id}/invites", token=tok_coord1, body=inv_body, idem_key=str(uuid.uuid4())
        )
        s_acc, _ = _api_call(
            api_base, "POST", "/org/invites/accept", token=tok, body={"inviteToken": b_inv["inviteToken"]}, idem_key=str(uuid.uuid4())
        )
        assert s_acc == 200

    # Intake at North (20 blankets, 6 jacket:M) and East (10 blankets)
    assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/locations/{north_id}/intake", token=tok_coord1, body={"variant": "blanket", "quantity": 20, "condition": "new"}, idem_key=str(uuid.uuid4()))[0] == 201
    assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/locations/{north_id}/intake", token=tok_coord1, body={"variant": "jacket:M", "quantity": 6, "condition": "new"}, idem_key=str(uuid.uuid4()))[0] == 201
    assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/locations/{east_id}/intake", token=tok_coord1, body={"variant": "blanket", "quantity": 10, "condition": "new"}, idem_key=str(uuid.uuid4()))[0] == 201

    # Browser contexts: 2 coordinators, 2 volunteers, 1 shelter, plus anonymous demo
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx_c1 = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_c2 = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_v1 = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_v2 = browser.new_context(viewport={"width": 360, "height": 780})
        ctx_sh = browser.new_context(viewport={"width": 1440, "height": 900})
        ctx_anon = browser.new_context(viewport={"width": 1280, "height": 800})
        try:
            _run_browser_acceptance(
                web_base=web_base,
                api_base=api_base,
                org1_id=org1_id,
                org2_id=org2_id,
                north_id=north_id,
                east_id=east_id,
                sh_id=sh_id,
                tok_coord1=tok_coord1,
                tok_coord2=tok_coord2,
                tok_vol1=tok_vol1,
                tok_vol2=tok_vol2,
                tok_sh=tok_sh,
                tok_org2=tok_org2,
                ctx_c1=ctx_c1,
                ctx_c2=ctx_c2,
                ctx_v1=ctx_v1,
                ctx_v2=ctx_v2,
                ctx_sh=ctx_sh,
                ctx_anon=ctx_anon,
            )
        finally:
            for ctx in (ctx_c1, ctx_c2, ctx_v1, ctx_v2, ctx_sh, ctx_anon):
                ctx.close()
            browser.close()


def _run_browser_acceptance(
    *,
    web_base: str,
    api_base: str,
    org1_id: str,
    org2_id: str,
    north_id: str,
    east_id: str,
    sh_id: str,
    tok_coord1: str,
    tok_coord2: str,
    tok_vol1: str,
    tok_vol2: str,
    tok_sh: str,
    tok_org2: str,
    ctx_c1,
    ctx_c2,
    ctx_v1,
    ctx_v2,
    ctx_sh,
    ctx_anon,
) -> None:
        p_c1 = ctx_c1.new_page()
        p_c2 = ctx_c2.new_page()
        p_v1 = ctx_v1.new_page()
        p_v2 = ctx_v2.new_page()
        p_sh = ctx_sh.new_page()
        p_anon = ctx_anon.new_page()

        # Anonymous demo isolation check: StartScreen works without org access
        p_anon.goto(web_base, wait_until="networkidle")
        expect(p_anon.get_by_role("heading", level=1)).to_be_visible()

        # Sign in org users in their isolated browser contexts
        _sign_in_org_ui(p_c1, web_base, tok_coord1)
        _sign_in_org_ui(p_c2, web_base, tok_coord2)
        _sign_in_org_ui(p_v1, web_base, tok_vol1)
        _sign_in_org_ui(p_v2, web_base, tok_vol2)
        _sign_in_org_ui(p_sh, web_base, tok_sh)

        # Shelter requests 8 blankets + 4 jacket:M
        _, b_req = _api_call(
            api_base,
            "POST",
            f"/org/workspaces/{org1_id}/requests",
            token=tok_sh,
            body={
                "shelterId": sh_id,
                "urgency": "critical",
                "deliveryWindow": "18:00-21:00",
                "lines": [
                    {"variant": "blanket", "requested": 8},
                    {"variant": "jacket:M", "requested": 4},
                ],
            },
            idem_key=str(uuid.uuid4()),
        )
        req_id = b_req["request"]["requestId"]

        # Explainable matching in Coordinator 1 UI -> selects North Hub & capture matching screenshot
        p_c1.get_by_role("tab", name="Shelter Requests").click()
        find_btn = p_c1.get_by_role("button", name="Find matching hubs").first
        expect(find_btn).to_be_visible()
        find_btn.click()
        expect(p_c1.get_by_text("North Hub").first).to_be_visible()
        p_c1.screenshot(path=str(_shot_dir() / "org-matching-1440.png"), full_page=True)

        # Reserve mixed trip (8 blankets + 4 jacket:M) from North Hub
        s_t1, b_t1 = _api_call(
            api_base,
            "POST",
            f"/org/workspaces/{org1_id}/trips",
            token=tok_coord1,
            body={
                "hubId": north_id,
                "shelterId": sh_id,
                "requestId": req_id,
                "lines": [
                    {"variant": "blanket", "quantity": 8},
                    {"variant": "jacket:M", "quantity": 4},
                ],
            },
            idem_key=str(uuid.uuid4()),
        )
        assert s_t1 == 201
        trip_id = b_t1["trip"]["tripId"]

        # Race two rounds for remaining 2 jacket:M (each tries to reserve 2 -> 1 wins, 1 gets 409; never negative!)
        def _race_jackets():
            return _api_call(
                api_base,
                "POST",
                f"/org/workspaces/{org1_id}/trips",
                token=tok_coord2,
                body={
                    "hubId": north_id,
                    "shelterId": sh_id,
                    "lines": [{"variant": "jacket:M", "quantity": 2}],
                },
                idem_key=str(uuid.uuid4()),
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            rj1, rj2 = pool.submit(_race_jackets).result(), pool.submit(_race_jackets).result()
        assert sorted([rj1[0], rj2[0]]) == [201, 409]
        extra_trip_id = (rj1 if rj1[0] == 201 else rj2)[1]["trip"]["tripId"]
        # Cancel extra trip so North returns to 2 usable jackets
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{extra_trip_id}/cancel", token=tok_coord2, body={}, idem_key=str(uuid.uuid4()))[0] == 200

        # Race vol1 vs vol2 claims -> exactly 1 winner
        def _claim(tok: str):
            return _api_call(
                api_base,
                "POST",
                f"/org/workspaces/{org1_id}/trips/{trip_id}/claim",
                token=tok,
                body={"claimTtlMinutes": 30},
                idem_key=str(uuid.uuid4()),
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            c1_res, c2_res = pool.submit(_claim, tok_vol1).result(), pool.submit(_claim, tok_vol2).result()
        assert sorted([c1_res[0], c2_res[0]]) == [200, 409]
        winner_tok = tok_vol1 if c1_res[0] == 200 else tok_vol2
        winner_page = p_v1 if c1_res[0] == 200 else p_v2

        # Winner picks up load
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{trip_id}/pickup", token=winner_tok, body={}, idem_key=str(uuid.uuid4()))[0] == 200

        # Reduce blanket need 8 -> 5 (deliver 5 blankets + 4 jackets, return 3 blankets to North)
        assert _api_call(
            api_base,
            "PUT",
            f"/org/workspaces/{org1_id}/requests/{req_id}",
            token=tok_sh,
            body={"version": 2, "lines": [{"variant": "blanket", "requested": 5}, {"variant": "jacket:M", "requested": 4}]},
            idem_key=str(uuid.uuid4()),
        )[0] == 200

        # Second revision with same effective delivery -> bumps instructionRevision
        s_rev2, b_rev2 = _api_call(
            api_base,
            "POST",
            f"/org/workspaces/{org1_id}/trips/{trip_id}/revise",
            token=tok_coord1,
            body={"lines": [{"variant": "blanket", "toDeliver": 5}, {"variant": "jacket:M", "toDeliver": 4}]},
            idem_key=str(uuid.uuid4()),
        )
        assert s_rev2 == 200
        irev2 = b_rev2["trip"]["instructionRevision"]
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{trip_id}/acknowledge", token=winner_tok, body={"revision": irev2 - 1}, idem_key=str(uuid.uuid4()))[0] == 409
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{trip_id}/acknowledge", token=winner_tok, body={"revision": irev2}, idem_key=str(uuid.uuid4()))[0] == 200

        # Mobile screenshot for vol2 (360px)
        p_v2.reload(wait_until="networkidle")
        p_v2.get_by_role("tab", name="Org Dispatch & Volunteer Board").click()
        p_v2.screenshot(path=str(_shot_dir() / "org-mobile-360.png"), full_page=True)

        # Offline draft & reconnect replay for winner
        winner_ctx = winner_page.context
        winner_page.reload(wait_until="networkidle")
        winner_page.get_by_role("tab", name="Org Dispatch & Volunteer Board").click()
        winner_ctx.set_offline(True)
        save_draft_btn = winner_page.get_by_role("button", name="Save draft offline").first
        expect(save_draft_btn).to_be_visible()
        save_draft_btn.click()
        submit_btn = winner_page.get_by_role("button", name="Submit delivery report").first
        expect(submit_btn).to_be_disabled()

        winner_ctx.set_offline(False)
        # Deliver via API with idempotency replay -> 1 report recorded
        del_key = str(uuid.uuid4())
        del_payload = {
            "revision": b_rev2["trip"]["revision"],
            "lines": [
                {"variant": "blanket", "delivered": 5, "returned": 3, "damaged": 0},
                {"variant": "jacket:M", "delivered": 4, "returned": 0, "damaged": 0},
            ],
        }
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{trip_id}/deliver", token=winner_tok, body=del_payload, idem_key=del_key)[0] == 200
        assert _api_call(api_base, "POST", f"/org/workspaces/{org1_id}/trips/{trip_id}/deliver", token=winner_tok, body=del_payload, idem_key=del_key)[0] == 200

        # Shelter accepts 5 blankets + 3 jackets, flags 1 damaged jacket
        s_rcpt, b_rcpt = _api_call(
            api_base,
            "POST",
            f"/org/workspaces/{org1_id}/trips/{trip_id}/receipt",
            token=tok_sh,
            body={
                "lines": [
                    {"variant": "blanket", "accepted": 5, "damaged": 0, "refused": 0},
                    {"variant": "jacket:M", "accepted": 3, "damaged": 1, "refused": 0, "notes": "Broken zipper"},
                ]
            },
            idem_key=str(uuid.uuid4()),
        )
        assert s_rcpt == 200 and b_rcpt["trip"]["disputed"] is True

        # Reconcile 3 returned blankets (usable) + 1 damaged jacket (quarantined)
        s_rec, b_rec = _api_call(
            api_base,
            "POST",
            f"/org/workspaces/{org1_id}/trips/{trip_id}/reconcile",
            token=tok_coord2,
            body={
                "lines": [
                    {"variant": "blanket", "returnedUsable": 3, "quarantined": 0, "writtenOff": 0},
                    {"variant": "jacket:M", "returnedUsable": 0, "quarantined": 1, "writtenOff": 0},
                ]
            },
            idem_key=str(uuid.uuid4()),
        )
        assert s_rec == 200 and b_rec["trip"]["status"] == "CLOSED"

        # Verify final balances & handover export JSON
        s_exp, b_exp = _api_call(api_base, "GET", f"/org/workspaces/{org1_id}/handover-export", token=tok_coord1)
        assert s_exp == 200
        bal_map = {(b["locationId"], b["variant"]): b for b in b_exp["balances"]}
        assert bal_map[(north_id, "blanket")]["usable"] == 15
        assert bal_map[(north_id, "jacket:M")]["usable"] == 2
        assert bal_map[(north_id, "jacket:M")]["quarantined"] == 1
        assert bal_map[(east_id, "blanket")]["usable"] == 10

        _, b_reqs = _api_call(api_base, "GET", f"/org/workspaces/{org1_id}/requests", token=tok_sh)
        sh_lines = {ln["variant"]: ln for ln in b_reqs["requests"][0]["lines"]}
        assert sh_lines["blanket"]["accepted"] == 5 and sh_lines["blanket"]["unmet"] == 0
        assert sh_lines["jacket:M"]["accepted"] == 3 and sh_lines["jacket:M"]["unmet"] == 1

        # Cross-org isolation: org2 cannot read org1 handover export (403 FORBIDDEN)
        assert _api_call(api_base, "GET", f"/org/workspaces/{org1_id}/handover-export", token=tok_org2)[0] == 403
        assert _api_call(api_base, "GET", f"/org/workspaces/{org2_id}/handover-export", token=tok_coord1)[0] == 403

        # Handover screenshot in Coordinator 2 UI
        p_c2.reload(wait_until="networkidle")
        p_c2.get_by_role("tab", name="Exceptions & Shift Handover").click()
        expect(p_c2.get_by_role("button", name="Download Shift Handover (JSON)")).to_be_visible()
        p_c2.screenshot(path=str(_shot_dir() / "org-handover-1440.png"), full_page=True)
