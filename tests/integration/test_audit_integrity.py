"""Regression checks for audit-discovered integrity and isolation failures."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

import war_sim.engine as engine
from war_sim.batch import measure_batch
from war_sim.cli import main

REPO = Path(__file__).resolve().parents[2]


def scenario():
    return engine.SimulationScenario(
        scenario_id="AUDIT", name="Audit", max_steps=2,
        units=[dict(unit_id=uid, side=side, mobility_class="infantry",
                    personnel_min=100, personnel_max=100, personnel_scenario=100,
                    position_x=x, position_y=0, current_order=order, order_target=target)
               for uid, side, x, order, target in
               [("A", "alpha", 0, "march", "T"), ("T", "beta", 30, "hold", None)]],
        grid={"width": 40, "height": 1, "rows": [["plains"] * 40]},
    )


@pytest.mark.parametrize("field", ["events", "final_units", "unit_snapshots", "run_id", "completed_steps"])
def test_replay_rejects_corrupt_saved_results(tmp_path, field):
    sc = scenario()
    raw = engine.run_scenario(sc).model_dump()
    raw["scenario"] = sc.model_dump()
    if field == "events":
        raw[field][0]["description"] = "corrupted"
    elif field == "final_units":
        raw[field][0]["personnel_scenario"] = 99
    elif field == "unit_snapshots":
        raw[field][0]["units"][0]["position_x"] += 1
    elif field == "run_id":
        raw[field] = "RUN-CORRUPTED"
    else:
        raw[field] += 1
    path = tmp_path / "run.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    assert main(["replay", str(path)]) == 1


def test_batch_files_replay_and_filename_matches_payload(tmp_path):
    report = measure_batch(REPO / "scenarios" / "demo", tmp_path, verify_gis=False)
    for item in report["per_scenario"]:
        path = Path(item["run_path"])
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw["run_id"] == path.stem == item["run_id"]
        assert main(["replay", str(path)]) == 0


def test_empty_batch_fails_with_and_without_json(tmp_path):
    for extra in ([], ["--json"]):
        assert main(["batch", "--scenarios-dir", str(tmp_path),
                     "--runs-dir", str(tmp_path / "runs"), "--no-gis", *extra]) == 1


@pytest.mark.parametrize("gate", ["determinism", "gis_export"])
def test_batch_exit_fails_when_requested_gate_fails(monkeypatch, gate):
    report = dict(batch_summary=dict(total_scenarios=1, successful=1, failed=0),
                  determinism=dict(all_deterministic=True, checked=1),
                  gis_export=dict(all_ok=True, checked=1))
    report[gate]["all_deterministic" if gate == "determinism" else "all_ok"] = False
    monkeypatch.setattr("war_sim.batch.measure_batch", lambda **kwargs: report)
    assert main(["batch", "--json"]) == 1


def test_nested_run_cannot_change_outer_movement(monkeypatch):
    outer = scenario()
    expected = engine.run_scenario(outer).model_dump()
    inner = scenario()
    inner.units[1].position_x = 1
    original_move = engine._move_unit
    fired = False

    def interleaved(*args, **kwargs):
        nonlocal fired
        if not fired:
            fired = True
            engine.run_scenario(inner)
        return original_move(*args, **kwargs)

    monkeypatch.setattr(engine, "_move_unit", interleaved)
    assert engine.run_scenario(outer).model_dump() == expected


def test_empty_units_never_move_or_fight():
    sc = scenario()
    for u in sc.units:
        u.personnel_scenario = 0
        u.position_x = 0
    result = engine.run_scenario(sc)
    assert not [e for e in result.events if e.event_type in ("movement", "combat_engagement")]


@pytest.mark.parametrize("change", ["duplicate", "negative_steps", "unsafe_id", "missing_target"])
def test_invalid_scenario_rejected_in_engine_model(change):
    raw = scenario().model_dump()
    if change == "duplicate":
        raw["units"].append(raw["units"][0])
    elif change == "negative_steps":
        raw["max_steps"] = -1
    elif change == "unsafe_id":
        raw["scenario_id"] = "../../outside"
    else:
        raw["units"][0]["order_target"] = "missing"
    with pytest.raises(ValidationError):
        engine.SimulationScenario(**raw)


def test_cli_retreat_clears_attack_target():
    from war_sim.rules import apply_rule_actions, parse_cli_if_rule
    sc = scenario()
    rule = parse_cli_if_rule("step=1:A.order=retreat")
    apply_rule_actions(rule, {u.unit_id: u for u in sc.units}, 1)
    assert sc.units[0].order_target is None
    assert sc.units[0].current_order == "retreat"

@pytest.mark.parametrize("name", ["guju", "hansan"])
def test_real_map_export_uses_geographic_cell_centers(tmp_path, name):
    import math
    import geopandas as gpd
    from war_sim.cli import _load_scenario
    from war_sim.gis import export_run_results_geopackage, export_scenario_units_geopackage
    path = (REPO / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json" if name == "guju"
            else REPO / "scenarios" / "imjin_hansan_1592" / "hansan_dem_naval.json")
    sc = _load_scenario(path)
    result = engine.run_scenario(sc)
    for units, export, layer in [(sc.units, lambda p: export_scenario_units_geopackage(sc,p), "initial_units"),
                                 (result.final_units, lambda p: export_run_results_geopackage(result,p,scenario=sc), "final_units")]:
        gpkg=tmp_path / f"{name}-{layer}.gpkg"
        export(gpkg)
        frame=gpd.read_file(gpkg,layer=layer)
        geo=sc.grid["geo"]
        for u, point in zip(units,frame.geometry):
            expected_lon=geo["lon_min"]+(u.position_x+0.5)*geo["cell_km"]/(111.32*math.cos(math.radians((geo["lat_min"]+geo["lat_max"])/2)))
            expected_lat=geo["lat_max"]-(u.position_y+0.5)*geo["cell_km"]/110.57
            assert point.x == pytest.approx(expected_lon,abs=1e-9)
            assert point.y == pytest.approx(expected_lat,abs=1e-9)
        assert "provenance_ids" in frame.columns
        assert "assumption_ids" in frame.columns


def test_synthetic_grid_export_does_not_claim_wgs84(tmp_path):
    import geopandas as gpd
    from war_sim.gis import export_scenario_units_geopackage
    path=tmp_path / "synthetic.gpkg"
    export_scenario_units_geopackage(scenario(),path)
    frame=gpd.read_file(path,layer="initial_units")
    assert frame.crs is None or frame.crs.to_epsg() is None


def test_summary_does_not_award_victory_for_larger_unopposed_force():
    from war_sim.summary import build_battle_summary
    sc = scenario()
    sc.units[0].current_order = 'hold'
    sc.units[0].order_target = None
    sc.units[1].personnel_scenario = 200
    result = build_battle_summary(sc, engine.run_scenario(sc))
    assert result['outcome']['winner'] is None
    assert result['evidence_policy']['historical_validation'].startswith('NOT_PERFORMED')


def test_defensive_bonus_uses_defender_cell():
    sc = scenario()
    sc.max_steps = 1
    sc.units[0].current_order = 'hold'
    sc.units[0].order_target = None
    sc.units[1].position_x = 1
    sc.grid['engagement_radius_km'] = 2
    plains = engine.run_scenario(sc)
    sc.grid['rows'][0][1] = 'mountain'
    mountain = engine.run_scenario(sc)
    get_power = lambda run: next(e.payload['defender_power'] for e in run.events if e.event_type == 'combat_engagement')
    assert get_power(mountain) > get_power(plains)


def test_legacy_event_id_collision_does_not_overwrite_saved_run(tmp_path, monkeypatch):
    sc=scenario()
    sc.units[0].current_order='hold'
    sc.units[0].order_target=None
    first=tmp_path / 'first.json'
    first.write_text(sc.model_dump_json(),encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    assert main(['run',str(first)]) == 0
    output=next((tmp_path/'runs').glob('RUN-*.json'))
    original=output.read_bytes()
    sc.units[0].position_x=2
    second=tmp_path/'second.json'
    second.write_text(sc.model_dump_json(),encoding='utf-8')
    assert main(['run',str(second)]) == 1
    assert output.read_bytes() == original
