"""Independent headless-browser functional gate for the S4 playable slice."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

import pytest

from war_sim.playable_server import PlayableApplication, build_server

playwright = pytest.importorskip("playwright.sync_api")

REPO = Path(__file__).resolve().parent.parent.parent


@pytest.fixture
def live_url(tmp_path):
    app = PlayableApplication(repo_root=REPO, save_root=tmp_path / "slots")
    server = build_server(app, host="127.0.0.1", port=0, static_root=REPO / "viewer" / "playable")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_full_s4_browser_flow_and_second_battle_reset(live_url):
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_url, wait_until="networkidle")

        battle = page.get_by_test_id("battle-select")
        faction = page.get_by_test_id("faction-select")
        unit = page.get_by_test_id("unit-select")
        target = page.get_by_test_id("target-select")
        status = page.get_by_test_id("status")

        page.wait_for_function("document.querySelector('[data-testid=battle-select]')?.options.length >= 2")
        battle.select_option("guju")
        page.wait_for_function("document.querySelector('[data-testid=faction-select]')?.options.length >= 2")
        first_faction = faction.locator("option").first.get_attribute("value")
        faction.select_option(first_faction)
        page.wait_for_function("document.querySelector('[data-testid=unit-select]')?.options.length >= 1")
        page.wait_for_function("document.querySelector('[data-testid=target-select]')?.options.length >= 1")

        guju_units = unit.locator("option").all_text_contents()
        assert guju_units

        # All four S4 commands travel through the real local API. Target list
        # contains enemy units only, so it is valid for both move and attack.
        for index, test_id in enumerate(("cmd-move", "cmd-attack", "cmd-hold", "cmd-retreat"), start=1):
            page.get_by_test_id(test_id).click()
            page.wait_for_function(
                "document.querySelector('[data-testid=status]')?.textContent.toLowerCase().includes('accepted')"
            )
            assert "accepted" in status.inner_text().lower()
            page.wait_for_function(
                f"document.querySelector('[data-testid=command-count]')?.textContent === '{index}'"
            )

        page.get_by_test_id("advance").click()
        page.wait_for_function("document.querySelector('[data-testid=step]')?.textContent.includes('1 /')")
        assert "1 /" in page.get_by_test_id("step").inner_text()

        page.get_by_test_id("save-slot").fill("browser-gate")
        page.get_by_test_id("save").click()
        page.wait_for_function(
            "document.querySelector('[data-testid=status]')?.textContent.toLowerCase().includes('saved')"
        )
        assert "saved" in status.inner_text().lower()
        saved_identity = page.get_by_test_id("state-identity").inner_text()

        page.get_by_test_id("advance").click()
        page.wait_for_function("document.querySelector('[data-testid=step]')?.textContent.includes('2 /')")
        page.get_by_test_id("resume").click()
        page.wait_for_function("document.querySelector('[data-testid=step]')?.textContent.includes('1 /')")
        assert page.get_by_test_id("state-identity").inner_text() == saved_identity

        page.get_by_test_id("compare").click()
        page.wait_for_function("document.querySelector('[data-testid=compare-output]')?.textContent.includes('baseline')")
        assert "baseline" in page.get_by_test_id("compare-output").inner_text().lower()

        # Battle switch must rebuild state from the server and leave no Guju
        # unit options/commands/current step behind.
        battle.select_option("hansan")
        page.wait_for_function("document.querySelector('[data-testid=scenario-id]')?.textContent.includes('HANSAN')")
        hansan_units = unit.locator("option").all_text_contents()
        assert hansan_units
        assert set(guju_units).isdisjoint(set(hansan_units))
        assert "0 /" in page.get_by_test_id("step").inner_text()
        assert page.get_by_test_id("command-count").inner_text() == "0"
        assert "HANSAN" in page.get_by_test_id("scenario-id").inner_text()
        hansan_identity = page.get_by_test_id("state-identity").inner_text()

        # Explicit epistemic label is a functional requirement: this UI is not
        # allowed to present an IF/reconstruction state as historical truth.
        label = page.get_by_test_id("mode-label").inner_text().lower()
        assert "reconstruction" in label and "not historical truth" in label

        evidence_path = os.environ.get("S4_BROWSER_EVIDENCE_PATH")
        if evidence_path:
            evidence = Path(evidence_path)
            evidence.parent.mkdir(parents=True, exist_ok=True)
            screenshot = evidence.with_name("browser_final_hansan.png")
            page.screenshot(path=str(screenshot), full_page=True)
            evidence.write_text(
                json.dumps(
                    {
                        "stage": "S4",
                        "review": "headless Chromium functional browser flow",
                        "head_sha": os.environ.get("GITHUB_SHA", "UNKNOWN"),
                        "passed": True,
                        "actions_exercised": ["move", "attack", "hold", "retreat"],
                        "save_resume_identity_match": True,
                        "baseline_compare_rendered": True,
                        "second_battle": "hansan",
                        "stale_guju_units_absent": True,
                        "command_count_after_switch": 0,
                        "step_after_switch": 0,
                        "saved_guju_identity": saved_identity,
                        "hansan_identity": hansan_identity,
                        "epistemic_label": label,
                        "screenshot": screenshot.name,
                    },
                    indent=2,
                    sort_keys=True,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
        browser.close()
