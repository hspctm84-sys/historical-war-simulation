"""S0: Versioned data contracts for the P0 system improvement order
(WAR-SIM-SYSTEM-P0-20260908-v1, section 3 "System contract").

Six versioned record families, one pydantic model each, JSON-Schema
exportable for cross-language clients:

- SourceClaim   — verified-or-candidate historical statements (evidence layer)
- ScenarioRecord — claims used + assumptions separated + model/geography versions
- CommandRecord — player/IF commands entering the simulation core
- RunManifest   — immutable run identity (NOT event-only IDs)
- EvaluationRecord — reconstruction-vs-observation compatibility
- RenderManifest — reproducible video/render output identity

Design rules from the order:
- Source status gates: metadata_only / text_verified / reviewed_claim.
  Only reviewed_claim enters historical overlays.
- Compatibility scores are NOT probabilities of historical truth.
- Historical replay vs reconstruction vs IF are distinct contracts.
- Assumptions can never be promoted into SourceClaims via this schema
  (status enum simply has no path for it).
"""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator

SCHEMA_CONTRACT_VERSION = "s0.contracts.v1"


class ClaimStatus(str, Enum):
    """Evidence gate per improvement order §2 (source gate)."""
    METADATA_ONLY = "metadata_only"
    TEXT_VERIFIED = "text_verified"
    REVIEWED_CLAIM = "reviewed_claim"  # only this may enter historical overlays


class CasualtyClass(str, Enum):
    """Order §4-6: separate people / ships / material — never conflate."""
    SOLDIERS_KILLED = "soldiers_killed"
    SOLDIERS_CAPTURED = "soldiers_captured"
    SOLDIERS_DISPERSED = "soldiers_dispersed"
    SHIPS_SUNK = "ships_sunk"
    SHIPS_CAPTURED = "ships_captured"
    SHIPS_DAMAGED = "ships_damaged"
    OTHER = "other"


class TimeContext(BaseModel):
    """Explicit calendar + interval semantics (order §3: event-time interval)."""
    calendar: str = "gregorian_proleptic"   # or "lunisolar_korean" etc.
    interval_start: str                      # ISO 8601 date or datetime
    interval_end: str
    source_time_expression: str = ""         # raw source wording, verbatim


class GeoLocation(BaseModel):
    """Candidate place geometry with uncertainty (order §3)."""
    name: str
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)
    uncertainty_radius_km: float = Field(default=5.0, ge=0)
    provenance: str = "SIMULATION_ASSUMPTION"  # or DERIVED_GEOREFERENCE etc.


class SourceVersion(BaseModel):
    """Durable source-version identity (S0-R2 correction).

    Content-addressed: identity_sha256() covers every governed field, so a
    changed edition/date/hash/rights/locator produces a DIFFERENT identity.
    Conflicting SourceVersions are retained side by side (distinct version_id
    or differing content hash => distinct record), never overwritten.
    Defaults encode unresolved state: rights/verification/attribution UNKNOWN.
    """
    version_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    source_title: str
    edition: str = "UNKNOWN"
    publication_date: str = "UNKNOWN"
    locator: str = ""                      # volume/chapter/page/entry for this version
    stable_url: Optional[str] = None
    raw_sha256: Optional[str] = None       # sha256 of the raw artifact; None => UNKNOWN
    rights_status: str = Field(
        default="unknown",
        pattern="^(unknown|restricted|project_owned|public_domain_dedicated|licensed:.+)$")
    rights_basis: str = "UNKNOWN"          # where the rights determination came from
    rights_dedication_ref: Optional[str] = None  # REQUIRED for public_domain_dedicated
    attribution_requirement: str = "UNKNOWN"
    verification_state: str = Field(default="unverified",
                                    pattern="^(unverified|passage_checked|reviewed)$")
    reviewer: Optional[str] = None
    notes: str = ""

    @model_validator(mode="after")
    def validate_rights(self) -> "SourceVersion":
        # S0-R2B (GPT verdict 2026-09-10): authorship alone is NOT public domain.
        # A public-domain claim requires an explicit durable dedication reference;
        # any non-unknown rights status requires a stated basis. No inference.
        if self.rights_status == "public_domain_dedicated":
            if not self.rights_dedication_ref:
                raise ValueError(
                    "public_domain_dedicated requires rights_dedication_ref "
                    "(durable dedication locator, e.g. in-repo path or URL)")
        if self.rights_status != "unknown" and self.rights_basis == "UNKNOWN":
            raise ValueError("rights_status requires an explicit rights_basis (no inference)")
        return self

    def identity_sha256(self) -> str:
        import hashlib as _h
        import json as _j
        payload = _j.dumps(self.model_dump(), sort_keys=True, ensure_ascii=False)
        return _h.sha256(payload.encode("utf-8")).hexdigest()


