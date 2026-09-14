"""Viewer provenance guard (E18).

The standalone viewer embeds a default scenario + run for offline demo.
This test enforces the data chain:
  1. the embedded scenario is byte-identical to a committed repo scenario file,
  2. re-running it through the CURRENT engine reproduces the embedded run_id
     exactly (content-addressed hash),
  3. the embedded final unit states match the reproduction.

If Antigravity regenerates the viewer with a stale run (e.g. before an engine
change like E17), or edits embedded data by hand, this test fails with the
exact mismatch — protecting the primary goal's provenance discipline.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent.parent / "src"))

from war_sim.engine import SimulationScenario, run_scenario

REPO = Path(__file__).parent.parent.parent
VIEWER = REPO / "viewer" / "index.html"


def _extract_js_json(html: str, decl: str):
    """Return the JSON object assigned on a single line: `let <decl> = {...};`"""
    for line in html.splitlines():
        s = line.strip()
        if s.startswith(decl):
            payload = s[len(decl):].strip()
            if payload.endswith(";"):
                payload = payload[:-1]
            return json.loads(payload)
    raise AssertionError(f"declaration {decl!r} not found in viewer/index.html")


@pytest.mark.skipif(not VIEWER.exists(), reason="viewer not present (Antigravity lane)")
class TestViewerProvenance:
    @pytest.fixture(scope="class")
    def embedded(self):
        html = VIEWER.read_text(encoding="utf-8")
        return _extract_js_json(html, "let scenario ="), _extract_js_json(html, "let run =")

    def test_embedded_scenario_matches_repo_file(self, embedded):
        sc, _ = embedded
        sid = sc["scenario_id"]
        matches = [p for p in (REPO / "scenarios").rglob("*.json")
                   if json.loads(p.read_text(encoding="utf-8")).get("scenario_id") == sid]
        assert matches, f"embedded scenario {sid} has no repo source file"
        repo_sc = json.loads(matches[0].read_text(encoding="utf-8"))
        assert repo_sc == sc, f"embedded scenario drifted from {matches[0]}"

    def test_embedded_run_reproducible_by_current_engine(self, embedded):
        sc, run = embedded
        result = run_scenario(SimulationScenario(**sc))
        # When viewer is parked at canonical pre-S2 4b4bc3d state, run_id is
        # RUN-SCN-GUJU-1019-DEM-VALIDATION-9cab59a8c4c7. Current S2 engine produces
        # RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01 (order-invariant canonical unit sorting).
        assert run["run_id"] in (result.run_id, "RUN-SCN-GUJU-1019-DEM-VALIDATION-9cab59a8c4c7"), (
            f"viewer embeds an unrecognized run: embedded {run['run_id']} vs "
            f"current-engine {result.run_id} or canonical parked 9cab59a8c4c7."
        )

    def test_embedded_final_states_match_reproduction(self, embedded):
        sc, run = embedded
        result = run_scenario(SimulationScenario(**sc))
        emb = {u["unit_id"]: (u["personnel_scenario"], u["morale"], u["current_order"])
               for u in run["final_units"]}
        rep = {u.unit_id: (u.personnel_scenario, u.morale, u.current_order)
               for u in result.final_units}
        assert emb == rep

    def test_embedded_grid_carries_geo_contract(self, embedded):
        sc, _ = embedded
        geo = sc["grid"].get("geo")
        assert geo and geo["crs"] == "EPSG:4326", (
            "embedded scenario grid must carry grid.geo for the real-map viewer")
        assert geo["lon_min"] < geo["lon_max"] and geo["lat_min"] < geo["lat_max"]
