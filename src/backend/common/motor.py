from enum import Enum
from typing import Literal, Protocol

from pydantic import Field

from .documents import Candidate, Citation, EvidenceDocument, Model


FieldName = Literal["policy_reference", "claimant_name", "vehicle_registration", "loss_date", "loss_description"]
FIELD_NAMES: tuple[FieldName, ...] = (
    "policy_reference", "claimant_name", "vehicle_registration", "loss_date", "loss_description",
)


class CaseType(str, Enum):
    REPAIR = "OD Repair"
    THEFT = "OD Theft"
    UNKNOWN = "Unknown"


class Classification(Model):
    lob: Literal["Motor", "Unknown"]
    case_type: CaseType
    intent: Literal["new_notification", "follow_up", "unknown"]
    confidence: float = Field(ge=0, le=1)
    evidence: list[Citation]
    multiple_losses: bool


class ExtractedFields(Model):
    policy_reference: list[Candidate] = Field(default_factory=list)
    claimant_name: list[Candidate] = Field(default_factory=list)
    vehicle_registration: list[Candidate] = Field(default_factory=list)
    loss_date: list[Candidate] = Field(default_factory=list)
    loss_description: list[Candidate] = Field(default_factory=list)

    def candidates(self, name: FieldName) -> list[Candidate]:
        return getattr(self, name)


class ClaimAnalysis(Model):
    classification: Classification
    fields: ExtractedFields
    review_reasons: list[str]


class Analyzer(Protocol):
    def analyze(self, documents: list[EvidenceDocument]) -> ClaimAnalysis: ...


class FixtureAnalyzer:
    """An explicit deterministic fixture adapter, never an Azure AI fallback."""

    def analyze(self, documents: list[EvidenceDocument]) -> ClaimAnalysis:
        fields = ExtractedFields()
        types: list[tuple[CaseType, Citation]] = []
        for document in documents:
            for line in document.text.splitlines():
                if ":" not in line:
                    continue
                label, value = line.split(":", 1)
                name = label.strip().casefold().replace(" ", "_")
                value = value.strip()
                if name == "case_type" and value in {CaseType.REPAIR.value, CaseType.THEFT.value}:
                    types.append((CaseType(value), Citation(document_id=document.document_id, quote=line)))
                if name in FIELD_NAMES and value:
                    getattr(fields, name).append(Candidate(
                        value=value, confidence=1, evidence=[Citation(document_id=document.document_id, quote=line)],
                    ))
        distinct = {value for value, _ in types}
        selected = next(iter(distinct)) if len(distinct) == 1 else CaseType.UNKNOWN
        return ClaimAnalysis(
            classification=Classification(
                lob="Motor" if selected != CaseType.UNKNOWN else "Unknown", case_type=selected,
                intent="new_notification", confidence=1 if selected != CaseType.UNKNOWN else 0,
                evidence=[citation for _, citation in types], multiple_losses=len(distinct) > 1,
            ),
            fields=fields, review_reasons=[],
        )