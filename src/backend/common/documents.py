from pydantic import BaseModel, ConfigDict, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Citation(Model):
    document_id: str
    quote: str = Field(min_length=1, max_length=2000)


class Candidate(Model):
    value: str = Field(min_length=1, max_length=4000)
    confidence: float = Field(ge=0, le=1)
    evidence: list[Citation] = Field(min_length=1, max_length=8)


class PageSpan(Model):
    page: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(ge=0)


class EvidenceDocument(Model):
    document_id: str
    message_key: str
    filename: str
    text: str
    pages: list[PageSpan] = Field(default_factory=list)


class GroundedCitation(Model):
    document_id: str
    quote: str
    start: int
    end: int
    page: int | None = None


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