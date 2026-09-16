"""Shared test bootstrap for hermetic regression runs.

The S1 migration tests historically consumed an ignored runtime artifact under
``runs/verified``.  That made a clean checkout fail even though the migration
code was correct.  Recreate only the minimal legacy-format fixture required by
those tests; never overwrite a real local artifact if one already exists.
"""

from __future__ import annotations

import json
from pathlib import Path


LEGACY_RUN_ID = "RUN-SCN-GUJU-1019-BASE-a102422c98e9"
LEGACY_PATH = Path("runs/verified") / f"{LEGACY_RUN_ID}.json"


def pytest_sessionstart(session) -> None:  # noqa: ARG001
    if LEGACY_PATH.exists():
        return
    LEGACY_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": LEGACY_RUN_ID,
        "scenario": {
            "scenario_id": "SCN-GUJU-1019-BASE",
            "name": "Hermetic legacy migration fixture",
            "max_steps": 2,
            "seed": 1019,
            "grid": {"map_version": "legacy-test-grid-v0"},
        },
        "events": [
            {
                "step": 1,
                "event_type": "legacy_fixture",
                "description": "fixture-only event for additive migration tests",
                "payload": {},
            }
        ],
        "final_units": [
            {
                "unit_id": "LEGACY-FIXTURE-U1",
                "personnel_scenario": 100,
            }
        ],
        "unit_snapshots": [
            {
                "step": 1,
                "units": [
                    {
                        "unit_id": "LEGACY-FIXTURE-U1",
                        "personnel_scenario": 100,
                    }
                ],
            }
        ],
        "fixture_only": True,
    }
    LEGACY_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
