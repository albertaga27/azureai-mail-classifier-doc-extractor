import logging
import threading
import time
import uuid
from functools import partial
from typing import Any, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langchain_core.runnables import RunnableConfig
from langsmith import tracing_context

from common.blobs import Blobs, put_json
from common.documents import normalize
from common.exceptions import Conflict

from .agents import Assessors
from .evidence import EvidenceReader, grounded
from .models import (
    PROCESSOR_VERSION, PROMPT_VERSION, RULE_VERSION, Advice, Assessment, Bundle, ClaimUpdate,
    EvidenceText, Recommendation, SpecialistName, fingerprint,
)
from .service import ClaimService


log = logging.getLogger("claim_assessment")


class State(TypedDict):
    event: dict[str, Any]
    generated_at: str
    versions: dict[str, str]
    documents: list[dict[str, Any]]
    issues: list[str]
    pending: bool
    poll_count: int
    assessments: list[dict[str, Any]]
    advice: dict[str, Any]
    bundle: dict[str, Any]


def summary(bundle: Bundle) -> str:
    lines = [
        f"# Next Best Actions: {bundle.claim.claim_id}", "",
        f"Run: {bundle.run_id} | Claim revision: {bundle.claim.revision} | Evidence revision: {bundle.evidence_revision}",
        f"Bundle revision: {bundle.bundle_revision} | Status: {bundle.status}",
        "Advisory only. No claim-system write-back or external action has been performed.", "",
    ]
    for action in bundle.recommendations:
        review = bundle.reviews.get(action.action_id)
        lines.extend([f"## {action.title}", action.rationale, f"Priority: {action.priority}; human approval required."])
        for citation in action.evidence:
            lines.append(f"Evidence: {citation.document_id}, page {citation.page or 'n/a'}, characters {citation.start}-{citation.end}: {citation.quote}")
        if review:
            lines.append(f"Review: {review.decision}. {review.note}")
        lines.append("")
    lines.extend(["## Limitations", *[f"- {limitation}" for limitation in bundle.limitations]])
    return "\n".join(lines) + "\n"


