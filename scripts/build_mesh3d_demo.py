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
<title>War Sim 3D — Guju 1019 (E19 + UI)</title>
<style>
  body { margin: 0; background: #101623; color: #e5e7eb; font-family: 'Segoe UI', sans-serif; }
  #hud { position: fixed; top: 0; left: 0; right: 0; padding: 10px 16px;
         background: linear-gradient(#0b101cee, #0b101c00); z-index: 5; }
  #hud h1 { margin: 0; font-size: 16px; color: #fbbf24; letter-spacing: 1px; display: inline; }
  #hud .sub { font-size: 12px; color: #94a3b8; margin-left: 12px; }
  #units { position: fixed; right: 12px; top: 56px; width: 260px; z-index: 5; }
  .card { background: #0f172acc; border: 1px solid #334155; border-radius: 8px;
          padding: 8px 10px; margin-bottom: 8px; font-size: 12px; }
  .card b { color: #f8fafc; }
  .bar { height: 4px; background: #334155; border-radius: 2px; margin-top: 4px; }
  .bar i { display: block; height: 4px; border-radius: 2px; background: #38bdf8; }
  #stage { width: 100vw; height: 100vh; }
  #err { position: fixed; bottom: 64px; left: 12px; color: #f87171; font-size: 12px; z-index: 9; }
  #controls { position: fixed; bottom: 0; left: 0; right: 0; z-index: 6;
              background: #0b101cee; border-top: 1px solid #1e293b;
              display: flex; align-items: center; gap: 10px; padding: 10px 16px; }
  #controls button { background: #1e293b; color: #e2e8f0; border: 1px solid #334155;
                     border-radius: 6px; padding: 6px 12px; font-size: 13px; cursor: pointer; }
  #controls button:hover { background: #334155; }
  #controls button.primary { background: #0369a1; border-color: #0ea5e9; }
  #timeline { flex: 1; accent-color: #38bdf8; }
  #stepLabel { font-size: 13px; color: #7dd3fc; min-width: 90px; text-align: right; }
  #speed { background: #1e293b; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 5px; }
  #hint { position: fixed; top: 56px; left: 16px; font-size: 11px; color: #64748b; z-index: 5; }
</style>
</head>
<body>
<div id="hud">
  <h1>귀주대첩 1019 — 3D 전장</h1>
  <span class="sub">Copernicus DEM 지형 메시 · 수직 과장 3× · 엔진 스냅샷 기반 스텝 재생 · 계산 결과로 역사 기록 아님</span>
</div>
<div id="hint">드래그: 회전 · 휠: 확대/축소</div>
<div id="units"></div>
<div id="stage"></div>
<div id="err"></div>
<div id="controls">
  <button id="btnReset">⏮ 처음</button>
  <button id="btnPrev">◀ 이전</button>
  <button id="btnPlay" class="primary">▶ 재생</button>
  <button id="btnNext">다음 ▶</button>
  <input type="range" id="timeline" min="0" max="1" step="1" value="0">
  <span id="stepLabel">Step 0 / 0</span>
  <select id="speed"><option value="1200">0.5×</option><option value="700" selected>1×</option><option value="350">2×</option></select>
  <button id="btnView">🧭 시점</button>
</div>
<script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script>
<script src="geo.js"></script>
<script src="mesh3d.js"></script>
<script>
const EMBEDDED_RUN = __RUN_JSON__;
let api = null, timer = null;
function renderStep(n) {
  if (!api) return;
  api.setStep(n);
  document.getElementById('timeline').value = n;
  document.getElementById('stepLabel').textContent = `Step ${n} / ${api.steps}`;
  const box = document.getElementById('units');
  box.innerHTML = '';
  for (const u of api.stepUnits(n)) {
    const d = document.createElement('div');
    d.className = 'card';
    d.innerHTML = `<b>${u.unit_id}</b><br>병력 ${Number(u.personnel_scenario).toLocaleString()} · 사기 ${Number(u.morale).toFixed(2)} · ${u.current_order}` +
      `<div class="bar"><i style="width:${Math.round(u.morale*100)}%"></i></div>`;
    box.appendChild(d);
  }
}
function playing() { return timer !== null; }
function togglePlay() {
  if (playing()) { clearInterval(timer); timer = null; document.getElementById('btnPlay').textContent = '▶ 재생'; return; }
  document.getElementById('btnPlay').textContent = '⏸ 정지';
  timer = setInterval(() => {
    const cur = +document.getElementById('timeline').value;
    renderStep(cur >= api.steps ? 0 : cur + 1);
  }, +document.getElementById('speed').value);
}
async function boot() {
  try {
    const scenario = await (await fetch("../__SCENARIO_REL__")).json();
    const matrix = await (await fetch("../data/geospatial/guju_elev_matrix.json")).json();
    api = WarSim3D.mount(document.getElementById("stage"),
                         { matrix, scenario, run: EMBEDDED_RUN, step: 0 });
    document.getElementById('timeline').max = api.steps;
    window.__warSim3D = api;  // test hook
    renderStep(0);
    document.getElementById('btnPlay').onclick = togglePlay;
    document.getElementById('btnNext').onclick = () => renderStep(Math.min(api.steps, +document.getElementById('timeline').value + 1));
    document.getElementById('btnPrev').onclick = () => renderStep(Math.max(0, +document.getElementById('timeline').value - 1));
    document.getElementById('btnReset').onclick = () => { if (playing()) togglePlay(); renderStep(0); };
    document.getElementById('btnView').onclick = () => api.resetView();
    document.getElementById('timeline').oninput = e => renderStep(+e.target.value);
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
