import hashlib
from typing import Any, Protocol, runtime_checkable

from common.blobs import Blobs
from common.documents import EvidenceDocument, PageSpan, ground
from common.exceptions import NotFound
from common.ocr import DocumentAnalysisFailed, DocumentReader, read_layout

from .config import Settings
from .models import Citation, ClaimUpdate, EvidenceRef, EvidenceText


@runtime_checkable
class VersionedEvidence(Protocol):
    def read_reference(self, reference: EvidenceRef) -> bytes: ...
    def scan_reference(self, reference: EvidenceRef) -> str: ...


def read_reference(source: Blobs, reference: EvidenceRef) -> bytes:
    return source.read_reference(reference) if isinstance(source, VersionedEvidence) else source.get(reference.blob_name)


def scan_reference(source: Blobs, reference: EvidenceRef) -> str:
    if not isinstance(source, VersionedEvidence):
        raise TypeError("Azure evidence requires version-aware reads and scan verdicts")
    return source.scan_reference(reference)


class EvidenceReader:
    def __init__(self, settings: Settings, source: Blobs, artifacts: Blobs, reader: DocumentReader | None = None):
        self.settings, self.source, self.artifacts, self.reader = settings, source, artifacts, reader

    def read(self, update: ClaimUpdate) -> dict[str, Any]:
        documents, issues, pending = [], [], False
        for reference in update.documents:
            if self.settings.mode == "azure":
                try:
                    verdict = scan_reference(self.source, reference)
                except NotFound:
                    issues.append(f"missing_document:{reference.document_id}")
                    continue
                if verdict == "Malicious":
                    issues.append(f"quarantined_document:{reference.document_id}")
                    continue
                if verdict != "No threats found":
                    pending = True
                    continue
            try:
                content = read_reference(self.source, reference)
            except NotFound:
                issues.append(f"missing_document:{reference.document_id}")
                continue
            if len(content) > self.settings.max_document_bytes:
                issues.append(f"document_size_limit:{reference.document_id}")
                continue
            if hashlib.sha256(content).hexdigest() != reference.sha256:
                raise ValueError("evidence_integrity_mismatch")
            if reference.content_type == "text/plain":
                try:
                    documents.append(EvidenceText(document_id=reference.document_id, text=content.decode("utf-8-sig")))
                except UnicodeDecodeError:
                    issues.append(f"unreadable_text:{reference.document_id}")
                continue
            if self.reader is None:
                issues.append(f"local_ocr_unavailable:{reference.document_id}")
                continue
            cache = f"ocr/{reference.sha256}/layout-2024-11-30"
            try:
                result = read_layout(
                    self.reader, self.artifacts, content,
                    operation_path=f"{cache}/operation.json", result_path=f"{cache}/result.json",
                )
            except DocumentAnalysisFailed:
                issues.append(f"ocr_failed:{reference.document_id}")
                continue
            if result is None:
                pending = True
                continue
            pages = [
                {"page": page["pageNumber"], "start": span["offset"], "end": span["offset"] + span["length"]}
                for page in result.get("pages", []) for span in page.get("spans", [])
            ]
            documents.append(EvidenceText(document_id=reference.document_id, text=result.get("content", ""), pages=pages))
        if sum(len(document.text) for document in documents) + sum(len(value) for value in update.snapshot.facts.values()) > self.settings.max_text_characters:
            issues.append("model_input_limit:no_evidence_was_silently_truncated")
            documents = []
        return {"documents": [document.model_dump() for document in documents], "issues": issues, "pending": pending}


def grounding_documents(documents: list[EvidenceText]) -> list[EvidenceDocument]:
    return [EvidenceDocument(
        document_id=document.document_id, message_key="", filename=document.document_id,
        text=document.text, pages=[PageSpan.model_validate(page) for page in document.pages],
    ) for document in documents]


def grounded(citation: Citation, documents: list[EvidenceText]) -> Citation | None:
    result = ground(citation.document_id, citation.quote, grounding_documents(documents))
    return Citation.model_validate(result.model_dump()) if result else None