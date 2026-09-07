/* Shared, testable playback contract. Imported files are data, not trusted history. */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.WarSimPlayback = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';
  const copy = value => JSON.parse(JSON.stringify(value));
  const fail = message => { throw new Error(message); };
  const numbers = ['personnel_scenario', 'position_x', 'position_y', 'morale', 'supply_level', 'fatigue', 'cohesion', 'readiness'];
  function validateUnits(units, expectedIds) {
    if (!Array.isArray(units) || units.length === 0) fail('No units');
    const ids = units.map(u => u.unit_id);
    if (ids.some(id => typeof id !== 'string' || !id) || new Set(ids).size !== ids.length) fail('Invalid or duplicate unit IDs');
    if (expectedIds && (ids.length !== expectedIds.length || ids.some(id => !expectedIds.includes(id)))) fail('Run unit IDs differ from scenario');
    units.forEach(u => {
      if (typeof u.side !== 'string' || !u.side || typeof u.current_order !== 'string') fail('Invalid unit side/order');
      numbers.forEach(key => { if (!Number.isFinite(u[key])) fail('Invalid unit value: ' + key); });
      if (!Number.isInteger(u.personnel_scenario) || u.personnel_scenario < 0) fail('Invalid personnel');
      ['morale','supply_level','fatigue','cohesion','readiness'].forEach(k => { if (u[k] < 0 || u[k] > 1) fail('Invalid ' + k); });
    });
    return ids;
  }
  function validateBundle(bundle) {
    const sc = bundle && bundle.scenario;
    if (!sc || !Array.isArray(bundle.events) || !Array.isArray(bundle.final_units)) fail('Import a complete run with embedded scenario; regenerate using war-sim run');
    if (bundle.scenario_id !== sc.scenario_id) fail('Run/scenario identity mismatch');
    const steps = sc.max_steps;
    if (!Number.isInteger(steps) || steps < 1 || steps > 10000 || bundle.completed_steps !== steps) fail('Invalid or mismatched step count');
    const ids = validateUnits(sc.units);
    const sides = [...new Set(sc.units.map(u => u.side))];
    if (sides.length !== 2) fail('This viewer supports exactly two sides');
    const grid = sc.grid, geo = grid && grid.geo;
    if (!geo || geo.crs !== 'EPSG:4326') fail('Real-map playback requires grid.geo in EPSG:4326');
    if (!['lon_min','lon_max','lat_min','lat_max','cell_km'].every(k => Number.isFinite(geo[k])) || geo.cell_km <= 0 || geo.lon_min >= geo.lon_max || geo.lat_min >= geo.lat_max || geo.lon_min < -180 || geo.lon_max > 180 || geo.lat_min <= -90 || geo.lat_max >= 90) fail('Invalid geographic bounds');
    if (!Number.isInteger(grid.width) || grid.width < 1 || !Number.isInteger(grid.height) || grid.height < 1) fail('Invalid grid dimensions');
    const snapshots = bundle.unit_snapshots;
    if (!Array.isArray(snapshots) || snapshots.length !== steps) fail('Complete snapshots required; regenerate legacy run with current engine');
    snapshots.forEach((s, i) => {
      if (s.step !== i + 1) fail('Missing or reordered snapshot');
      validateUnits(s.units, ids);
      s.units.forEach(u => { if (u.side !== sc.units.find(initial => initial.unit_id === u.unit_id).side) fail('Unit changed sides'); });
    });
    validateUnits(bundle.final_units, ids);
    bundle.final_units.forEach(u => {
      const last = snapshots[steps - 1].units.find(v => v.unit_id === u.unit_id);
      if ([...numbers,'side','current_order'].some(k => u[k] !== last[k])) fail('Final state differs from last snapshot');
    });
    bundle.events.forEach(e => { if (!Number.isInteger(e.step) || e.step < 1 || e.step > steps || typeof e.event_type !== 'string') fail('Invalid event'); });
    return {scenario: copy(sc), run: copy(bundle), sides, steps};
  }
  function buildPlayback(sc, run) {
    const bundle = validateBundle({...run, scenario: sc});
    const states = [], casualties = [[]];
    const initial = Object.fromEntries(sc.units.map(u => [u.unit_id, u.personnel_scenario]));
    let prior = Object.fromEntries(sc.units.map(u => [u.unit_id, {...copy(u), initial_personnel: initial[u.unit_id], current_personnel: u.personnel_scenario, pos_x:u.position_x, pos_y:u.position_y, order:u.current_order, losses:0, path:[[u.position_x,u.position_y]]}]));
    states.push(prior);
    run.unit_snapshots.forEach(snapshot => {
      const next = Object.create(null), lost = [];
      snapshot.units.forEach(u => {
        const old = prior[u.unit_id];
        const loss = Math.max(0, old.current_personnel - u.personnel_scenario);
        next[u.unit_id] = {...copy(u), initial_personnel: initial[u.unit_id], current_personnel:u.personnel_scenario, pos_x:u.position_x, pos_y:u.position_y, order:u.current_order, losses:Math.max(0,initial[u.unit_id]-u.personnel_scenario), path:[...old.path,[u.position_x,u.position_y]]};
        if (loss) lost.push({unit_id:u.unit_id,lost:loss,x:u.position_x,y:u.position_y});
      });
      states.push(next); casualties.push(lost); prior=next;
    });
    return {...bundle, states, casualties};
  }
  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  return {validateBundle, buildPlayback, escapeHtml};
});
