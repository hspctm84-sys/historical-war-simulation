/**
 * viewer/war3d/path_animator.js — V1.0b continuous-time replay core (three.js-free).
 *
 * Pure logic: turns an immutable saved run (scenario + events + snapshots) into
 * a continuous-time animation state. Units travel ALONG THE ENGINE'S OWN ROUTED
 * PATH from each step's old position to that step's payload.new_position; combat
 * events become contact cues. No state is invented: if the run lacks a routed
 * path, motion falls back to the 2D viewer's straight-line interpolation and the
 * caller can flag it as presentation smoothing.
 *
 * Binding semantics (validated by scripts/validate_replay_contract.py):
 *   - payload.path is the FULL remaining route to the goal; this step's true
 *     destination is payload.new_position (== the snapshot arrival).
 *   - contact is resolved at END-of-step positions.
 *
 * UMD, mirrors viewer/geo.js + playback.js so it loads in the browser and in
 * node (tested via `node -e` + vm, like the mesh3d module).
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) { module.exports = factory(); }
  else { root.WarSimPathAnimator = factory(); }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function fail(msg) { throw new Error(msg); }

  /**
   * Build the animation. Returns { units: {id: {segments, contactStep, ...} },
   * steps, contacts } where each segment covers one step with an arc-length
   * parametrized path. All numbers come from the run; nothing is synthesized.
   */
  function buildAnimation(scenario, run) {
    if (!scenario || !scenario.grid) fail("animation requires a gridded scenario");
    const steps = scenario.max_steps;
    if (!Number.isInteger(steps) || steps < 1) fail("invalid max_steps");

    // step 0 = initial state (snapshots are end-of-step, starting at 1)
    const posAt = [{}, {}].map(() => null);
    const initPos = {};
    scenario.units.forEach(u => {
      initPos[u.unit_id] = [u.position_x, u.position_y];
    });
    posAt[0] = initPos;

    const snaps = run.unit_snapshots;
    if (!Array.isArray(snaps) || snaps.length !== steps) {
      fail("snapshots must cover every step");
    }
    snaps.forEach((s, i) => {
      if (s.step !== i + 1) fail("missing or reordered snapshot");
      const map = {};
      s.units.forEach(u => { map[u.unit_id] = [u.position_x, u.position_y]; });
      posAt[i + 1] = map;
    });

    // movement events by (unit, step) -> the engine's routed path for that step
    const moves = {};
    (run.events || []).forEach(e => {
      if (e.event_type !== "movement") return;
      const p = e.payload || {};
      if (Array.isArray(p.path) && p.path.length >= 2 &&
          Array.isArray(p.new_position) && p.new_position.length === 2) {
        moves[e.step + ":" + p.unit_id] = p;
      }
    });

    // combat events: contact cues, keyed by step and pair
    const contacts = (run.events || []).filter(e =>
      e.event_type === "combat_engagement" || e.event_type === "pursuit_engagement");

    const units = {};
    scenario.units.forEach(u => {
      const segs = [];
      for (let step = 1; step <= steps; step++) {
        const from = posAt[step - 1][u.unit_id];
        const to = posAt[step][u.unit_id];
        if (!from || !to) continue;
        const mv = moves[step + ":" + u.unit_id];
        // visible path: engine route clipped to this step's actual travel
        let pts;
        if (mv) {
          pts = clipPathToDestination(mv.path, from, to);
        } else {
          pts = [from.slice(), to.slice()];
        }
        segs.push({ step: step, from: from, to: to, pts: pts,
                    routed: !!mv, length: polylineLength(pts) });
      }
      units[u.unit_id] = { segments: segs, side: u.side };
    });

    return { steps: steps, units: units, contacts: contacts,
             engagementRadiusKm: scenario.grid.engagement_radius_km || 2.0 };
  }

  /** Clip the engine's full remaining route to the sub-path actually travelled
   *  this step: start near `from`, end exactly at `to` (the snapshot arrival). */
  function clipPathToDestination(path, from, to) {
    const pts = path.map(p => [Number(p[0]), Number(p[1])]);
    // append the exact arrival so the animation lands on the snapshot
    pts.push([to[0], to[1]]);
    // drop leading waypoints that backtrack past the start position
    while (pts.length > 2) {
      const a = pts[0], b = pts[1];
      const dStart = dist(a, from), dNext = dist(b, from);
      if (dNext <= dStart) pts.shift();
      else break;
    }
    return pts;
  }

  function dist(a, b) { return Math.hypot(a[0] - b[0], a[1] - b[1]); }

  function polylineLength(pts) {
    let L = 0;
    for (let i = 1; i < pts.length; i++) L += dist(pts[i - 1], pts[i]);
    return L;
  }

  /** Continuous-time position [x, y] at t in [0, steps], arc-length
   *  parametrized so visible speed is uniform along the engine route. */
  function positionAt(anim, unitId, t) {
    const u = anim.units[unitId];
    if (!u) fail("unknown unit " + unitId);
    t = Math.max(0, Math.min(anim.steps, t));
    const k = Math.min(Math.floor(t), anim.steps - 1);
    const f = t - k;
    const seg = u.segments[k];
    if (!seg) return null;
    if (f <= 0) return seg.from.slice();
    if (f >= 1 || seg.length === 0) return seg.to.slice();
    let remain = seg.length * f;
    for (let i = 1; i < seg.pts.length; i++) {
      const a = seg.pts[i - 1], b = seg.pts[i];
      const segLen = dist(a, b);
      if (remain <= segLen) {
        const r = segLen === 0 ? 0 : remain / segLen;
        return [a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r];
      }
      remain -= segLen;
    }
    return seg.to.slice();
  }

  /** Combat events whose contact step boundary has been reached by time t
   *  (contact resolves at end-of-step positions). */
  function contactsAt(anim, t) {
    return anim.contacts.filter(c => t >= c.step);
  }

  return {
    buildAnimation: buildAnimation,
    positionAt: positionAt,
    contactsAt: contactsAt,
    clipPathToDestination: clipPathToDestination,
    polylineLength: polylineLength
  };
});
