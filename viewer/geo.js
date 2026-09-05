/**
 * viewer/geo.js — single source of truth for grid-cell <-> geographic mapping.
 *
 * The simulation grid is north-up: row 0 = lat_max. A scenario grid with a
 * `geo` block (see scenarios/goryeo_khitan_1019/guju_dem_validation.json)
 * declares its real-world extent; the viewer MUST derive basemap bounds and
 * unit positions from this module instead of hardcoding coordinates.
 *
 * Usage (browser):  <script src="geo.js"></script>  then WarSimGeo.gridBounds(grid)
 * Usage (node):     const g = require('./geo.js')   (tested against the Python side)
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) { module.exports = factory(); }
  else { root.WarSimGeo = factory(); }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var KM_PER_DEG_LAT = 110.57;
  var KM_PER_DEG_LON_EQUATOR = 111.32;

  function deg2rad(d) { return d * Math.PI / 180.0; }

  /** True if a scenario grid carries usable georeferencing. */
  function hasGeo(grid) {
    var g = grid && grid.geo;
    return !!(g && typeof g.lon_min === "number" && typeof g.lon_max === "number" &&
              typeof g.lat_min === "number" && typeof g.lat_max === "number" &&
              g.crs === "EPSG:4326");
  }

  /** Leaflet-style bounds {west, east, south, north} from grid.geo. */
  function gridBounds(grid) {
    var g = grid.geo;
    return { west: g.lon_min, east: g.lon_max, south: g.lat_min, north: g.lat_max };
  }

  /** Cell (x, y) -> {lon, lat} at cell center. y increases southward (row0=north). */
  function cellToLatLon(grid, x, y) {
    var g = grid.geo;
    var cellKm = (typeof g.cell_km === "number" && g.cell_km > 0) ? g.cell_km : 1.0;
    var midLat = (g.lat_min + g.lat_max) / 2.0;
    var kmPerDegLon = KM_PER_DEG_LON_EQUATOR * Math.cos(deg2rad(midLat));
    var lon = g.lon_min + (x + 0.5) * cellKm / kmPerDegLon;
    var lat = g.lat_max - (y + 0.5) * cellKm / KM_PER_DEG_LAT;
    return { lon: lon, lat: lat };
  }

  /** Engagement radius in degrees-ish meters for L.circle (radius in meters). */
  function engagementRadiusMeters(grid) {
    var km = (typeof grid.engagement_radius_km === "number") ? grid.engagement_radius_km : 2.0;
    return km * 1000.0;
  }

  return {
    hasGeo: hasGeo,
    gridBounds: gridBounds,
    cellToLatLon: cellToLatLon,
    engagementRadiusMeters: engagementRadiusMeters,
    KM_PER_DEG_LAT: KM_PER_DEG_LAT,
    KM_PER_DEG_LON_EQUATOR: KM_PER_DEG_LON_EQUATOR
  };
});
