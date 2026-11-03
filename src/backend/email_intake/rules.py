import re
from datetime import date

from .models import (
    FIELD_NAMES, Case, CaseStatus, CaseType, ClaimAnalysis, EvidenceDocument, FieldName, FieldValue,
    GroundedCitation, Issue,
)


def normalize(value: str) -> str:
    return " ".join(value.strip().casefold().split())


def ground(document_id: str, quote: str, documents: list[EvidenceDocument]) -> GroundedCitation | None:
    document = next((item for item in documents if item.document_id == document_id), None)
    if document is None:
        return None
    start = document.text.find(quote)
    if start < 0 or document.text.find(quote, start + 1) >= 0:
        return None
    end = start + len(quote)
    page = next((span.page for span in document.pages if span.start <= start and end <= span.end), None)
    return GroundedCitation(document_id=document_id, quote=quote, start=start, end=end, page=page)


def validate_case(
    case: Case, analysis: ClaimAnalysis, documents: list[EvidenceDocument], file_issues: list[Issue],
) -> tuple[CaseType, dict[FieldName, FieldValue], list[Issue], CaseStatus]:
    issues = list(file_issues)
    classification = analysis.classification
    confirmed_type = case.classification_confirmed_revision == case.evidence_version
    case_type = case.manual_case_type or classification.case_type
    if case_type == CaseType.UNKNOWN or (not confirmed_type and classification.lob != "Motor"):
        issues.append(Issue(code="unknown_classification", detail="A handler must select a supported Motor case type"))
    if not confirmed_type:
        if classification.intent == "unknown":
            issues.append(Issue(code="unknown_intent", detail="Notification intent requires handler review"))
        if classification.confidence < 0.75:
            issues.append(Issue(code="classification_confidence", detail="Classification is below the provisional demo threshold"))
        if not classification.evidence or any(
            ground(citation.document_id, citation.quote, documents) is None for citation in classification.evidence
        ):
            issues.append(Issue(code="classification_evidence", detail="Classification lacks uniquely grounded supporting text"))
        if case.manual_case_type and case.manual_case_type != classification.case_type:
            issues.append(Issue(code="classification_conflict", detail="New evidence conflicts with the previous handler classification"))
    if classification.multiple_losses:
        issues.append(Issue(code="multiple_losses", detail="Multi-loss intake requires manual separation"))
    if case.correlation_issue:
        issues.append(Issue(code="correlation_review", detail=case.correlation_issue))
    issues.extend(Issue(code="model_review", detail=reason[:2000]) for reason in analysis.review_reasons)
    fields: dict[FieldName, FieldValue] = {}
    for name in FIELD_NAMES:
        candidates = analysis.fields.candidates(name)
        correction = case.corrections.get(name)
        current_confirmation = correction is not None and correction.evidence_version == case.evidence_version
        citations: list[GroundedCitation] = []
        valid_candidates = []
        for candidate in candidates:
            grounded = [ground(citation.document_id, citation.quote, documents) for citation in candidate.evidence]
            if any(citation is None for citation in grounded) or not any(
                normalize(candidate.value) in normalize(citation.quote) for citation in candidate.evidence
            ):
                if not current_confirmation:
                    issues.append(Issue(code="invalid_evidence", detail="A candidate cites absent or ambiguous source text", field=name))
            else:
                valid_candidates.append(candidate)
                citations.extend(citation for citation in grounded if citation is not None)
        distinct = {normalize(candidate.value) for candidate in valid_candidates}
        value = valid_candidates[0].value if valid_candidates else None
        if correction is not None:
            value = correction.value
            if correction.evidence_version != case.evidence_version and distinct - {normalize(value)}:
                issues.append(Issue(code="new_evidence_conflict", detail="New evidence differs from a retained handler value", field=name))
        elif len(distinct) > 1:
            value = None
            issues.append(Issue(code="conflicting_values", detail="Sources disagree; retain all candidates for review", field=name))
        elif any(candidate.confidence < 0.75 for candidate in valid_candidates):
            issues.append(Issue(code="field_confidence", detail="Field confidence is below the provisional demo threshold", field=name))
        if not value or not value.strip():
            issues.append(Issue(code="missing_field", detail=f"The provisional demo rule requires {name}", field=name))
        elif name == "loss_date":
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                issues.append(Issue(code="invalid_date", detail="Loss date must use YYYY-MM-DD", field=name))
            else:
                if parsed > date.today():
                    issues.append(Issue(code="future_loss_date", detail="Loss date is in the future", field=name))
        elif name == "vehicle_registration" and not re.fullmatch(r"[A-Za-z0-9 -]{2,30}", value):
            issues.append(Issue(code="invalid_vehicle_reference", detail="Vehicle registration has an invalid format", field=name))
        fields[name] = FieldValue(
            value=value, candidates=candidates, evidence=citations,
            confirmed_by=correction.actor if correction else None,
        )
    if case.documents_confirmed_revision != case.evidence_version:
        issues.append(Issue(code="documents_unconfirmed", detail="A handler must confirm documentary sufficiency for this evidence revision"))
    status = CaseStatus.READY if not issues else (
        CaseStatus.WAITING if all(issue.code in {"missing_field", "documents_unconfirmed"} for issue in issues)
        else CaseStatus.REVIEW
    )
    return case_type, fields, issues, status
