"""S6 synthetic campaign fixture validation against the real Guju allowlist."""

from __future__ import annotations

import json
from pathlib import Path

from war_sim.batch import _build_scenario, _load_scenario
from war_sim.campaign import CampaignScenario, MAX_FORMATIONS, MAX_LOCATIONS, MAX_ROUTES


REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE = REPO_ROOT / "campaigns" / "synthetic_s6_validation" / "campaign.json"
GUJU = REPO_ROOT / "scenarios" / "goryeo_khitan_1019" / "guju_dem_validation.json"


def test_synthetic_fixture_is_bounded_labeled_and_maps_only_real_same_side_guju_units():
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    campaign = CampaignScenario(**raw)
    assert campaign.campaign_id == "SYNTHETIC-S6-VALIDATION"
    assert campaign.evidence_class == "synthetic_validation"
    assert "not historical" in campaign.notes.lower()
    assert len(campaign.locations) <= MAX_LOCATIONS
    assert len(campaign.routes) <= MAX_ROUTES
    assert len(campaign.formations) <= MAX_FORMATIONS

    locations = {item.location_id: item for item in campaign.locations}
    assert locations["REAR-HUB"].supply_hub is True
    assert locations["GUJU-ANCHOR"].battle_id == "guju"
    route_pairs = {(item.from_location, item.to_location) for item in campaign.routes}
    assert ("REAR-HUB", "STAGING") in route_pairs
    assert ("STAGING", "GUJU-ANCHOR") in route_pairs

    sides = {item.side for item in campaign.formations}
    assert {"goryeo", "khitan"}.issubset(sides)
    goryeo = next(item for item in campaign.formations if item.side == "goryeo")
    assert goryeo.supply_level < 1.0
    assert goryeo.battle_unit_ids

    guju = _build_scenario(_load_scenario(GUJU))
    guju_units = {unit.unit_id: unit for unit in guju.units}
    for formation in campaign.formations:
        for unit_id in formation.battle_unit_ids:
            assert unit_id in guju_units
            assert guju_units[unit_id].side == formation.side
