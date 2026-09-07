"""The viewer must display engine snapshots and reject mixed or incomplete runs."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest
from war_sim.cli import _load_scenario
from war_sim.engine import run_scenario

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which('node') is None, reason='Node.js required')


def bundle(name='guju'):
    file = ROOT / 'scenarios' / ('goryeo_khitan_1019/guju_dem_validation.json' if name == 'guju' else 'imjin_hansan_1592/hansan_dem_naval.json')
    sc = _load_scenario(file)
    return {**run_scenario(sc).model_dump(), 'scenario': sc.model_dump()}


def node_check(data, code):
    js = f"const p=require({json.dumps(str(ROOT / 'viewer/playback.js'))}); const data=JSON.parse(require('fs').readFileSync(0,'utf8'));\n" + code
    proc = subprocess.run(['node', '-e', js], input=json.dumps(data), text=True, capture_output=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


@pytest.mark.parametrize('name', ['guju', 'hansan'])
def test_last_frame_matches_all_engine_units_including_zero_morale(name):
    raw = bundle(name)
    frame = node_check(raw, "const v=p.buildPlayback(data.scenario,data); console.log(JSON.stringify(v.states.at(-1)));")
    for unit in raw['final_units']:
        actual = frame[unit['unit_id']]
        assert actual['morale'] == unit['morale']
        assert actual['current_personnel'] == unit['personnel_scenario']
        assert actual['pos_x'] == unit['position_x']
        assert actual['pos_y'] == unit['position_y']
        assert actual['order'] == unit['current_order']


def test_cross_battle_import_has_only_new_units_and_sides():
    values = node_check([bundle(), bundle('hansan')], "p.buildPlayback(data[0].scenario,data[0]); const v=p.buildPlayback(data[1].scenario,data[1]); console.log(JSON.stringify({sides:v.sides,ids:Object.keys(v.states[0])}));")
    assert values['sides'] == ['joseon', 'japan']
    assert len(values['ids']) == 2
    assert all('GORYEO' not in uid for uid in values['ids'])


@pytest.mark.parametrize('defect', ['scenario', 'snapshots', 'identity', 'geography', 'final', 'step'])
def test_import_rejects_invalid_runs_without_mutating_input(defect):
    raw = bundle()
    if defect == 'scenario': raw.pop('scenario')
    elif defect == 'snapshots': raw.pop('unit_snapshots')
    elif defect == 'identity': raw['scenario_id'] = 'OTHER'
    elif defect == 'geography': raw['scenario']['grid'].pop('geo')
    elif defect == 'final': raw['final_units'][0]['morale'] = 0
    elif defect == 'step': raw['unit_snapshots'][0]['step'] = 2
    result = node_check(raw, "const before=JSON.stringify(data); let rejected=false; try {p.buildPlayback(data.scenario,data);} catch(e) {rejected=true;} console.log(JSON.stringify({rejected,unchanged:before===JSON.stringify(data)}));")
    assert result == {'rejected': True, 'unchanged': True}


def test_dynamic_text_is_escaped():
    value = node_check('<img src=x onerror="alert(1)">', 'console.log(JSON.stringify(p.escapeHtml(data)));')
    assert '<' not in value and '>' not in value and '&lt;' in value


@pytest.mark.parametrize('reserved_id', ['__proto__', 'constructor', 'toString'])
def test_special_unit_ids_remain_visible_in_every_frame(reserved_id):
    raw = bundle()
    old_id = raw['scenario']['units'][0]['unit_id']
    groups = [raw['scenario']['units'], raw['final_units']]
    groups.extend(snapshot['units'] for snapshot in raw['unit_snapshots'])
    for units in groups:
        for unit in units:
            if unit['unit_id'] == old_id:
                unit['unit_id'] = reserved_id
    counts = node_check(raw, "const v=p.buildPlayback(data.scenario,data); console.log(JSON.stringify(v.states.map(s=>Object.values(s).length)));")
    assert counts == [len(raw['final_units'])] * (raw['completed_steps'] + 1)
