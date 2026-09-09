/**
 * viewer/mesh3d.js — RTK13-style 3D terrain mesh loader (E19, final vision step 1).
 *
 * Builds a displaced-plane terrain mesh from the engine's elevation matrix
 * (data/geospatial/guju_elev_matrix.json, produced by scripts/build_terrain_viz_data.py),
 * colors it by the simulation terrain classes, and places unit markers on the
 * mesh surface using the SAME geo contract as the 2D viewer (grid.geo).
 *
 * Zero build step: plain ES module + global fallback, three.js from CDN.
 * Usage:
 *   <script src="https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.min.js"></script>
 *   <script src="mesh3d.js"></script>
 *   WarSim3D.mount(document.getElementById('app'), { matrix, scenario, run, step })
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) { module.exports = factory(root); }
  else { root.WarSim3D = factory(root); }
})(typeof self !== "undefined" ? self : this, function (root) {
  "use strict";

  var TERRAIN_COLORS = {
    plains: 0x8fae62, hills: 0xb9a06a, mountain: 0x9c8f86,
    forest: 0x4c7a45, road: 0xd8c48a, river_crossing: 0x6f9fc4, marsh: 0x7a9b8e,
    sea: 0x1e4f7a
  };
  var SIDE_COLORS = { goryeo: 0x0ea5e9, khitan: 0xdc2626, joseon: 0x0ea5e9, japan: 0xdc2626 };

  function elevationAt(matrix, x, y) {
    // matrix.elevation_m[row][col], row0 = north (lat_max), cell centers at +0.5
    var col = Math.max(0, Math.min(matrix.geo.width - 1, Math.round(x - 0.5)));
    var row = Math.max(0, Math.min(matrix.geo.height - 1, Math.round(y - 0.5)));
    return matrix.elevation_m[row][col];
  }

  function terrainAt(scenario, x, y) {
    var rows = scenario.grid.rows;
    var col = Math.max(0, Math.min(scenario.grid.width - 1, Math.round(x - 0.5)));
    var row = Math.max(0, Math.min(scenario.grid.height - 1, Math.round(y - 0.5)));
    return rows[row][col];
  }

  /** Build a THREE.Mesh terrain from the elevation matrix. Vertical exaggeration default 3x. */
  function buildTerrainMesh(THREE, matrix, scenario, exaggeration) {
    var w = matrix.geo.width, h = matrix.geo.height;
    var cellKm = matrix.geo.cell_km || 1.0;
    var ex = (exaggeration === undefined) ? 3.0 : exaggeration;
    var geo = new THREE.PlaneGeometry(w * cellKm, h * cellKm, w - 1, h - 1);
    geo.rotateX(-Math.PI / 2); // XY plane -> XZ ground plane, rows along -Z (north)
    var pos = geo.attributes.position;
    var colors = [];
    var color = new THREE.Color();
    for (var i = 0; i < pos.count; i++) {
      var gx = pos.getX(i); // world X in km, centered
      var gz = pos.getZ(i); // world Z in km, centered
      var x = gx / cellKm + (w - 1) / 2;   // grid col
      var y = (h - 1) / 2 - gz / cellKm;   // grid row (row0=north = -Z)
      var elev = elevationAt(matrix, x + 0.5, y + 0.5) / 1000.0 * ex;
      pos.setY(i, elev);
      var t = terrainAt(scenario, x + 0.5, y + 0.5);
      color.setHex(TERRAIN_COLORS[t] !== undefined ? TERRAIN_COLORS[t] : 0x888888);
      // subtle relief shading
      var shade = 0.75 + 0.25 * Math.min(1, elev / (ex * 1.1));
      colors.push(color.r * shade, color.g * shade, color.b * shade);
    }
    geo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
    geo.computeVertexNormals();
    var mat = new THREE.MeshLambertMaterial({ vertexColors: true });
    var mesh = new THREE.Mesh(geo, mat);
    mesh.name = "terrain";
    return mesh;
  }

  /** Unit markers as colored cones + labels at their step positions. */
  function buildUnitMarkers(THREE, matrix, scenario, units) {
    var group = new THREE.Group();
    group.name = "units";
    var cellKm = matrix.geo.cell_km || 1.0;
    var w = matrix.geo.width, h = matrix.geo.height;
    units.forEach(function (u) {
      var x = u.position_x, y = u.position_y;
      var wx = (x - (w - 1) / 2) * cellKm;
      var wz = ((h - 1) / 2 - y) * cellKm;
      var elev = elevationAt(matrix, x, y) / 1000.0 * 3.0;
      var side = (u.side || "").toLowerCase();
      var colHex = SIDE_COLORS[side] !== undefined ? SIDE_COLORS[side] : 0xcccccc;
      var cone = new THREE.Mesh(
        new THREE.ConeGeometry(1.2, 3.0, 12),
        new THREE.MeshLambertMaterial({ color: colHex })
      );
      cone.position.set(wx, elev + 2.2, wz);
      cone.name = u.unit_id;
      cone.userData = { personnel: u.personnel_scenario, morale: u.morale, order: u.current_order };
      group.add(cone);
    });
    return group;
  }

  /**
   * Mount a full 3D scene into a container with timeline + orbit controls.
   * opts: { matrix, scenario, run, step }
   * setStep(n): 0 = initial scenario units; 1..completed_steps use engine
   * unit_snapshots (T12), falling back to initial/final for legacy runs.
   * Returns { renderer, scene, camera, setStep, stepUnits(n), steps }.
   */
  function mount(container, opts) {
    var THREE = root.THREE;
    if (!THREE) throw new Error("three.js must be loaded before WarSim3D.mount");
    var matrix = opts.matrix, scenario = opts.scenario, run = opts.run;
    var W = container.clientWidth || 1280, H = container.clientHeight || 720;

    var renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setSize(W, H);
    container.appendChild(renderer.domElement);

    var scene = new THREE.Scene();
    scene.background = new THREE.Color(0x1a2233);
    scene.fog = new THREE.Fog(0x1a2233, 160, 520);

    var camera = new THREE.PerspectiveCamera(55, W / H, 0.1, 1500);

    scene.add(new THREE.AmbientLight(0xffffff, 0.55));
    var sun = new THREE.DirectionalLight(0xfff2d9, 1.1);
    sun.position.set(-80, 120, 60);
    scene.add(sun);

    // Pivot group so orbit drag rotates the world around its center.
    var pivot = new THREE.Group();
    pivot.add(buildTerrainMesh(THREE, matrix, scenario, 3.0));
    scene.add(pivot);

    var steps = run.completed_steps;
    var snapshots = run.unit_snapshots || [];
    function stepUnits(n) {
      if (n <= 0) return scenario.units;
      if (snapshots.length === steps && snapshots[n - 1]) return snapshots[n - 1].units;
      return (n >= steps) ? run.final_units : scenario.units;
    }

    var unitsGroup = null;
    function setStep(n) {
      if (unitsGroup) pivot.remove(unitsGroup);
      unitsGroup = buildUnitMarkers(THREE, matrix, scenario, stepUnits(n));
      pivot.add(unitsGroup);
    }
    setStep(opts.step === undefined ? steps : opts.step);

    // Minimal custom orbit: drag = yaw/pitch, wheel = dolly. No extra CDN.
    var yaw = 0, pitch = 0.62, dist = 170;
    function applyCamera() {
      camera.position.set(
        dist * Math.sin(yaw) * Math.cos(pitch),
        dist * Math.sin(pitch),
        dist * Math.cos(yaw) * Math.cos(pitch));
      camera.lookAt(0, 0, 0);
    }
    applyCamera();
    var dragging = false, lastX = 0, lastY = 0;
    var el = renderer.domElement;
    el.style.cursor = "grab";
    el.addEventListener("pointerdown", function (e) { dragging = true; lastX = e.clientX; lastY = e.clientY; });
    el.addEventListener("pointermove", function (e) {
      if (!dragging) return;
      yaw += (e.clientX - lastX) * 0.006;
      pitch = Math.max(0.12, Math.min(1.35, pitch + (e.clientY - lastY) * 0.005));
      lastX = e.clientX; lastY = e.clientY;
      applyCamera();
    });
    el.addEventListener("pointerup", function () { dragging = false; });
    el.addEventListener("pointerleave", function () { dragging = false; });
    el.addEventListener("wheel", function (e) {
      e.preventDefault();
      dist = Math.max(60, Math.min(420, dist + (e.deltaY > 0 ? 12 : -12)));
      applyCamera();
    }, { passive: false });

    (function loop() { requestAnimationFrame(loop); renderer.render(scene, camera); })();
    return { renderer: renderer, scene: scene, camera: camera, setStep: setStep,
             stepUnits: stepUnits, steps: steps,
             resetView: function () { yaw = 0; pitch = 0.62; dist = 170; applyCamera(); } };
  }

  return {
    TERRAIN_COLORS: TERRAIN_COLORS,
    SIDE_COLORS: SIDE_COLORS,
    elevationAt: elevationAt,
    terrainAt: terrainAt,
    buildTerrainMesh: buildTerrainMesh,
    buildUnitMarkers: buildUnitMarkers,
    mount: mount
  };
});
