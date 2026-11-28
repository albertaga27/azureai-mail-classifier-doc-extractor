import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import Field

from common.documents import (
    Candidate as Candidate, Citation as Citation, EvidenceDocument as EvidenceDocument,
    GroundedCitation as GroundedCitation, Model as Model, PageSpan as PageSpan,
)
from common.motor import (
    FIELD_NAMES as FIELD_NAMES, CaseType as CaseType, ClaimAnalysis as ClaimAnalysis,
    Classification as Classification, ExtractedFields as ExtractedFields, FieldName as FieldName,
)


SCHEMA_VERSION = "1.0"
RULE_VERSION = "motor-demo-1"
PROCESSOR_VERSION = "evidence-first-1"
def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=True).encode()).hexdigest()


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class CaseStatus(str, Enum):
    RECEIVED = "received"
    PROCESSING = "processing"
    WAITING = "waiting_for_information"
    REVIEW = "needs_review"
    READY = "ready_for_handoff"
    FAILED = "failed_technical"


class Attachment(Model):
    document_id: str
    filename: str
    content_type: str
    size: int = Field(ge=0)
    sha256: str | None = None
    blob_path: str | None = None
    problem: str | None = None


class Manifest(Model):
    schema_version: str = SCHEMA_VERSION
    message_key: str
    mailbox_key: str
    source_message_id: str
    internet_message_id: str
    conversation_id: str = ""
    reply_to: list[str] = Field(default_factory=list)
    subject: str
    sender: str
    received_at: str
    original_path: str
    metadata_path: str
    body: str
    attachments: list[Attachment]
    synthetic: bool


class FieldValue(Model):
    value: str | None = None
    candidates: list[Candidate] = Field(default_factory=list)
    evidence: list[GroundedCitation] = Field(default_factory=list)
    confirmed_by: str | None = None


class Issue(Model):
    code: str
    detail: str
    field: FieldName | None = None


class Correction(Model):
    value: str
    actor: str
    note: str
    evidence_version: int


class Case(Model):
    id: str
    caseId: str
    kind: Literal["case"] = "case"
    schema_version: str = SCHEMA_VERSION
    version: int = 1
    evidence_version: int = 0
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    status: CaseStatus = CaseStatus.RECEIVED
    message_keys: list[str] = Field(default_factory=list)
    manifest_paths: list[str] = Field(default_factory=list)
    active_session: str | None = None
    last_session: str | None = None
    needs_dispatch: bool = True
    pending_events: int = 0
    generation: int = 1
    restart_requested: bool = False
    documents_confirmed_revision: int | None = None
    documents_confirmed_by: str | None = None
    policy_confirmed_by: str | None = None
    policy_confirmed_revision: int | None = None
    manual_case_type: CaseType | None = None
    classification_confirmed_revision: int | None = None
    classification_confirmed_by: str | None = None
    corrections: dict[FieldName, Correction] = Field(default_factory=dict)
    case_type: CaseType = CaseType.UNKNOWN
    classification: Classification | None = None
    fields: dict[FieldName, FieldValue] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)
    correlation_issue: str | None = None
    bundle_path: str | None = None
    assigned_to: str | None = None


class Decision(Model):
    event_id: str = Field(pattern=r"^[A-Za-z0-9-]{8,100}$")
    expected_version: int = Field(ge=1)
    corrections: dict[FieldName, str] = Field(default_factory=dict)
    case_type: CaseType | None = None
    documents_sufficient: bool | None = None
    policy_match_confirmed: bool | None = None
    assigned_to: str | None = Field(default=None, max_length=200)
    note: str = Field(min_length=1, max_length=2000)


class RetryRequest(Model):
    event_id: str = Field(pattern=r"^[A-Za-z0-9-]{8,100}$")
    expected_version: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=2000)


class WorkItem(Model):
    kind: Literal["receipt", "case"]
    key: str


class SessionContext(Model):
    case_id: str
    session_id: str
    evidence_version: int
    manifest_paths: list[str]


class Handoff(Model):
    schema_version: str = SCHEMA_VERSION
    rule_version: str = RULE_VERSION
    processor_version: str = PROCESSOR_VERSION
    case_id: str
    session_id: str
    evidence_version: int
    case_type: CaseType
    classification: Classification
    classification_confirmed_by: str | None = None
    status: CaseStatus
    policy_match: Literal["unverified", "handler_confirmed"]
    fields: dict[FieldName, FieldValue]
    issues: list[Issue]
    documents: list[Attachment]
    source_manifests: list[str]
    handler_corrections: dict[FieldName, Correction] = Field(default_factory=dict)
    documents_confirmed_by: str | None = None
    policy_confirmed_by: str | None = None
    assigned_to: str | None = None
    history_url: str
    generated_at: str = Field(default_factory=utcnow)
    registered_claim: Literal[False] = False
