"""Provenance and Evidence Boundary contracts for War Simulation.

Separates:
- HISTORICAL_SOURCE_CLAIM
- SCHOLARLY_RECONSTRUCTION
- TRADITION_MYTH_LEGEND
- FICTIONAL_CANON
- SIMULATION_ASSUMPTION
- AI_CANDIDATE
"""

from __future__ import annotations

from enum import Enum
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class EvidenceClass(str, Enum):
    HISTORICAL_SOURCE_CLAIM = "HISTORICAL_SOURCE_CLAIM"
    SCHOLARLY_RECONSTRUCTION = "SCHOLARLY_RECONSTRUCTION"
    TRADITION_MYTH_LEGEND = "TRADITION_MYTH_LEGEND"
    FICTIONAL_CANON = "FICTIONAL_CANON"
    SIMULATION_ASSUMPTION = "SIMULATION_ASSUMPTION"
    AI_CANDIDATE = "AI_CANDIDATE"


class HistoricalCertainty(str, Enum):
    VERIFIED = "VERIFIED"
    PROBABLE = "PROBABLE"
    POSSIBLE = "POSSIBLE"
    DISPUTED = "DISPUTED"
    UNKNOWN = "UNKNOWN"


class GeometryProvenance(str, Enum):
    SOURCE_STATED = "SOURCE_STATED"
    SCHOLARLY_RECONSTRUCTION = "SCHOLARLY_RECONSTRUCTION"
    DERIVED_GEOREFERENCE = "DERIVED_GEOREFERENCE"
    ANALYTICAL_INFERENCE = "ANALYTICAL_INFERENCE"
    SIMULATION_ONLY = "SIMULATION_ONLY"


class EvidenceGapState(str, Enum):
    NOT_FOUND = "NOT_FOUND"
    CATALOG_ONLY = "CATALOG_ONLY"
    METADATA_ONLY = "METADATA_ONLY"
    FULL_TEXT_INACCESSIBLE = "FULL_TEXT_INACCESSIBLE"
    IMAGE_ONLY = "IMAGE_ONLY"
    OCR_UNRELIABLE = "OCR_UNRELIABLE"
    ACCESS_RESTRICTED = "ACCESS_RESTRICTED"
    IDENTITY_AMBIGUOUS = "IDENTITY_AMBIGUOUS"
    EDITION_NOT_VERIFIED = "EDITION_NOT_VERIFIED"


class HistoricalSourceClaim(BaseModel):
    claim_id: str
    source_title: str
    edition: Optional[str] = None
    institution: Optional[str] = None
    locator: str  # Volume, chapter, page, or folio
    original_text: str
    language: str = "lzh"  # Classical Chinese / Hangul / etc.
    translation_text: Optional[str] = None
    certainty: HistoricalCertainty = HistoricalCertainty.PROBABLE
    evidence_class: EvidenceClass = EvidenceClass.HISTORICAL_SOURCE_CLAIM
    is_derivative_of: Optional[str] = None  # Parent source ID if copied


class SimulationAssumption(BaseModel):
    assumption_id: str
    parameter_name: str
    assumed_value: Any
    justification: str
    evidence_class: EvidenceClass = EvidenceClass.SIMULATION_ASSUMPTION
    cannot_promote_to_history: bool = True


class ContradictionRecord(BaseModel):
    contradiction_id: str
    claim_ids: List[str]
    description: str
    resolution_status: str = "DISPUTED"
    resolution_note: Optional[str] = None


class EvidenceGap(BaseModel):
    gap_id: str
    query_target: str
    gap_state: EvidenceGapState
    reason: str
    recorded_at: str
