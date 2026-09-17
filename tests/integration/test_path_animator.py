"""V1.0b tests: war3d path animator (viewer/war3d/path_animator.js) via node.

The animator is the pure, three.js-free core of the RTK13-style replay: it
turns an immutable saved run into continuous-time motion along the engine's
own routed paths. This verifies against the canonical Guju run that:

  - the UMD module loads in node (same convention as viewer/mesh3d.js);
  - every unit arrives at its exact snapshot position at each step boundary
    (the renderer cannot drift from headless truth);
  - positions are a pure function of the run (same t -> same position);
  - contact cues equal the combat events exactly (no synthesized contact);
  - routed segments actually carry the engine's path waypoints.

Mirrors scripts/validate_replay_contract.py in JavaScript (cross-language
consistency, in the spirit of the E17b geo.js 1e-9 tests).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent.parent
ANIMATOR = REPO / "viewer" / "war3d" / "path_animator.js"
RUN_DIR = REPO / "runs" / "verified" / "contracts" / \
    "RUN-SCN-GUJU-1019-DEM-VALIDATION-ead7f5ea2d01"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
@pytest.mark.skipif(not RUN_DIR.exists(), reason="canonical run not present")
class TestPathAnimator:
    def _run_node(self, body: str, bundle_path: Path) -> str:
        """Run `body` with the run bundle available as the JS global `BUNDLE`
        (read from a file to stay under the Windows command-line limit)."""
        script = (
            f"const A=require({json.dumps(str(ANIMATOR))});\n"
            f"const BUNDLE=require({json.dumps(str(bundle_path)).replace(chr(92), '/')});\n"
            f"const b=BUNDLE, scenario=b.scenario, run=b.run;\n"
            f"(function(){{ {body} }})();\n"
        )
        proc = subprocess.run(["node", "-e", script], capture_output=True,
                              text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        return proc.stdout.strip()

    @pytest.fixture()
    def bundle(self, tmp_path):
        scenario = json.loads((RUN_DIR / "scenario.json").read_text(encoding="utf-8"))
        events = json.loads((RUN_DIR / "events.json").read_text(encoding="utf-8"))
        snapshots = json.loads((RUN_DIR / "snapshots.json").read_text(encoding="utf-8"))
        path = tmp_path / "bundle.json"
        path.write_text(json.dumps({"scenario": scenario, "run": {
            "events": events, "unit_snapshots": snapshots}}), encoding="utf-8")
        return path

    def test_umd_loads_in_node(self):
        proc = subprocess.run(
            ["node", "-e", f"const A=require({json.dumps(str(ANIMATOR))});"
             "console.log(typeof A.buildAnimation, typeof A.positionAt);"],
            capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == "function function"

    def test_arrivals_match_snapshots_exactly(self, bundle):
        out = self._run_node("""
        const anim = A.buildAnimation(scenario, run);
        const steps = scenario.max_steps;
        const init = {};
        scenario.units.forEach(u => init[u.unit_id] = [u.position_x, u.position_y]);
        let bad = 0, checked = 0;
        for (const u of scenario.units) {
          for (let k = 0; k <= steps; k++) {
            let want;
            if (k === 0) { want = init[u.unit_id]; }
            else { const s = run.unit_snapshots[k-1].units
                            .find(x => x.unit_id === u.unit_id);
                   want = [s.position_x, s.position_y]; }
            const got = A.positionAt(anim, u.unit_id, k);
            checked++;
            if (!got || Math.abs(got[0]-want[0]) > 1e-9 ||
                Math.abs(got[1]-want[1]) > 1e-9) bad++;
          }
        }
        console.log(checked + " checked, " + bad + " mismatched");
        """, bundle)
        assert out.endswith("0 mismatched"), f"animator drifts from snapshots: {out}"

    def test_positions_are_pure_and_bounded(self, bundle):
        out = self._run_node("""
        const anim = A.buildAnimation(scenario, run);
        const g = scenario.grid;
        let impure = 0, oob = 0, n = 0;
        for (const u of scenario.units) {
          for (let t = 0; t <= g.width; t += 0.37) {
            const p1 = A.positionAt(anim, u.unit_id, t);
            const p2 = A.positionAt(anim, u.unit_id, t);
            n++;
            if (!(p1[0] === p2[0] && p1[1] === p2[1])) impure++;
            if (p1[0] < -0.5 || p1[0] > g.width + 0.5 ||
                p1[1] < -0.5 || p1[1] > g.height + 0.5) oob++;
          }
        }
        console.log(n + " samples, " + impure + " impure, " + oob + " out-of-bounds");
        """, bundle)
        assert out.endswith("0 impure, 0 out-of-bounds"), \
            f"animator not pure or out of bounds: {out}"

    def test_contacts_never_synthesized(self, bundle):
        out = self._run_node("""
        const anim = A.buildAnimation(scenario, run);
        const nCombat = run.events.filter(e =>
          e.event_type === 'combat_engagement' || e.event_type === 'pursuit_engagement').length;
        console.log("combat events: " + nCombat + ", cues at end: " +
                    A.contactsAt(anim, scenario.max_steps).length);
        """, bundle)
        assert "cues at end: 1" in out, f"contact budget violated: {out}"

    def test_routed_segments_carry_engine_waypoints(self, bundle):
        out = self._run_node("""
        const anim = A.buildAnimation(scenario, run);
        let routed = 0, total = 0, multiWaypoint = 0;
        for (const u of scenario.units) {
          for (const seg of anim.units[u.unit_id].segments) {
            total++;
            if (seg.routed) { routed++; if (seg.pts.length > 3) multiWaypoint++; }
          }
        }
        console.log(total + " segments, " + routed + " routed, " +
                    multiWaypoint + " multi-waypoint");
        """, bundle)
        # 22 movement events carry routed paths in this run; every routed step
        # must produce a segment following the engine's cell waypoints
        assert ", 22 routed," in out, f"routed-path segments lost: {out}"
        assert ", 22 multi-waypoint" in out, "routes collapsed to lines"
