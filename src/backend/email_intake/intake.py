import hashlib
import re
from dataclasses import dataclass
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from .config import Settings
from .evidence import Blobs, get_json, put_json
from .models import Attachment, Manifest, WorkItem, digest, utcnow
from .queue import WorkQueue
from .store import INTAKE_INDEX, CommandError, Conflict, Store


class TextBody(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"br", "p", "div", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def plain_body(body: str, content_type: str) -> str:
    if content_type.lower() != "html":
        return body
    parser = TextBody()
    parser.feed(body)
    return "".join(parser.parts)


def message_references(headers: list[tuple[str, str]]) -> list[str]:
    return list(dict.fromkeys(
        reference for name, value in headers if name.casefold() in {"in-reply-to", "references"}
        for reference in re.findall(r"<[^<>\s]+>", value)
    ))


@dataclass(frozen=True)
class IncomingAttachment:
    source_id: str
    filename: str
    content_type: str
    content: bytes | None
    problem: str | None = None
    reported_size: int = 0


@dataclass(frozen=True)
class IncomingMessage:
    source_id: str
    internet_id: str
    conversation_id: str
    reply_to: list[str]
    sender: str
    subject: str
    received_at: str
    body: str
    original: bytes
    attachments: list[IncomingAttachment]


def parse_fixture(raw: bytes) -> IncomingMessage:
    message = BytesParser(policy=policy.default).parsebytes(raw)
    date_header = message.get("Date")
    if not date_header:
        raise CommandError("invalid_email", "Synthetic MIME requires a valid Date header", 422)
    try:
        received = parsedate_to_datetime(str(date_header))
    except (TypeError, ValueError) as error:
        raise CommandError("invalid_email", "Synthetic MIME has an invalid Date header", 422) from error
    if received.utcoffset() is None:
        raise CommandError("invalid_email", "The Date header must include a timezone", 422)
    body_part = message.get_body(preferencelist=("plain", "html"))
    body = str(body_part.get_content()) if body_part else ""
    content_type = "html" if body_part and body_part.get_content_subtype() == "html" else "text"
    attachments = []
    for index, part in enumerate(message.iter_attachments()):
        content = part.get_payload(decode=True)
        problem = None if isinstance(content, bytes) else "embedded_or_unreadable_attachment"
        attachments.append(IncomingAttachment(
            source_id=str(index), filename=part.get_filename() or f"attachment-{index}",
            content_type=part.get_content_type(), content=content if isinstance(content, bytes) else None,
            problem=problem,
        ))
    return IncomingMessage(
        source_id=hashlib.sha256(raw).hexdigest(), internet_id=str(message.get("Message-ID", "")),
        conversation_id="", reply_to=message_references(list(message.items())),
        sender=str(message.get("From", "")), subject=str(message.get("Subject", "")),
        received_at=received.isoformat(), body=plain_body(body, content_type),
        original=raw, attachments=attachments,
    )


class Intake:
    def __init__(self, settings: Settings, store: Store, blobs: Blobs, queue: WorkQueue):
        self.settings, self.store, self.blobs, self.queue = settings, store, blobs, queue

    def preserve(self, message: IncomingMessage, mailbox: str, synthetic: bool) -> str:
        mailbox_key = digest(self.settings.tenant_id, mailbox)
        key = digest(mailbox_key, message.source_id)
        prefix = f"raw/{mailbox_key}/{key}"
        manifest_path = f"{prefix}/manifest.json"
        self.blobs.put(f"{prefix}/original.eml", message.original, "message/rfc822", immutable=True)
        if self.blobs.exists(manifest_path):
            manifest = Manifest.model_validate(get_json(self.blobs, manifest_path))
        else:
            attachments = []
            for incoming in message.attachments:
                document_id = digest(key, incoming.source_id)
                safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", incoming.filename)[:150] or "attachment"
                path = f"{prefix}/attachments/{document_id}/{safe_name}"
                problem = incoming.problem
                content = incoming.content
                size = len(content) if content is not None else incoming.reported_size
                if size > self.settings.max_attachment_bytes:
                    problem = "attachment_size_limit"
                if content is not None:
                    self.blobs.put(path, content, incoming.content_type, immutable=True)
                attachments.append(Attachment(
                    document_id=document_id, filename=incoming.filename, content_type=incoming.content_type,
                    size=size, sha256=hashlib.sha256(content).hexdigest() if content is not None else None,
                    blob_path=path if content is not None else None, problem=problem,
                ))
            metadata = {
                "source_id": message.source_id, "internet_message_id": message.internet_id,
                "conversation_id": message.conversation_id, "reply_to": message.reply_to,
                "sender": message.sender, "subject": message.subject, "body": message.body,
                "received_at": message.received_at,
            }
            put_json(self.blobs, f"{prefix}/email.json", metadata, immutable=True)
            manifest = Manifest(
                message_key=key, mailbox_key=mailbox_key, source_message_id=message.source_id,
                internet_message_id=message.internet_id, conversation_id=message.conversation_id,
                reply_to=message.reply_to, subject=message.subject, sender=message.sender,
                received_at=message.received_at, original_path=f"{prefix}/original.eml",
                metadata_path=f"{prefix}/email.json", body=message.body,
                attachments=attachments, synthetic=synthetic,
            )
            put_json(self.blobs, manifest_path, manifest.model_dump(mode="json"), immutable=True)
        receipt = {
            "id": key, "key": key, "kind": "receipt", "manifest_path": manifest_path,
            "dispatch_pending": True, "case_id": None, "created_at": utcnow(),
        }
        try:
            self.store.create(INTAKE_INDEX, key, receipt)
        except Conflict:
            existing = self.store.get(INTAKE_INDEX, key, key)
            if existing is None or existing.body["manifest_path"] != manifest_path:
                raise
        self.queue.publish(WorkItem(kind="receipt", key=key))
        return key

    def reconcile(self) -> int:
        count = 0
        after = ""
        while True:
            receipts = self.store.scan(INTAKE_INDEX, "receipt", {"dispatch_pending": True}, after=after)
            for receipt in receipts:
                self.queue.publish(WorkItem(kind="receipt", key=receipt.body["key"]))
                count += 1
            if len(receipts) < 100:
                break
            after = receipts[-1].body["id"]
        return count
