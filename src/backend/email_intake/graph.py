import logging
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .config import Settings
from .intake import IncomingAttachment, IncomingMessage, Intake, message_references, plain_body
from .models import digest, utcnow
from .store import INTAKE_INDEX, Conflict, Store


log = logging.getLogger(__name__)


class GraphIntake:
    def __init__(self, settings: Settings, credential: Any, store: Store, intake: Intake):
        self.settings, self.credential, self.store, self.intake = settings, credential, store, intake
        self.http = requests.Session()
        self.http.mount("https://", HTTPAdapter(max_retries=Retry(
            total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods={"GET"}, respect_retry_after_header=True,
        )))
        self.base = f"https://graph.microsoft.com/v1.0/users/{quote(settings.mailbox, safe='')}"

    @staticmethod
    def _validate_url(url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com" or not parsed.path.startswith("/v1.0/"):
            raise ValueError("Graph continuation URL is outside Microsoft Graph")

    def _get(self, url: str) -> requests.Response:
        self._validate_url(url)
        token = self.credential.get_token("https://graph.microsoft.com/.default").token
        response = self.http.get(url, headers={
            "Authorization": f"Bearer {token}", "Prefer": 'IdType="ImmutableId", outlook.body-content-type="text"',
        }, timeout=45, allow_redirects=False)
        response.raise_for_status()
        return response

    def _message(self, message_id: str) -> IncomingMessage:
        url = f"{self.base}/messages/{quote(message_id, safe='')}"
        metadata = self._get(url + "?$select=id,subject,from,receivedDateTime,body,internetMessageId,conversationId,internetMessageHeaders").json()
        original = self._get(url + "/$value").content
        attachments: list[IncomingAttachment] = []
        next_url = url + "/attachments"
        while next_url:
            page = self._get(next_url).json()
            for attachment in page.get("value", []):
                kind = attachment.get("@odata.type", "")
                content = None
                problem = None
                if kind == "#microsoft.graph.fileAttachment":
                    try:
                        content = self._get(url + f"/attachments/{quote(attachment['id'], safe='')}/$value").content
                    except requests.HTTPError as error:
                        if error.response is not None and error.response.status_code in (404, 410):
                            problem = "attachment_unavailable"
                        else:
                            raise
                else:
                    problem = "linked_or_embedded_attachment_requires_review"
                attachments.append(IncomingAttachment(
                    source_id=attachment["id"], filename=attachment.get("name", "attachment"),
                    content_type=attachment.get("contentType", "application/octet-stream"),
                    content=content, problem=problem, reported_size=attachment.get("size", 0),
                ))
            next_url = page.get("@odata.nextLink", "")
        return IncomingMessage(
            source_id=metadata["id"], internet_id=metadata.get("internetMessageId", ""),
            conversation_id=metadata.get("conversationId", ""),
            reply_to=message_references([(item["name"], item["value"]) for item in metadata.get("internetMessageHeaders", [])]),
            sender=metadata.get("from", {}).get("emailAddress", {}).get("address", ""),
            subject=metadata.get("subject", ""), received_at=metadata["receivedDateTime"],
            body=plain_body(metadata.get("body", {}).get("content", ""), metadata.get("body", {}).get("contentType", "text")),
            original=original, attachments=attachments,
        )

    def poll(self, max_pages: int = 10) -> int:
        if not self.settings.mailbox_enabled:
            return 0
        key = digest("cursor", self.settings.tenant_id, self.settings.mailbox, self.settings.folder)
        cursor = self.store.get(INTAKE_INDEX, key, key)
        if cursor and cursor.body["cutover"] != self.settings.cutover:
            raise ValueError("Changing the mailbox cutover requires an explicit new intake checkpoint")
        initial_url = (
            f"{self.base}/mailFolders/{quote(self.settings.folder, safe='')}/messages/delta"
            "?$select=id,receivedDateTime&$top=100&changeType=created"
        )
        url = cursor.body["url"] if cursor else initial_url
        cutover = datetime.fromisoformat(self.settings.cutover.replace("Z", "+00:00"))
        count = 0
        for _ in range(max_pages):
            try:
                response = self._get(url)
            except requests.HTTPError as error:
                if error.response is None or error.response.status_code != 410 or cursor is None:
                    raise
                log.warning("Expired Graph cursor; rebootstrap will deduplicate preserved evidence")
                self.store.replace(INTAKE_INDEX, key, {
                    **cursor.body, "url": initial_url, "last_rebootstrap_at": utcnow(),
                }, cursor.etag)
                cursor = self.store.get(INTAKE_INDEX, key, key)
                url = initial_url
                continue
            page = response.json()
            for item in page.get("value", []):
                if "@removed" in item:
                    continue
                received = datetime.fromisoformat(item["receivedDateTime"].replace("Z", "+00:00"))
                if received >= cutover:
                    self.intake.preserve(self._message(item["id"]), self.settings.mailbox, synthetic=False)
                    count += 1
            next_url = page.get("@odata.nextLink") or page.get("@odata.deltaLink")
            if not next_url:
                raise ValueError("Graph delta response has no continuation or final cursor")
            record = {"id": key, "key": key, "kind": "cursor", "url": next_url, "cutover": self.settings.cutover}
            if cursor:
                self.store.replace(INTAKE_INDEX, key, record, cursor.etag)
            else:
                try:
                    self.store.create(INTAKE_INDEX, key, record)
                except Conflict:
                    raise Conflict("Another intake worker advanced this mailbox cursor")
            cursor = self.store.get(INTAKE_INDEX, key, key)
            url = next_url
            if "@odata.deltaLink" in page:
                break
        return count
