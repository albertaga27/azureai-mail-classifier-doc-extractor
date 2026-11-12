import base64
import hashlib
import json
import os

from common.azure import create_credential
from common.blobs import AzureBlobs, Blobs

from .config import Settings
from .models import ClaimUpdate


def seed_payload(encoded: str, blobs: Blobs) -> int:
    if len(encoded) > 128 * 1024:
        raise ValueError("Synthetic seed payload exceeds the size limit")
    payload = json.loads(base64.b64decode(encoded, validate=True))
    if payload.get("synthetic_only") is not True:
        raise ValueError("Only explicitly synthetic evidence can be seeded")
    files = payload["files"]
    if not isinstance(files, list) or not 1 <= len(files) <= 10:
        raise ValueError("Invalid synthetic evidence file list")
    decoded = {}
    for entry in files:
        name = entry["name"]
        content = base64.b64decode(entry["content"], validate=True)
        if name in decoded or len(content) > 32 * 1024 or hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ValueError("Synthetic evidence integrity mismatch")
        decoded[name] = (content, entry["content_type"])
    if "scenarios.json" not in decoded:
        raise ValueError("The synthetic scenario catalog is required")
    catalog = json.loads(decoded["scenarios.json"][0])
    allowed = {"scenarios.json"}
    for value in catalog.values():
        update = ClaimUpdate.model_validate(value)
        if not update.synthetic or update.source != "simulator" or not update.snapshot.claim_id.startswith("DEMO-"):
            raise ValueError("Seed catalog contains a non-synthetic claim")
        for reference in update.documents:
            if reference.blob_name not in decoded or reference.content_type != "text/plain":
                raise ValueError("Only catalog-referenced synthetic text evidence may be seeded")
            content, content_type = decoded[reference.blob_name]
            if content_type != reference.content_type or hashlib.sha256(content).hexdigest() != reference.sha256:
                raise ValueError("Synthetic catalog evidence hash mismatch")
            allowed.add(reference.blob_name)
    if set(decoded) != allowed:
        raise ValueError("Seed payload contains evidence outside the synthetic catalog")
    for name, (content, content_type) in decoded.items():
        blobs.put(name, content, content_type, immutable=True)
    return len(decoded)


def main() -> None:
    settings = Settings.from_env()
    if settings.mode != "azure" or not settings.synthetic_only:
        raise ValueError("Azure evidence seeding requires synthetic-only Azure mode")
    with create_credential(settings.client_id) as credential:
        source = AzureBlobs(settings.storage_account, settings.evidence_container, credential)
        try:
            count = seed_payload(os.environ["CLAIMS_SEED_PAYLOAD"], source)
        finally:
            source.close()
    print(f"Seeded {count} hash-verified synthetic evidence objects; scan verdicts remain service-owned.")


if __name__ == "__main__":
    main()