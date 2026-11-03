import logging
from typing import Any

import requests

from .config import Settings
from .evidence import Blobs, get_json, put_json
from .models import (
    PROCESSOR_VERSION, CaseType, ClaimAnalysis, Classification, EvidenceDocument, ExtractedFields,
    Handoff, Issue, Manifest, PageSpan, SessionContext, digest,
)
from .providers import Analyzer, DocumentReader, plain_attachment
from .rules import validate_case
from .service import CaseService


log = logging.getLogger(__name__)


class Processor:
    def __init__(
        self, settings: Settings, service: CaseService, blobs: Blobs,
        analyzer: Analyzer, reader: DocumentReader,
    ):
        self.settings, self.service, self.blobs = settings, service, blobs
        self.analyzer, self.reader = analyzer, reader

    @staticmethod
    def _prefix(context: SessionContext) -> str:
        return f"derived/{context.case_id}/evidence-{context.evidence_version}/{PROCESSOR_VERSION}"

    def read(self, context: SessionContext) -> dict[str, Any]:
        prefix = self._prefix(context)
        output = f"{prefix}/documents.json"
        if self.blobs.exists(output):
            return {"pending": False}
        documents: list[EvidenceDocument] = []
        issues: list[Issue] = []
        pending = False
        count = 0
        for manifest_path in context.manifest_paths:
            manifest = Manifest.model_validate(get_json(self.blobs, manifest_path))
            if self.settings.scan_required:
                verdict = self.blobs.scan_status(manifest.original_path)
                if verdict not in {"No threats found", "Malicious"}:
                    pending = True
                    continue
                if verdict == "Malicious":
                    issues.append(Issue(code="quarantined_message", detail=f"Message {manifest.message_key} is quarantined"))
                    continue
            documents.append(EvidenceDocument(
                document_id=f"body-{manifest.message_key}", message_key=manifest.message_key,
                filename="email body", text=manifest.body,
            ))
            for attachment in manifest.attachments:
                count += 1
                if attachment.problem or not attachment.blob_path or count > self.settings.max_documents:
                    issues.append(Issue(
                        code=attachment.problem or "document_limit",
                        detail=f"{attachment.filename}: preserved evidence requires manual handling",
                    ))
                    continue
                if self.settings.scan_required:
                    verdict = self.blobs.scan_status(attachment.blob_path)
                    if verdict not in {"No threats found", "Malicious"}:
                        pending = True
                        continue
                    if verdict == "Malicious":
                        issues.append(Issue(code="quarantined_document", detail=f"{attachment.filename}: malware verdict"))
                        continue
                fingerprint = digest(
                    attachment.sha256 or attachment.document_id, attachment.content_type,
                    PROCESSOR_VERSION, self.settings.document_endpoint,
                )
                cache = f"derived/{context.case_id}/document-cache/{fingerprint}"
                result_path = f"{cache}/layout.json"
                if self.blobs.exists(result_path):
                    result = get_json(self.blobs, result_path)
                else:
                    content = self.blobs.get(attachment.blob_path)
                    try:
                        plain = plain_attachment(content, attachment.content_type)
                    except UnicodeDecodeError:
                        issues.append(Issue(code="unreadable_text", detail=f"{attachment.filename}: invalid UTF-8 text"))
                        continue
                    if plain is not None:
                        result = {"content": plain, "pages": []}
                        put_json(self.blobs, result_path, result, immutable=True)
                    elif self.settings.mode == "local":
                        issues.append(Issue(code="local_ocr_unavailable", detail=f"{attachment.filename}: local fixtures support text; Azure OCR is not simulated"))
                        continue
                    elif attachment.content_type not in {
                        "application/pdf", "image/png", "image/jpeg", "image/tiff",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    }:
                        issues.append(Issue(code="unsupported_document", detail=f"{attachment.filename}: unsupported pilot format"))
                        continue
                    else:
                        operation_path = f"{cache}/operation.json"
                        if not self.blobs.exists(operation_path):
                            operation = self.reader.start(content)
                            put_json(self.blobs, operation_path, {"url": operation}, immutable=True)
                            pending = True
                            continue
                        operation = get_json(self.blobs, operation_path)["url"]
                        try:
                            response = self.reader.poll(operation)
                        except requests.HTTPError as error:
                            if error.response is None or error.response.status_code not in (404, 410):
                                raise
                            log.warning("Expired document operation is being resubmitted; case_id=%s document_id=%s", context.case_id, attachment.document_id)
                            put_json(self.blobs, operation_path, {"url": self.reader.start(content)})
                            pending = True
                            continue
                        if response.get("status") in {"notStarted", "running"}:
                            pending = True
                            continue
                        if response.get("status") != "succeeded":
                            issues.append(Issue(code="document_analysis_failed", detail=f"{attachment.filename}: analysis failed; check source readability"))
                            continue
                        result = response["analyzeResult"]
                        put_json(self.blobs, result_path, result, immutable=True)
                text = result.get("content", "")
                if not text.strip():
                    issues.append(Issue(code="no_readable_content", detail=f"{attachment.filename}: no text was extracted"))
                    continue
                pages = [
                    PageSpan(page=page["pageNumber"], start=span["offset"], end=span["offset"] + span["length"])
                    for page in result.get("pages", []) for span in page.get("spans", [])
                ]
                documents.append(EvidenceDocument(
                    document_id=attachment.document_id, message_key=manifest.message_key,
                    filename=attachment.filename, text=text, pages=pages,
                ))
        if not pending:
            put_json(self.blobs, output, {
                "documents": [document.model_dump() for document in documents],
                "issues": [issue.model_dump() for issue in issues],
            }, immutable=True)
        return {"pending": pending}

    def analyze(self, context: SessionContext) -> None:
        prefix = self._prefix(context)
        result_path = f"{prefix}/analysis-{digest(self.settings.openai_deployment, self.settings.mode)[:12]}.json"
        if self.blobs.exists(result_path):
            return
        source = get_json(self.blobs, f"{prefix}/documents.json")
        documents = [EvidenceDocument.model_validate(document) for document in source["documents"]]
        if sum(len(document.text) for document in documents) > self.settings.max_model_characters:
            analysis = ClaimAnalysis(
                classification=Classification(
                    lob="Unknown", case_type=CaseType.UNKNOWN, intent="unknown",
                    confidence=0, evidence=[], multiple_losses=False,
                ),
                fields=ExtractedFields(), review_reasons=["Evidence exceeds the pilot model-input limit; no evidence was silently truncated"],
            )
        else:
            analysis = self.analyzer.analyze(documents)
        put_json(self.blobs, result_path, analysis.model_dump(mode="json"), immutable=True)

    def finish(self, context: SessionContext) -> str:
        case, _ = self.service.get(context.case_id)
        if case.last_session == context.session_id and case.active_session is None:
            return case.status.value
        prefix = self._prefix(context)
        source = get_json(self.blobs, f"{prefix}/documents.json")
        documents = [EvidenceDocument.model_validate(document) for document in source["documents"]]
        analysis = ClaimAnalysis.model_validate(get_json(
            self.blobs, f"{prefix}/analysis-{digest(self.settings.openai_deployment, self.settings.mode)[:12]}.json",
        ))
        case_type, fields, issues, status = validate_case(
            case, analysis, documents, [Issue.model_validate(issue) for issue in source["issues"]],
        )
        attachments = [
            attachment for path in case.manifest_paths
            for attachment in Manifest.model_validate(get_json(self.blobs, path)).attachments
        ]
        bundle_path = f"derived/{context.case_id}/{context.session_id}/handoff.json"
        bundle = Handoff.model_validate(get_json(self.blobs, bundle_path)) if self.blobs.exists(bundle_path) else Handoff(
            case_id=case.id, session_id=context.session_id, evidence_version=case.evidence_version,
            case_type=case_type, classification=analysis.classification,
            classification_confirmed_by=case.classification_confirmed_by if case.classification_confirmed_revision == case.evidence_version else None,
            status=status, fields=fields, issues=issues, documents=attachments,
            policy_match="handler_confirmed" if case.policy_confirmed_revision == case.evidence_version else "unverified",
            source_manifests=case.manifest_paths,
            handler_corrections=case.corrections,
            documents_confirmed_by=case.documents_confirmed_by if case.documents_confirmed_revision == case.evidence_version else None,
            policy_confirmed_by=case.policy_confirmed_by if case.policy_confirmed_revision == case.evidence_version else None,
            assigned_to=case.assigned_to, history_url=f"/cases/{case.id}/events",
        )
        self.service.finish(context, {
            "case_type": case_type.value, "classification": analysis.classification.model_dump(mode="json"),
            "fields": {name: field.model_dump(mode="json") for name, field in fields.items()},
            "issues": [issue.model_dump() for issue in issues], "status": status.value,
        }, bundle.model_dump(mode="json"))
        return status.value
