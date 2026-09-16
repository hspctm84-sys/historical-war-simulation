from __future__ import annotations
import json
from pathlib import Path

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.engine import run_scenario
from war_sim.summary import build_battle_summary

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / 'scenarios/goryeo_khitan_1019/guju_dem_validation.json'
SUMMARY = ROOT / 'battle_summaries/SCN-GUJU-1019-DEM-VALIDATION.json'
VIEWER = ROOT / 'viewer/index.html'

raw = _load_scenario(SCENARIO)
sc = _build_scenario(raw)
run = run_scenario(sc)

# Refresh standalone viewer's embedded canonical scenario/run without hand-editing state.
html = VIEWER.read_text(encoding='utf-8')
lines = html.splitlines()
run_dict = run.model_dump(mode='json')
for i, line in enumerate(lines):
    stripped = line.strip()
    if stripped.startswith('let scenario ='):
        lines[i] = 'let scenario = ' + json.dumps(raw, ensure_ascii=False, separators=(',', ':')) + ';'
    elif stripped.startswith('let run ='):
        lines[i] = 'let run = ' + json.dumps(run_dict, ensure_ascii=False, separators=(',', ':')) + ';'
VIEWER.write_text('\n'.join(lines) + '\n', encoding='utf-8')

# Use the exact canonical summary builder guarded by the committed-summary test.
summary = build_battle_summary(sc, run, source_note=str(raw.get('notes', '')))
SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

final = {u.unit_id: u for u in run.final_units}
khitan = final['UNIT-LIAO-KHITAN-MAIN']
print(json.dumps({
    'run_id': run.run_id,
    'run_hash': run.run_hash,
    'khitan_final': khitan.personnel_scenario,
    'khitan_losses': 100000-khitan.personnel_scenario,
    'khitan_casualties': {
        'killed': khitan.casualties_killed,
        'wounded': khitan.casualties_wounded,
        'captured': khitan.casualties_captured,
        'routed': khitan.casualties_routed,
    },
    'pursuit_events': sum(e.event_type == 'pursuit_engagement' for e in run.events),
}, indent=2))
