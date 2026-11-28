import copy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest


ROOT = Path(__file__).resolve().parents[1]
ENABLED = os.getenv("CLAIMS_DOCKER_TESTS", "false").lower() == "true"
pytestmark = pytest.mark.skipif(not ENABLED, reason="Set CLAIMS_DOCKER_TESTS=true to run isolated Docker integration tests")


def docker(*arguments, environment=None, timeout=120):
    result = subprocess.run(
        ["docker", *arguments], capture_output=True, text=True,
        env=environment, timeout=timeout,
    )
    assert result.returncode == 0, f"Docker operation failed: {result.stderr}"
    return result.stdout.strip()


@pytest.fixture(scope="module")
def image():
    assert shutil.which("docker"), "Docker CLI is required for container tests"
    docker("info", "--format", "{{.ServerVersion}}")
    selected = os.getenv("CLAIMS_DOCKER_IMAGE", "claims-advisory:dev")
    docker("image", "inspect", selected, "--format", "{{.Id}}")
    return selected


def wait_for(check, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except httpx.TransportError:
            pass
        threading.Event().wait(0.1)
    raise AssertionError("Container did not reach the expected state within the test deadline")


class ContainerApps:
    def __init__(self, selected):
        self.image = selected
        suffix = uuid.uuid4().hex[:12]
        self.volume = f"claims-test-data-{suffix}"
        self.containers = []
        self.clients = []
        self.environment = {**os.environ, "CLAIMS_LOCAL_API_TOKEN": secrets.token_urlsafe(32)}

    def start(self):
        docker("volume", "create", "--label", "claims-advisory-test=true", self.volume)
        docker(
            "run", "--rm", "--network", "none", "--user", "0:0",
            "--mount", f"type=volume,source={self.volume},target=/data",
            "--entrypoint", "python", self.image, "-c", "import os; os.chown('/data', 10001, 10001)",
        )
        self.intake_name, self.intake = self.launch("intake")
        self.engine_name, self.engine = self.launch("engine")
        return self

    def launch(self, role):
        name = f"{self.volume}-{role}"
        arguments = [
            "run", "--detach", "--name", name, "--label", "claims-advisory-test=true",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges:true",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=67108864",
            "--publish", "127.0.0.1::8080",
            "--mount", f"type=volume,source={self.volume},target=/data",
            "--mount", f"type=bind,source={ROOT / 'tests/fixtures/claim-evidence'},target=/evidence,readonly",
            "--env", "CLAIMS_MODE=local", "--env", "CLAIMS_MODEL_MODE=fixture",
            "--env", "CLAIMS_DATA_DIR=/data", "--env", "CLAIMS_EVIDENCE_DIR=/evidence",
            "--env", "CLAIMS_SYNTHETIC_ONLY=true", "--env", "CLAIMS_REQUIRE_LOCAL_TOKEN=true",
            "--env", "CLAIMS_LOCAL_API_TOKEN", "--env", f"CLAIMS_WORKER_ENABLED={'true' if role == 'engine' else 'false'}",
        ]
        if role == "intake":
            arguments.extend(["--entrypoint", "python", self.image, "-c", (
                "import uvicorn; from claim_assessment.api import create_app; "
                "uvicorn.run(create_app('intake'), host='0.0.0.0', port=8080, proxy_headers=False)"
            )])
        else:
            arguments.append(self.image)
        self.containers.append(name)
        docker(*arguments, environment=self.environment)
        client = self.client_for(name)
        wait_for(lambda: client.get("/health").status_code == 200)
        assert client.get("/health").json()["role"] == role
        return name, client

    def client_for(self, name):
        ports = json.loads(docker("inspect", name, "--format", "{{json .NetworkSettings.Ports}}"))
        port = ports["8080/tcp"][0]["HostPort"]
        client = httpx.Client(
            base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False,
            headers={"Authorization": f"Bearer {self.environment['CLAIMS_LOCAL_API_TOKEN']}"},
        )
        self.clients.append(client)
        return client

    def run_state(self, claim_id, run_id, expected="completed"):
        path = f"/claims/{claim_id}/runs/{run_id}"

        def reached():
            response = self.engine.get(path)
            assert response.status_code == 200
            record = response.json()
            if expected != "failed":
                assert record["state"] != "failed", record.get("error_code")
            return record if record["state"] == expected else None

        return wait_for(reached)

    def close(self):
        for client in self.clients:
            client.close()
        for name in reversed(self.containers):
            logs = subprocess.run(["docker", "logs", "--tail", "25", name], capture_output=True, text=True, timeout=30)
            print(f"Container {name}:\n{logs.stdout}{logs.stderr}")
            subprocess.run(["docker", "rm", "--force", name], capture_output=True, timeout=60)
        subprocess.run(["docker", "volume", "rm", self.volume], capture_output=True, timeout=60)


@pytest.fixture
def apps(image):
    applications = ContainerApps(image)
    try:
        yield applications.start()
    finally:
        applications.close()


@pytest.fixture
def catalog():
    return json.loads((ROOT / "tests/fixtures/claim-evidence/scenarios.json").read_text())


def test_container_is_nonroot_and_excludes_private_data_and_wheelhouse(image):
    result = docker("run", "--rm", "--network", "none", "--read-only", "--entrypoint", "python", image, "-c", (
        "import json, os; from pathlib import Path; "
        "from importlib.metadata import version; "
        "from importlib.util import find_spec; "
        "assert os.geteuid() == 10001; "
        "assert find_spec('pip') is None; "
        "assert not any(Path(path).exists() for path in "
        "['/app/.env','/app/.azure','/app/.claims-data','/app/tests','/app/function_app.py','/wheels']); "
        "assert not list(Path('/app').rglob('*.whl')); "
        "assert Path('/app/claim_assessment/api.py').exists(); "
        "assert Path('/app/shared/common/blobs.py').exists(); "
        "assert find_spec('email_intake') is None; "
        "print(json.dumps({'uid':os.geteuid(), 'langgraph':version('langgraph'), 'deepagents':version('deepagents')}))"
    ))
    assert json.loads(result)["uid"] == 10001


@pytest.mark.parametrize("role, expected", [
    ("intake", ["claims_http", "reconcile_claim_updates"]), ("simulator", ["claims_http"]),
])
def test_functions_roles_are_discovered_using_packaged_image_dependencies(image, role, expected):
    result = docker(
        "run", "--rm", "--network", "none", "--read-only",
        "--mount", f"type=bind,source={ROOT / 'src/claims/function_app.py'},target=/test-function-app.py,readonly",
        "--env", f"CLAIMS_FUNCTION_ROLE={role}", "--entrypoint", "python", image, "-c",
        "import json,runpy; module=runpy.run_path('/test-function-app.py'); print(json.dumps(sorted(function.get_function_name() for function in module['app'].get_functions())))",
    )
    assert json.loads(result) == expected


def test_container_auth_role_boundaries_and_request_limits(apps, catalog):
    with httpx.Client(base_url=str(apps.engine.base_url), timeout=10, trust_env=False) as anonymous:
        assert anonymous.get("/health").status_code == 200
        assert anonymous.get("/runs").status_code == 401
        assert anonymous.get("/runs", headers={"x-ms-client-principal": "forged"}).status_code == 401
    assert apps.engine.post("/claim-updates", json=catalog["initial"]).status_code == 404
    assert apps.intake.get("/runs").status_code == 404
    assert apps.engine.post("/simulator/events", json={"scenario": "initial"}).status_code == 404
    assert apps.intake.post("/claim-updates", content=b"x" * (512 * 1024 + 1)).status_code == 413
    assert apps.intake.post("/claim-updates", json={**catalog["initial"], "synthetic": False}).status_code == 403
    for name in apps.containers:
        assert docker("exec", name, "python", "-c", "import os; print(os.geteuid())") == "10001"
        assert docker("inspect", name, "--format", "{{.HostConfig.ReadonlyRootfs}}") == "true"


def test_container_workflow_review_restart_and_pending_update_recovery(apps, catalog):
    response = apps.intake.post("/claim-updates", json=catalog["initial"])
    assert response.status_code == 202
    accepted = response.json()
    claim_id, run_id = accepted["claim_id"], accepted["run_id"]
    assert apps.intake.post("/claim-updates", json=catalog["initial"]).json()["run_id"] == run_id
    apps.run_state(claim_id, run_id)
    base = f"/claims/{claim_id}/runs/{run_id}"
    draft = apps.engine.get(f"{base}/bundle").json()
    assert draft["versions"]["model"] == "deterministic-synthetic-fixture"
    assert draft["write_back_performed"] is False and draft["advisory_only"] is True
    assert draft["recommendations"] and draft["extracted_facts"]
    assert apps.engine.get(f"{base}/summary").status_code == 200
    assert apps.engine.get(f"{base}/documents/not-linked").status_code == 404
    assert apps.engine.get(f"{base}/documents/loss-report-v1").content == (
        ROOT / "tests/fixtures/claim-evidence/claims/DEMO-MOTOR-001/loss-report-v1.txt"
    ).read_bytes()
    review = {"event_id": "container-review-1", "expected_bundle_revision": 1, "note": "Synthetic container test", "actions": {
        action["action_id"]: {"decision": "approve", "note": "Evidence checked in isolated container test"}
        for action in draft["recommendations"]
    }}
    reviewed = apps.engine.post(f"{base}/reviews", json=review)
    assert reviewed.status_code == 200
    assert reviewed.json()["bundle_revision"] == 2
    assert apps.engine.post(f"{base}/reviews", json=review).json() == reviewed.json()
    docker("stop", "--time", "15", apps.engine_name)
    updated = apps.intake.post("/claim-updates", json=catalog["updated"])
    assert updated.status_code == 202 and updated.json()["state"] == "accepted"
    docker("start", apps.engine_name)
    apps.engine = apps.client_for(apps.engine_name)
    wait_for(lambda: apps.engine.get("/health").status_code == 200)
    newer_id = updated.json()["run_id"]
    completed = apps.run_state(claim_id, newer_id)
    assert apps.engine.get(base).json()["is_current"] is False
    assert apps.engine.post(f"{base}/reviews", json={**review, "event_id": "container-stale-review", "expected_bundle_revision": 2}).status_code == 412
    newer_base = f"/claims/{claim_id}/runs/{newer_id}"
    bundle = apps.engine.get(f"{newer_base}/bundle").content
    assert not any(action["title"] == "Request a repair estimate" for action in json.loads(bundle)["recommendations"])
    docker("restart", "--time", "15", apps.engine_name)
    apps.engine = apps.client_for(apps.engine_name)
    wait_for(lambda: apps.engine.get("/health").status_code == 200)
    assert apps.engine.get(f"{newer_base}/bundle").content == bundle
    assert apps.engine.get(newer_base).json()["attempts"] == completed["attempts"]
    assert apps.engine.get(f"{base}/bundle").json() == reviewed.json()


def test_container_concurrent_delivery_and_integrity_failure(apps, catalog):
    def deliver(index):
        payload = copy.deepcopy(catalog["initial"])
        payload["event_id"] = f"container-duplicate-{index}"
        return apps.intake.post("/claim-updates", json=payload)

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(deliver, range(6)))
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["run_id"] for response in responses}) == 1
    run = responses[0].json()
    apps.run_state(run["claim_id"], run["run_id"])
    assert len(apps.engine.get("/runs").json()["items"]) == 1
    tampered = copy.deepcopy(catalog["updated"])
    tampered["documents"][0]["sha256"] = "0" * 64
    rejected = apps.intake.post("/claim-updates", json=tampered)
    assert rejected.status_code == 202
    bad_run = rejected.json()
    record = apps.run_state(bad_run["claim_id"], bad_run["run_id"], "failed")
    assert record["error_code"] == "evidence_integrity_mismatch"
    assert not record["bundle_path"]