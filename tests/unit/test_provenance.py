"""Unit tests for War Simulation provenance and boundary enforcement."""

from __future__ import annotations
import pytest

from war_sim.provenance import (
    EvidenceClass,
    HistoricalCertainty,
    GeometryProvenance,
    EvidenceGapState,
    HistoricalSourceClaim,
    SimulationAssumption,
    ContradictionRecord,
    EvidenceGap,
)


class TestProvenance:
    def test_evidence_classes_strictly_distinct(self) -> None:
        classes = {e.value for e in EvidenceClass}
        assert "HISTORICAL_SOURCE_CLAIM" in classes
        assert "SCHOLARLY_RECONSTRUCTION" in classes
        assert "TRADITION_MYTH_LEGEND" in classes
        assert "FICTIONAL_CANON" in classes
        assert "SIMULATION_ASSUMPTION" in classes
        assert "AI_CANDIDATE" in classes

    def test_simulation_assumption_cannot_be_promoted(self) -> None:
        assumption = SimulationAssumption(
            assumption_id="ASM-0001",
            parameter_name="march_loss_rate_per_day",
            assumed_value=0.002,
            justification="Premodern baseline military estimate",
        )
        assert assumption.cannot_promote_to_history
        assert assumption.evidence_class == EvidenceClass.SIMULATION_ASSUMPTION

    def test_evidence_gap_recording(self) -> None:
        gap = EvidenceGap(
            gap_id="GAP-0001",
            query_target="Goryeo Gyeongju troop muster count 1018",
            gap_state=EvidenceGapState.FULL_TEXT_INACCESSIBLE,
            reason="Primary record damaged/missing in surviving Goryeosa folio",
            recorded_at="2026-08-26T16:12:00+09:00",
        )
        assert gap.gap_state == EvidenceGapState.FULL_TEXT_INACCESSIBLE
