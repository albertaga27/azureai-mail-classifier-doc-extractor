import base64
import hashlib
import io
import json
import os
import re
import time
from urllib.parse import urlparse
from zipfile import ZipFile

from azure.identity import ManagedIdentityCredential
import requests


SERVICES = {"backend", "claimsintake", "claimssimulator"}


def deployment_packages(encoded: str) -> dict[str, bytes]:
    if len(encoded) > 4 * 1024 * 1024:
        raise ValueError("Function source packages exceed the deployment limit")
    payload = json.loads(base64.b64decode(encoded, validate=True))
    if set(payload) != SERVICES:
        raise ValueError("Only the three approved Function services may be published")
    packages = {}
    for service, artifact in payload.items():
        content = base64.b64decode(artifact["content"], validate=True)
        if hashlib.sha256(content).hexdigest() != artifact["sha256"]:
            raise ValueError("Function package integrity mismatch")
        with ZipFile(io.BytesIO(content)) as archive:
            for name in archive.namelist():
                parts = name.replace("\\", "/").split("/")
                if name.startswith(("/", "\\")) or ".." in parts or any(
                    part.startswith(".env") or part.startswith("local.settings") or part in {".venv", "node_modules", ".azure"}
                    for part in parts
                ):
                    raise ValueError("Function package contains a forbidden source path")
            if not {"function_app.py", "host.json", "requirements.txt"} <= set(archive.namelist()):
                raise ValueError("Function package is missing its required entry points")
        packages[service] = content
    return packages


def publish(service: str, host: str, package: bytes, credential, session, pause=time.sleep) -> None:
    if service not in SERVICES or not re.fullmatch(r"[a-z0-9-]+\.scm(?:\.[a-z0-9-]+)?\.azurewebsites\.net", host):
        raise ValueError("Function publishing target is outside the approved SCM boundary")
    origin = f"https://{host}"
    token = credential.get_token("https://management.azure.com/.default").token
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": "application/zip"}
    response = session.post(
        f"{origin}/api/publish?RemoteBuild=true", data=package, headers=headers,
        timeout=(30, 180), allow_redirects=False,
    )
    if response.status_code != 202:
        raise RuntimeError(f"{service} private publish rejected: HTTP {response.status_code}; response withheld")
    deployment_id = response.json()
    if not isinstance(deployment_id, str) or not re.fullmatch(r"[a-zA-Z0-9-]{1,128}", deployment_id):
        raise ValueError("Invalid private deployment identifier")
    deadline = time.monotonic() + 1200
    missing = 0
    while time.monotonic() < deadline:
        token = credential.get_token("https://management.azure.com/.default").token
        status = session.get(
            f"{origin}/api/deployments/{deployment_id}", headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=(30, 90), allow_redirects=False,
        )
        if status.status_code == 404 and missing < 3:
            missing += 1
            pause(2)
            continue
        if status.status_code not in {200, 202}:
            raise RuntimeError(f"{service} private publish status failed: HTTP {status.status_code}; response withheld")
        result = status.json()
        if result.get("status") == 4:
            print(f"Private Function publish succeeded: {service}")
            return
        if result.get("status") in {-1, 3, 5, 6}:
            raise RuntimeError(f"{service} private publish did not succeed; inspect its protected deployment logs")
        pause(5)
    raise TimeoutError(f"{service} private publish exceeded its deployment deadline")


def main() -> None:
    count = int(os.environ["FUNCTION_PACKAGE_CHUNK_COUNT"])
    if not 1 <= count <= 256:
        raise ValueError("Invalid Function package chunk count")
    packages = deployment_packages("".join(os.environ[f"FUNCTION_PACKAGE_CHUNK_{index}"] for index in range(count)))
    targets = json.loads(os.environ["FUNCTION_PUBLISH_TARGETS"])
    if {target["service"] for target in targets} != SERVICES:
        raise ValueError("Function deployment targets must match the approved services")
    with ManagedIdentityCredential(client_id=os.environ["AZURE_CLIENT_ID"]) as credential, requests.Session() as session:
        session.trust_env = False
        for target in targets:
            host = urlparse(f"https://{target['scmHostName']}").hostname
            publish(target["service"], host or "", packages[target["service"]], credential, session)


if __name__ == "__main__":
    main()