from contextlib import closing
from dataclasses import replace
from email.message import EmailMessage
from pathlib import Path

import pytest

from email_intake.config import Settings
from email_intake.intake import parse_fixture
from email_intake.resources import build_resources
from email_intake.worker import tick


FIELDS = {
    "policy_reference": "DEMO-MOTOR-100",
    "claimant_name": "Synthetic Driver",
    "vehicle_registration": "DEMO 123",
    "loss_date": "2026-01-15",
    "loss_description": "Synthetic damage to the front bumper",
}


def mime(
    message_id: str = "first", reply_to: str = "", fields: dict | None = None,
    case_type: str = "OD Repair", attachment: bool = True,
) -> bytes:
    message = EmailMessage()
    message["From"] = "Synthetic Driver <driver@synthetic.invalid>"
    message["To"] = "claims@synthetic.invalid"
    message["Date"] = "Thu, 15 Jan 2026 12:00:00 +0000"
    message["Message-ID"] = f"<{message_id}@synthetic.invalid>"
    message["Subject"] = "Synthetic Motor notification"
    if reply_to:
        message["In-Reply-To"] = f"<{reply_to}@synthetic.invalid>"
    text = f"case_type: {case_type}\n" + "\n".join(f"{name}: {value}" for name, value in (FIELDS if fields is None else fields).items())
    if attachment:
        message.set_content("Please read the attached synthetic loss report.")
        message.add_attachment(text.encode(), maintype="text", subtype="plain", filename="report.txt")
        message.set_boundary(f"synthetic-{message_id}")
    else:
        message.set_content(text)
    return message.as_bytes()


@pytest.fixture
def resources(tmp_path: Path):
    with closing(build_resources(replace(Settings(), data_dir=tmp_path))) as resource:
        yield resource


def ingest(resources, raw: bytes | None = None) -> str:
    key = resources.intake.preserve(parse_fixture(raw or mime()), "synthetic-fixtures", synthetic=True)
    tick(resources)
    return resources.store.get("intake-index", key, key).body["case_id"]