class Engine:
    def __init__(self, service: ClaimService, reader: EvidenceReader, assessors: Assessors, artifacts: Blobs, checkpointer: BaseCheckpointSaver):
        self.service, self.reader, self.assessors, self.artifacts = service, reader, assessors, artifacts
        builder = StateGraph(State)
        builder.add_node("read_evidence", self.read)
        previous = "read_evidence"
        for specialist in ("classification", "fraud", "recovery", "weather"):
            builder.add_node(specialist, partial(self.assess, specialist))
            if previous != "read_evidence":
                builder.add_edge(previous, specialist)
            previous = specialist
        builder.add_node("compose", self.compose)
        builder.add_node("ground_and_bundle", self.bundle)
        builder.add_edge(START, "read_evidence")
        builder.add_conditional_edges("read_evidence", lambda state: "read_evidence" if state["pending"] else "classification")
        builder.add_edge("weather", "compose")
        builder.add_edge("compose", "ground_and_bundle")
        builder.add_edge("ground_and_bundle", END)
        self.graph = builder.compile(checkpointer=checkpointer)

    @property
    def versions(self) -> dict[str, str]:
        return {
            "processor": PROCESSOR_VERSION, "prompt": PROMPT_VERSION, "rules": RULE_VERSION,
            "model": self.assessors.model_name,
            "configuration": fingerprint({
                "model_mode": self.service.settings.model_mode,
                "model_endpoint": self.service.settings.openai_endpoint,
                "model_api_version": self.service.settings.openai_api_version,
                "model_reasoning_effort": self.service.settings.openai_reasoning_effort,
                "ocr_endpoint": self.service.settings.document_endpoint,
            }),
        }

    def read(self, state: State) -> dict[str, Any]:
        count = state.get("poll_count", 0)
        if count >= 120:
            raise TimeoutError("Evidence scan or OCR did not complete within the polling limit")
        if count:
            time.sleep(self.service.settings.poll_seconds)
        return {**self.reader.read(ClaimUpdate.model_validate(state["event"])), "poll_count": count + 1}

    def assess(self, specialist: SpecialistName, state: State) -> dict[str, Any]:
        documents = [EvidenceText.model_validate(document) for document in state["documents"]]
        assessment = self.assessors.assess(specialist, ClaimUpdate.model_validate(state["event"]), documents)
        issues = list(state["issues"])
        findings = []
        for finding in assessment.findings:
            citations = [grounded(citation, documents) for citation in finding.evidence]
            if any(citation is None for citation in citations):
                issues.append(f"ungrounded_finding:{specialist}")
                assessment.status = "needs_review"
            else:
                finding.evidence = [citation for citation in citations if citation is not None]
                findings.append(finding)
        assessment.findings = findings
        facts = []
        for fact in assessment.extracted_facts:
            citations = [grounded(citation, documents) for citation in fact.evidence]
            if any(citation is None for citation in citations) or not any(
                normalize(fact.value) in normalize(citation.quote) for citation in citations if citation is not None
            ):
                issues.append(f"ungrounded_fact:{fact.field}")
                assessment.status = "needs_review"
                continue
            fact.evidence = [citation for citation in citations if citation is not None]
            facts.append(fact)
        assessment.extracted_facts = facts
        return {"assessments": [*state.get("assessments", []), assessment.model_dump()], "issues": issues}

    def compose(self, state: State) -> dict[str, Any]:
        advice = self.assessors.compose(
            ClaimUpdate.model_validate(state["event"]),
            [EvidenceText.model_validate(document) for document in state["documents"]],
            [Assessment.model_validate(assessment) for assessment in state["assessments"]],
        )
        return {"advice": advice.model_dump()}

    def bundle(self, state: State) -> dict[str, Any]:
        update = ClaimUpdate.model_validate(state["event"])
        documents = [EvidenceText.model_validate(document) for document in state["documents"]]
        advice = Advice.model_validate(state["advice"])
        issues, actions = list(state["issues"]), []
        for index, action in enumerate(advice.recommendations):
            citations = [grounded(citation, documents) for citation in action.evidence]
            if any(citation is None for citation in citations) or (not citations and action.action_type not in {"manual_review", "request_evidence"}):
                issues.append(f"ungrounded_action:{index}")
                continue
            action.evidence = [citation for citation in citations if citation is not None]
            action.action_id = "nba-" + fingerprint([update.run_id, index, action.action_type])[:24]
            actions.append(action)
        if not actions:
            actions = [Recommendation(
                action_id="nba-" + fingerprint([update.run_id, "manual-review"])[:24],
                action_type="manual_review", title="Review unsupported or incomplete recommendations",
                rationale="The application could not ground the generated recommendations in the supplied evidence",
            )]
        assessments = [Assessment.model_validate(item) for item in state["assessments"]]
        limitations = list(dict.fromkeys([
            *advice.limitations, *issues,
            *[f"{item.specialist}:{item.status}: {item.summary}" for item in assessments if item.status != "complete"],
            "Recommendations do not establish coverage, payment, fraud guilt or liability",
        ]))
        bundle = Bundle(
            run_id=update.run_id, event_id=update.event_id, correlation_id=update.correlation_id,
            claim=update.snapshot, evidence_revision=update.evidence_revision, source_documents=update.documents,
            generated_at=state["generated_at"], versions=state["versions"],
            assessments=assessments, extracted_facts=[fact for item in assessments for fact in item.extracted_facts],
            recommendations=actions, limitations=limitations,
        )
        return {"bundle": bundle.model_dump(mode="json")}

    def run(self, claim_id: str, run_id: str) -> bool:
        owner = uuid.uuid4().hex
        if not self.service.acquire(claim_id, run_id, owner):
            return False
        stopped, lost = threading.Event(), threading.Event()

        def renew():
            while not stopped.wait(max(0.1, self.service.settings.lease_seconds / 3)):
                try:
                    self.service.renew(claim_id, owner)
                except Exception:
                    lost.set()
                    return

        heartbeat = threading.Thread(target=renew, daemon=True)
        heartbeat.start()
        try:
            record = self.service.get(claim_id, run_id).body
            config: RunnableConfig = {"configurable": {"thread_id": run_id}, "recursion_limit": 140}
            checkpoint = self.graph.get_state(config)
            if checkpoint.values and checkpoint.values.get("versions") != self.versions:
                raise ValueError("execution_configuration_changed")
            initial: State | None = None if checkpoint.values else {
                "event": record["event"], "generated_at": record["created_at"], "documents": [], "issues": [],
                "pending": False, "poll_count": 0, "assessments": [], "advice": {}, "bundle": {}, "versions": self.versions,
            }
            with tracing_context(enabled=False):
                result = self.graph.invoke(initial, config, durability="sync")
            if lost.is_set():
                raise Conflict("Assessment ownership was lost")
            bundle = Bundle.model_validate(result["bundle"])
            prefix = f"bundles/{claim_id}/{run_id}/revision-1"
            put_json(self.artifacts, f"{prefix}/bundle.json", bundle.model_dump(mode="json"), immutable=True)
            self.artifacts.put(f"{prefix}/summary.md", summary(bundle).encode(), "text/markdown", immutable=True)
            self.service.finish(claim_id, run_id, owner, f"{prefix}/bundle.json")
            log.info("Assessment completed; claim_id=%s run_id=%s", claim_id, run_id)
            return True
        except Exception as error:
            code = str(error) if str(error) in {"evidence_integrity_mismatch", "execution_configuration_changed"} else "assessment_failed"
            self.service.fail(claim_id, run_id, owner, code)
            log.warning("Assessment failed; claim_id=%s run_id=%s code=%s", claim_id, run_id, code)
            raise
        finally:
            stopped.set()
            heartbeat.join()

    def tick(self) -> int:
        count = 0
        for run in self.service.pending():
            try:
                count += int(self.run(run["caseId"], run["id"]))
            except Exception:
                continue
        return count