class SourceClaim(BaseModel):
    """A historical statement with gate status and exact traceability.

    S0-R2 correction: references a durable SourceVersion identity by
    ``source_version_id`` instead of free-string version/rights labels.
    Rights/version facts live ONLY on the SourceVersion record (evidence
    layer); claims and downstream layers cannot restate them.
    """
    claim_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    status: ClaimStatus = ClaimStatus.METADATA_ONLY
    source_version_id: str = "UNKNOWN"     # -> SourceVersion.version_id
    locator: str                              # volume/chapter/page/entry
    original_passage: str = ""                # verbatim; empty until text_verified
    language: str = "lzh"
    translation: str = ""
    translation_reviewer: Optional[str] = None
    time: Optional[TimeContext] = None
    locations: List[GeoLocation] = Field(default_factory=list)
    quantities: List[Dict[str, Any]] = Field(default_factory=list)  # value range + unit + class
    contradictions_with: List[str] = Field(default_factory=list)    # claim_ids
    notes: str = ""

    def enters_historical_overlay(self) -> bool:
        return self.status == ClaimStatus.REVIEWED_CLAIM


class ScenarioRecord(BaseModel):
    """Versioned scenario: claims used, separated assumptions, model identity."""
    scenario_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    mode: str = Field(pattern="^(record_replay|reconstruction|if_branch)$")
    claims_used: List[str] = Field(default_factory=list)     # SourceClaim ids
    assumptions: List[str] = Field(default_factory=list)     # assumption ids/texts
    geography_version: str
    model_version: str
    rules_version: str
    time_unit: str = "day"                                   # see TIME_UNIT policy doc
    coordinate_units: str = "grid_cells"
    overrides: Dict[str, Any] = Field(default_factory=dict)


class CommandRecord(BaseModel):
    """Player/IF command with validation and replay ordering (order §3)."""
    command_id: str
    issuing_side: str
    selected_units: List[str]
    declared_time_step: int = Field(ge=1)
    action: str = Field(pattern="^(move|hold|attack|retreat)$")
    parameters: Dict[str, Any] = Field(default_factory=dict)
    validation_result: str = Field(default="pending",
                                   pattern="^(pending|valid|rejected:[a-z_]+)$")
    replay_order: int = Field(ge=0)


class RunManifest(BaseModel):
    """Immutable run identity — full-state digests, never event-only IDs alone."""
    run_id: str
    scenario_hash: str
    source_dataset_hash: Optional[str] = None
    map_version: str
    model_version: str
    rules_version: str
    parent_run_id: Optional[str] = None
    fork_at_step: Optional[int] = Field(default=None, ge=1)
    command_log: List[CommandRecord] = Field(default_factory=list)
    stochastic_policy: str = "deterministic"  # or "seeded:<int>"
    event_stream_sha256: str
    final_state_sha256: str
    snapshots_sha256: Optional[str] = None


class EvaluationRecord(BaseModel):
    """Reconstruction-vs-observation compatibility (order §3, NOT a truth probability)."""
    evaluation_id: str
    observation_set_version: str
    run_manifest_ref: str
    held_out_steps: List[int] = Field(default_factory=list)
    component_residuals: Dict[str, float] = Field(default_factory=dict)
    hard_constraint_violations: List[str] = Field(default_factory=list)
    source_coverage: float = Field(ge=0.0, le=1.0, default=0.0)
    unsupported_assumptions: int = Field(ge=0, default=0)
    in_sample: bool = True                    # order §3: label tuning-vs-holdout
    interpretation_note: str = (
        "Compatibility vector ranks candidate reconstructions. It is NOT a "
        "probability that history happened this way (order section 3).")


class RenderManifest(BaseModel):
    """Reproducible render identity (order §3, §7)."""
    render_id: str
    run_manifest_ref: str
    mode: str = Field(pattern="^(record_replay|reconstruction|if_branch)$")
    camera_track: Dict[str, Any] = Field(default_factory=dict)
    annotations: List[Dict[str, Any]] = Field(default_factory=list)  # each carries evidence_class
    frame_step_time: str                      # e.g. "1 step == 1 frame @ 2s"
    ffmpeg_profile: str = "h264_default"
    output_sha256: Optional[str] = None


ALL_CONTRACT_MODELS = {
    "SourceVersion": SourceVersion,
    "SourceClaim": SourceClaim,
    "ScenarioRecord": ScenarioRecord,
    "CommandRecord": CommandRecord,
    "RunManifest": RunManifest,
    "EvaluationRecord": EvaluationRecord,
    "RenderManifest": RenderManifest,
}


def export_json_schemas(out_dir: str | Path) -> List[Path]:
    """Write one JSON Schema file per contract model for cross-language clients."""
    import json
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, model in ALL_CONTRACT_MODELS.items():
        path = out / f"{name}.schema.json"
        content = json.dumps(model.model_json_schema(), indent=2, ensure_ascii=False) + "\n"
        path.write_bytes(content.encode("utf-8"))
        written.append(path)
    (out / "contract_version.txt").write_bytes((SCHEMA_CONTRACT_VERSION + "\n").encode("utf-8"))
    return written
