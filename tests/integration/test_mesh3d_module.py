"""E19 tests: 3D mesh loader (viewer/mesh3d.js) via node.

Regression guard for the UMD scoping bug: the factory function literal is
written in the OUTER scope of the wrapper IIFE, so it cannot close over the
wrapper's `root` parameter — it must RECEIVE root as an argument
(factory(root)). Before the fix, mount() threw "root is not defined".
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).parent.parent.parent
MESH3D = REPO / "viewer" / "mesh3d.js"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not available")
class TestMesh3DModule:
    def _run(self, script: str) -> str:
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        assert proc.returncode == 0, proc.stderr
        return proc.stdout.strip()

    def test_umd_factory_receives_root(self):
        """factory(root) — mount must resolve THREE through the passed root, not a free var."""
        src = MESH3D.read_text(encoding="utf-8")
        assert "factory(root)" in src, "UMD wrapper must pass root into the factory"
        assert "function (root)" in src, "factory must declare its root parameter"

    def test_mount_guard_is_clean_error_not_reference(self):
        script = f"""
        const vm = require('vm'); const fs = require('fs');
        const ctx = {{}}; ctx.self = ctx; ctx.window = ctx; ctx.requestAnimationFrame = () => {{}};
        vm.createContext(ctx);
        vm.runInContext(fs.readFileSync({json.dumps(str(MESH3D))}, 'utf8'), ctx);
        try {{
            ctx.WarSim3D.mount({{clientWidth: 10, clientHeight: 10, appendChild: ()=>{{}}}},
                               {{matrix: null, scenario: null, run: null}});
            console.log('NO_THROW');
        }} catch (e) {{ console.log(e.constructor.name + ': ' + e.message); }}
        """
        out = self._run(script)
        assert "ReferenceError" not in out, f"root scoping regression: {out}"
        assert "three.js must be loaded" in out

    def test_elevation_and_terrain_lookup(self):
        script = f"""
        const vm = require('vm'); const fs = require('fs');
        const ctx = {{}}; ctx.self = ctx; ctx.window = ctx;
        vm.createContext(ctx);
        vm.runInContext(fs.readFileSync({json.dumps(str(MESH3D))}, 'utf8'), ctx);
        const matrix = {{geo: {{width: 2, height: 2, cell_km: 1}}, elevation_m: [[10, 20], [30, 40]]}};
        const scenario = {{grid: {{width: 2, height: 2, rows: [['plains', 'hills'], ['mountain', 'forest']]}}}};
        console.log(JSON.stringify({{
            elev: ctx.WarSim3D.elevationAt(matrix, 1.5, 1.5),      // cell center (1,1) -> 40
            elev0: ctx.WarSim3D.elevationAt(matrix, 0.5, 0.5),     // cell center (0,0) -> 10
            terrain: ctx.WarSim3D.terrainAt(scenario, 1.5, 1.5),   // forest
            clamped: ctx.WarSim3D.elevationAt(matrix, 99, -99)     // clamp -> row 0, col 1 = 20
        }}));
        """
        out = json.loads(self._run(script))
        assert out == {"elev": 40, "elev0": 10, "terrain": "forest", "clamped": 20}

    def test_build_unit_markers_counts(self):
        script = f"""
        const vm = require('vm'); const fs = require('fs');
        const THREE = {{
            Group: class {{ constructor() {{ this.children = []; }} add(o) {{ this.children.push(o); }} }},
            ConeGeometry: class {{ constructor() {{}} }},
            MeshLambertMaterial: class {{ constructor() {{}} }},
            Mesh: class {{ constructor(g, m) {{ this.position = {{set: () => {{}}}}; }} }},
        }};
        const ctx = {{}}; ctx.self = ctx; ctx.window = ctx; ctx.THREE = THREE;
        vm.createContext(ctx);
        vm.runInContext(fs.readFileSync({json.dumps(str(MESH3D))}, 'utf8'), ctx);
        const matrix = {{geo: {{width: 10, height: 10, cell_km: 1}}, elevation_m: Array.from({{length: 10}}, () => Array(10).fill(100))}};
        const scenario = {{grid: {{width: 10, height: 10, rows: Array.from({{length: 10}}, () => Array(10).fill('plains'))}}}};
        const units = [
            {{unit_id: 'A', side: 'goryeo', position_x: 3, position_y: 4, personnel_scenario: 100, morale: 0.9, current_order: 'attack'}},
            {{unit_id: 'B', side: 'khitan', position_x: 6, position_y: 7, personnel_scenario: 50, morale: 0.4, current_order: 'retreat'}}
        ];
        const g = ctx.WarSim3D.buildUnitMarkers(THREE, matrix, scenario, units);
        console.log(JSON.stringify({{count: g.children.length, names: g.children.map(c => c.name)}}));
        """
        out = json.loads(self._run(script))
        assert out["count"] == 2
        assert set(out["names"]) == {"A", "B"}
