from __future__ import annotations
import json
from pathlib import Path

from war_sim.engine import SimulationScenario, run_scenario

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / 'scenarios/goryeo_khitan_1019/guju_dem_validation.json'
SUMMARY = ROOT / 'battle_summaries/SCN-GUJU-1019-DEM-VALIDATION.json'
VIEWER = ROOT / 'viewer/index.html'

sc_data = json.loads(SCENARIO.read_text(encoding='utf-8'))
sc = SimulationScenario(**sc_data)
run = run_scenario(sc)

# Refresh standalone viewer's embedded canonical scenario/run without hand-editing state.
html = VIEWER.read_text(encoding='utf-8')
lines = html.splitlines()
run_dict = run.model_dump(mode='json')
for i, line in enumerate(lines):
    stripped = line.strip()
    if stripped.startswith('let scenario ='):
        lines[i] = 'let scenario = ' + json.dumps(sc_data, ensure_ascii=False, separators=(',', ':')) + ';'
    elif stripped.startswith('let run ='):
        lines[i] = 'let run = ' + json.dumps(run_dict, ensure_ascii=False, separators=(',', ':')) + ';'
VIEWER.write_text('\n'.join(lines) + '\n', encoding='utf-8')

# Refresh committed battle summary from the canonical current-engine run while
# preserving evidence-policy and terrain metadata.
summary = json.loads(SUMMARY.read_text(encoding='utf-8'))
summary['run_id'] = run.run_id
summary['run_hash'] = run.run_hash
summary['steps'] = run.completed_steps
initial = {u.unit_id: u for u in sc.units}
final = {u.unit_id: u for u in run.final_units}
for side, side_data in summary['sides'].items():
    unit_rows = []
    initial_total = 0
    final_total = 0
    for old in side_data['units']:
        uid = old['unit_id']
        iunit = initial[uid]
        funit = final[uid]
        ini = iunit.personnel_scenario
        fin = funit.personnel_scenario
        losses = ini - fin
        initial_total += ini
        final_total += fin
        row = dict(old)
        row.update({
            'personnel_initial': ini,
            'personnel_final': fin,
            'losses': losses,
            'loss_rate': round(losses / ini, 4) if ini else 0.0,
            'final_morale': funit.morale,
            'final_order': funit.current_order,
            'killed': funit.casualties_killed,
            'wounded': funit.casualties_wounded,
            'captured': funit.casualties_captured,
            'routed_personnel': funit.casualties_routed,
            'surrendered': funit.surrendered,
            'routed': funit.current_order == 'retreat',
        })
        unit_rows.append(row)
    side_data['units'] = unit_rows
    side_data['personnel_initial'] = initial_total
    side_data['personnel_final'] = final_total
    side_data['losses'] = initial_total - final_total
    side_data['loss_rate'] = round((initial_total-final_total)/initial_total, 4) if initial_total else 0.0
    side_data['routed'] = any(u['routed'] for u in unit_rows)

key_events = []
for event in run.events:
    if event.event_type in ('combat_engagement', 'pursuit_engagement'):
        p = event.payload
        key_events.append({
            'kind': 'pursuit' if event.event_type == 'pursuit_engagement' else 'combat',
            'step': event.step,
            'location': p.get('location'),
            'winner_side': p.get('winner_side'),
            'attacker_losses': p.get('attacker_loss', {}).get('personnel_lost'),
            'defender_losses': p.get('defender_loss', {}).get('personnel_lost'),
        })
    elif event.event_type == 'rule_triggered':
        key_events.append({'kind':'tactical_rule','step':event.step,'description':event.description})
summary['key_events'] = key_events
SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False, sort_keys=True) + '\n', encoding='utf-8')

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
