"""E19: Generate viewer/mesh3d_demo.html — the 3D battlefield demo page.

Embeds the latest DEM validation run JSON (runs/ is gitignored, so the demo
carries its battle data inline, same pattern as the 2D viewer) and fetches the
committed scenario + elevation matrix at runtime.

Usage:
  python scripts/build_mesh3d_demo.py
"""

from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from war_sim.batch import _build_scenario, _load_scenario  # noqa: E402
from war_sim.engine import run_scenario  # noqa: E402

SCENARIO_REL = "scenarios/goryeo_khitan_1019/guju_dem_validation.json"
TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>War Sim 3D — Guju 1019 (E19 demo)</title>
<style>
  body { margin: 0; background: #101623; color: #e5e7eb; font-family: 'Segoe UI', sans-serif; }
  #hud { position: fixed; top: 0; left: 0; right: 0; padding: 10px 16px;
         background: linear-gradient(#0b101ccc, #0b101c00); z-index: 5; }
  #hud h1 { margin: 0; font-size: 16px; color: #fbbf24; letter-spacing: 1px; }
  #hud .sub { font-size: 12px; color: #94a3b8; }
  #units { position: fixed; right: 12px; top: 64px; width: 260px; z-index: 5; }
  .card { background: #0f172acc; border: 1px solid #334155; border-radius: 8px;
          padding: 8px 10px; margin-bottom: 8px; font-size: 12px; }
  .card b { color: #f8fafc; }
  #stage { width: 100vw; height: 100vh; }
  #err { position: fixed; bottom: 12px; left: 12px; color: #f87171; font-size: 12px; z-index: 9; }
</style>
</head>
<body>
<div id="hud">
  <h1>귀주대첩 1019 — 3D 전장 (RTK13 비전 E19)</h1>
  <div class="sub">Copernicus DEM 지형 메시 · 수직 과장 3x · 엔진 실행 데이터 임베드</div>
</div>
<div id="units"></div>
<div id="stage"></div>
<div id="err"></div>
<script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script>
<script src="geo.js"></script>
<script src="mesh3d.js"></script>
<script>
const EMBEDDED_RUN = __RUN_JSON__;
async function boot() {
  try {
    const scenario = await (await fetch("../__SCENARIO_REL__")).json();
    const matrix = await (await fetch("../data/geospatial/guju_elev_matrix.json")).json();
    const api = WarSim3D.mount(document.getElementById("stage"),
                               { matrix, scenario, run: EMBEDDED_RUN, step: EMBEDDED_RUN.completed_steps });
    window.__warSim3D = api;  // test hook
    const box = document.getElementById("units");
    for (const u of EMBEDDED_RUN.final_units) {
      const d = document.createElement("div");
      d.className = "card";
      d.innerHTML = `<b>${u.unit_id}</b><br>병력 ${u.personnel_scenario.toLocaleString()} · 사기 ${u.morale.toFixed(2)} · ${u.current_order}`;
      box.appendChild(d);
    }
  } catch (e) {
    document.getElementById("err").textContent = "LOAD ERROR: " + e.message;
  }
}
boot();
</script>
</body>
</html>
"""


def main() -> int:
    scenario_path = REPO / SCENARIO_REL
    scenario = _build_scenario(_load_scenario(scenario_path))
    run = run_scenario(scenario)  # regenerate fresh so the demo never embeds a stale run
    html = (TEMPLATE
            .replace("__RUN_JSON__", run.model_dump_json())
            .replace("__SCENARIO_REL__", SCENARIO_REL))
    out = REPO / "viewer" / "mesh3d_demo.html"
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out} ({out.stat().st_size} bytes) with run {run.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
