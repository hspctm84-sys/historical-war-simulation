"""Headless Chromium S6 campaign-to-battle functional and isolation gate."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from war_sim.campaign_server import CampaignApplication, build_server

playwright = pytest.importorskip("playwright.sync_api")

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def live_url():
    app = CampaignApplication(repo_root=REPO)
    server = build_server(app, host="127.0.0.1", port=0, static_root=REPO / "viewer" / "campaign")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def _create_goryeo_session(page):
    page.goto(page.url if page.url.startswith("http") else "about:blank")
    page.wait_for_function("document.querySelector('[data-testid=campaign-select]')?.options.length >= 1")
    page.get_by_test_id("campaign-select").select_option("synthetic-s6")
    page.wait_for_function("[...document.querySelector('[data-testid=faction-select]').options].some(o => o.value === 'goryeo')")
    page.get_by_test_id("faction-select").select_option("goryeo")
    page.get_by_test_id("create-session").click()
    page.wait_for_function("document.querySelector('[data-testid=session-id]')?.textContent.length > 10")


def test_s6_browser_campaign_bridge_battle_and_second_session_isolation(live_url):
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context_a = browser.new_context(viewport={"width": 1280, "height": 960})
        context_b = browser.new_context(viewport={"width": 1280, "height": 960})
        page_a = context_a.new_page()
        page_b = context_b.new_page()
        page_a.goto(live_url, wait_until="networkidle")
        page_b.goto(live_url, wait_until="networkidle")

        _create_goryeo_session(page_a)
        _create_goryeo_session(page_b)
        sid_a = page_a.get_by_test_id("session-id").inner_text()
        sid_b = page_b.get_by_test_id("session-id").inner_text()
        assert sid_a != sid_b

        label = page_a.get_by_test_id("campaign-mode-label").inner_text().lower()
        assert "synthetic validation" in label and "not historical" in label
        battle_label = page_a.get_by_test_id("battle-mode-label").inner_text().lower()
        assert "reconstruction" in battle_label and "not historical truth" in battle_label
        assert page_a.get_by_test_id("evidence-class").inner_text() == "synthetic_validation"

        b_initial_identity = page_b.get_by_test_id("campaign-state-identity").inner_text()
        assert "REAR-HUB" in page_b.get_by_test_id("campaign-state").inner_text()

        # A resupplies at the synthetic hub, moves through both declared routes,
        # and reaches the Guju battle anchor. B must remain unchanged throughout.
        page_a.get_by_test_id("formation-select").select_option("S6-GORYEO-FORMATION")
        page_a.get_by_test_id("resupply").click()
        page_a.wait_for_function("document.querySelector('[data-testid=campaign-status]')?.textContent.toLowerCase().includes('accepted')")
        assert '"supply_level": 1.0' in page_a.get_by_test_id("campaign-state").inner_text()

        page_a.get_by_test_id("destination-select").select_option("STAGING")
        page_a.get_by_test_id("move").click()
        page_a.wait_for_function("document.querySelector('[data-testid=campaign-state]')?.textContent.includes('STAGING')")
        page_a.get_by_test_id("destination-select").select_option("GUJU-ANCHOR")
        page_a.get_by_test_id("move").click()
        page_a.wait_for_function("document.querySelector('[data-testid=campaign-state]')?.textContent.includes('GUJU-ANCHOR')")

        assert page_b.get_by_test_id("campaign-state-identity").inner_text() == b_initial_identity
        assert "REAR-HUB" in page_b.get_by_test_id("campaign-state").inner_text()

        page_a.get_by_test_id("launch-battle").click()
        page_a.wait_for_function("document.querySelector('[data-testid=bridge-output]')?.textContent.includes('supply_level')")
        bridge_text = page_a.get_by_test_id("bridge-output").inner_text()
        assert "UNIT-GORYEO-CAV-KIM" in bridge_text
        assert "supply_level" in bridge_text

        page_a.wait_for_function("document.querySelector('[data-testid=battle-unit-select]')?.options.length >= 1")
        selected_unit = page_a.get_by_test_id("battle-unit-select").input_value()
        assert selected_unit
        page_a.get_by_test_id("battle-hold").click()
        page_a.wait_for_function("document.querySelector('[data-testid=battle-status]')?.textContent.toLowerCase().includes('accepted')")
        page_a.get_by_test_id("battle-advance").click()
        page_a.wait_for_function("document.querySelector('[data-testid=battle-step]')?.textContent.includes('1 /')")
        assert "1 /" in page_a.get_by_test_id("battle-step").inner_text()
        assert len(page_a.get_by_test_id("battle-state-identity").inner_text()) == 64

        # Re-read B after A's battle operations: its campaign object is still
        # isolated and no battle was implicitly created in the second context.
        page_b.get_by_test_id("refresh-campaign").click()
        page_b.wait_for_function("document.querySelector('[data-testid=campaign-status]')?.textContent.toLowerCase().includes('refreshed')")
        assert page_b.get_by_test_id("campaign-state-identity").inner_text() == b_initial_identity
        assert "No active battle" in page_b.get_by_test_id("battle-summary").inner_text()

        evidence_path = os.environ.get("S6_BROWSER_EVIDENCE_PATH")
        if evidence_path:
            evidence = Path(evidence_path)
            evidence.parent.mkdir(parents=True, exist_ok=True)
            screenshot_a = evidence.with_name("browser_s6_campaign_final.png")
            screenshot_b = evidence.with_name("browser_s6_isolated_session.png")
            page_a.screenshot(path=str(screenshot_a), full_page=True)
            page_b.screenshot(path=str(screenshot_b), full_page=True)
            evidence.write_text(
                json.dumps(
                    {
                        "stage": "S6",
                        "review": "headless Chromium campaign-to-battle flow and session isolation",
                        "head_sha": os.environ.get("GITHUB_SHA", "UNKNOWN"),
                        "passed": True,
                        "session_ids_distinct": True,
                        "second_session_identity_unchanged": True,
                        "synthetic_label_visible": True,
                        "battle_epistemic_label_visible": True,
                        "bridge_supply_visible": True,
                        "authoritative_battle_command": "hold",
                        "battle_step": 1,
                        "session_a": sid_a,
                        "session_b": sid_b,
                        "session_b_identity": b_initial_identity,
                        "screenshots": [screenshot_a.name, screenshot_b.name],
                    },
                    indent=2,
                    sort_keys=True,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
        context_a.close()
        context_b.close()
        browser.close()
