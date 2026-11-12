import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Protocol

from .exceptions import Conflict, NotFound


class Blobs(Protocol):
    def put(self, path: str, content: bytes, content_type: str, immutable: bool = False) -> None: ...
    def get(self, path: str) -> bytes: ...
    def exists(self, path: str) -> bool: ...
    def scan_status(self, path: str) -> str: ...


def put_json(blobs: Blobs, path: str, value: Any, immutable: bool = False) -> None:
    blobs.put(path, json.dumps(value, ensure_ascii=True).encode(), "application/json", immutable)


def get_json(blobs: Blobs, path: str) -> Any:
    return json.loads(blobs.get(path))


class FileBlobs:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, path: str) -> Path:
        result = (self.root / path).resolve()
        if result == self.root or self.root not in result.parents:
            raise ValueError("Evidence path must stay inside the evidence directory")
        return result

    def put(self, path: str, content: bytes, content_type: str, immutable: bool = False) -> None:
        target = self._path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
        temporary = Path(handle.name)
        try:
            with handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            if not immutable:
                temporary.replace(target)
                return
            try:
                os.link(temporary, target)
            except FileExistsError:
                if target.read_bytes() != content:
                    raise Conflict("An immutable evidence object already has different content")
        finally:
            temporary.unlink(missing_ok=True)

    def get(self, path: str) -> bytes:
        try:
            return self._path(path).read_bytes()
        except FileNotFoundError as error:
            raise NotFound("Evidence not found") from error

    def exists(self, path: str) -> bool:
        return self._path(path).is_file()

    def scan_status(self, path: str) -> str:
        return "synthetic_local_fixture"


class AzureBlobs:
    def __init__(self, account: str, container: str, credential: Any, connection: str = ""):
        from azure.storage.blob import BlobServiceClient

        self.client = (
            BlobServiceClient.from_connection_string(connection) if connection
            else BlobServiceClient(f"https://{account}.blob.core.windows.net", credential=credential)
        )
        self.container = self.client.get_container_client(container)

    def put(self, path: str, content: bytes, content_type: str, immutable: bool = False) -> None:
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import ContentSettings

        blob = self.container.get_blob_client(path)
        try:
            blob.upload_blob(content, overwrite=not immutable, content_settings=ContentSettings(content_type=content_type))
        except ResourceExistsError:
            if hashlib.sha256(blob.download_blob().readall()).digest() != hashlib.sha256(content).digest():
                raise Conflict("Immutable evidence content differs")

    def get(self, path: str) -> bytes:
        from azure.core.exceptions import ResourceNotFoundError

        try:
            return self.container.get_blob_client(path).download_blob().readall()
        except ResourceNotFoundError as error:
            raise NotFound("Evidence not found") from error

    def exists(self, path: str) -> bool:
        return self.container.get_blob_client(path).exists()

    def scan_status(self, path: str) -> str:
        return self.container.get_blob_client(path).get_blob_tags().get("Malware Scanning scan result", "pending")

    def close(self) -> None:
        self.client.close()