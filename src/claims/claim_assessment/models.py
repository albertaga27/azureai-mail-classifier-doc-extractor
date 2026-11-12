import hashlib
import json
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")]
SpecialistName = Literal["classification", "fraud", "recovery", "weather"]
PROCESSOR_VERSION = "claims-assessment-1"
PROMPT_VERSION = "claims-advisory-1"
RULE_VERSION = "motor-advisory-demo-1"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fingerprint(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClaimSnapshot(Model):
    claim_id: Identifier
    revision: int = Field(ge=1, strict=True)
    line_of_business: Literal["Motor"] = "Motor"
    facts: dict[str, str] = Field(default_factory=dict, max_length=30)

    @field_validator("facts")
    @classmethod
    def bounded_facts(cls, value: dict[str, str]) -> dict[str, str]:
        if any(not key.strip() or len(key) > 100 or not text.strip() or len(text) > 4000 for key, text in value.items()):
            raise ValueError("Claim facts require bounded, non-blank names and values")
        return value


class EvidenceRef(Model):
    document_id: Identifier
    blob_name: str = Field(min_length=1, max_length=500)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    content_type: Literal["text/plain", "application/pdf", "image/png", "image/jpeg", "image/tiff"]
    version_id: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("blob_name")
    @classmethod
    def relative_blob(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value or "//" in value:
            raise ValueError("Evidence must reference a relative blob name, not a URL or traversal")
        return value


class ClaimUpdate(Model):
    schema_version: Literal["1.0"] = "1.0"
    event_type: Literal["claim.updated"] = "claim.updated"
    event_id: Identifier
    source: Literal["simulator", "guidewire", "databricks"] = "simulator"
    occurred_at: AwareDatetime
    correlation_id: Identifier
    synthetic: bool
    snapshot: ClaimSnapshot
    evidence_revision: int = Field(ge=1, strict=True)
    documents: list[EvidenceRef] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def linked_documents(self):
        prefix = f"claims/{self.snapshot.claim_id}/"
        if any(not document.blob_name.startswith(prefix) for document in self.documents):
            raise ValueError("Every document must belong to this claim's evidence prefix")
        if len({document.document_id for document in self.documents}) != len(self.documents):
            raise ValueError("Document identifiers must be unique within an update")
        return self

    @property
    def run_id(self) -> str:
        return "run-" + fingerprint([self.snapshot.claim_id, self.snapshot.revision, self.evidence_revision])[:32]

    @property
    def business_hash(self) -> str:
        return fingerprint(self.model_dump(mode="json", exclude={"event_id", "occurred_at", "correlation_id"}))


class EvidenceText(Model):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    document_id: str
    text: str
    pages: list[dict[str, int]] = Field(default_factory=list)


class Citation(Model):
    document_id: str
    quote: str = Field(min_length=1, max_length=2000)
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)
    page: int | None = Field(default=None, ge=1)


class Finding(Model):
    statement: str = Field(min_length=1, max_length=2000)
    evidence: list[Citation] = Field(min_length=1, max_length=8)


class ExtractedFact(Model):
    field: Literal["policy_reference", "claimant_name", "vehicle_registration", "loss_date", "loss_description"]
    value: str = Field(min_length=1, max_length=4000)
    evidence: list[Citation] = Field(min_length=1, max_length=8)


class Assessment(Model):
    specialist: SpecialistName
    status: Literal["complete", "not_applicable", "unavailable", "needs_review"]
    summary: str = Field(min_length=1, max_length=2000)
    findings: list[Finding] = Field(default_factory=list, max_length=12)
    extracted_facts: list[ExtractedFact] = Field(default_factory=list, max_length=30)


class Recommendation(Model):
    action_id: str = ""
    action_type: Literal["request_evidence", "manual_review", "review_fraud", "investigate_recovery", "verify_weather"]
    title: str = Field(min_length=1, max_length=200)
    rationale: str = Field(min_length=1, max_length=2000)
    priority: Literal["normal", "high"] = "normal"
    evidence: list[Citation] = Field(default_factory=list, max_length=8)
    approval_required: Literal[True] = True


class Advice(Model):
    recommendations: list[Recommendation] = Field(min_length=1, max_length=12)
    limitations: list[str] = Field(default_factory=list, max_length=30)


class ActionReview(Model):
    decision: Literal["approve", "edit", "reject"]
    note: str = Field(min_length=1, max_length=2000)
    edited_title: str | None = Field(default=None, min_length=1, max_length=200)
    edited_rationale: str | None = Field(default=None, min_length=1, max_length=2000)

    @model_validator(mode="after")
    def edits_match_decision(self):
        edited = self.edited_title is not None or self.edited_rationale is not None
        if edited != (self.decision == "edit"):
            raise ValueError("Only edit decisions must contain edited recommendation text")
        return self


class ReviewRequest(Model):
    event_id: Identifier
    expected_bundle_revision: int = Field(ge=1, strict=True)
    actions: dict[str, ActionReview] = Field(min_length=1, max_length=12)
    note: str = Field(min_length=1, max_length=2000)


class RetryCommand(Model):
    event_id: Identifier
    note: str = Field(min_length=1, max_length=2000)


class Bundle(Model):
    schema_version: Literal["1.0"] = "1.0"
    run_id: str
    event_id: str
    correlation_id: str
    claim: ClaimSnapshot
    evidence_revision: int
    source_documents: list[EvidenceRef]
    bundle_revision: int = 1
    status: Literal["draft", "reviewed"] = "draft"
    generated_at: str
    versions: dict[str, str]
    assessments: list[Assessment]
    extracted_facts: list[ExtractedFact] = Field(default_factory=list)
    recommendations: list[Recommendation]
    limitations: list[str]
    reviews: dict[str, ActionReview] = Field(default_factory=dict)
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_note: str | None = None
    advisory_only: Literal[True] = True
    write_back_performed: Literal[False] = False