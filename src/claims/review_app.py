import os
import uuid

import requests
import streamlit as st

from common.review_client import request_api


st.set_page_config(page_title="Claim assessments", layout="wide")
st.header("Claim assessments")
api_url = st.sidebar.text_input("Assessment API", os.getenv("CLAIMS_API_URL", "http://127.0.0.1:8001")).rstrip("/")
token = st.sidebar.text_input("Assessment bearer token", type="password")
simulator_url = st.sidebar.text_input("Simulator API", os.getenv("CLAIMS_SIMULATOR_URL", api_url)).rstrip("/")
simulator_token = st.sidebar.text_input("Simulator bearer token", type="password")


def call(
    method: str, path: str, body: dict | None = None, simulator: bool = False,
    *, params: dict[str, str] | None = None,
) -> requests.Response:
    selected_token = simulator_token if simulator else token
    try:
        return request_api(method, simulator_url if simulator else api_url, path, body, token=selected_token, params=params)
    except (requests.RequestException, ValueError) as error:
        detail = error.response.text if isinstance(error, requests.RequestException) and error.response is not None else str(error)
        st.error(detail)
        st.stop()


health = call("GET", "/health").json()
st.caption(f"{health['mode'].upper()} / {health['model_mode'].upper()} / Advisory only")
if health["simulator_enabled"]:
    scenario = st.sidebar.selectbox("Synthetic update", ["initial", "duplicate", "updated", "out_of_order", "missing_document", "revision_conflict"])
    if st.sidebar.button("Emit update", icon=":material/send:"):
        result = call("POST", "/simulator/events", {"scenario": scenario}, simulator=True).json()
        st.sidebar.success(f"Accepted {result['run_id']}")
if st.sidebar.button("Refresh", icon=":material/refresh:"):
    st.rerun()
cursor = st.sidebar.text_input("Run cursor")
listing = call("GET", "/runs", params={"limit": "50", "after": cursor}).json()
runs = listing["items"]
if not runs:
    st.info("No assessments")
    st.stop()
st.dataframe([{
    "Claim": run["caseId"], "Claim revision": run["event"]["snapshot"]["revision"],
    "Evidence revision": run["event"]["evidence_revision"], "State": run["state"],
    "Bundle revision": run["bundle_revision"], "Run": run["id"],
} for run in runs], width="stretch", hide_index=True)
if listing["next_after"]:
    st.sidebar.code(listing["next_after"])
selected = st.selectbox("Assessment", runs, format_func=lambda run: f"{run['caseId']} / revision {run['event']['snapshot']['revision']} / {run['state']}")
base = f"/claims/{selected['caseId']}/runs/{selected['id']}"
current = call("GET", base).json()
if not current["is_current"]:
    st.warning("Superseded assessment")
if current["state"] == "failed":
    st.error(current["error_code"])
    reason = st.text_input("Retry reason")
    if st.button("Retry assessment", disabled=not reason.strip(), icon=":material/replay:"):
        key = f"retry-{current['id']}-{current['attempts']}"
        event_id = st.session_state.setdefault(key, str(uuid.uuid4()))
        call("POST", f"{base}/retry", {"event_id": event_id, "note": reason})
        st.rerun()
if not current["bundle_path"]:
    st.info(current["state"])
    st.stop()
bundle_response = call("GET", f"{base}/bundle")
bundle = bundle_response.json()
summary_response = call("GET", f"{base}/summary")
left, right = st.columns(2)
left.download_button("Download JSON", bundle_response.content, f"{bundle['run_id']}-v{bundle['bundle_revision']}.json", "application/json", icon=":material/download:")
right.download_button("Download summary", summary_response.content, f"{bundle['run_id']}-v{bundle['bundle_revision']}.md", "text/markdown", icon=":material/download:")
recommendations, evidence, assessments, history = st.tabs(["Recommendations", "Evidence", "Assessments", "Review"])
with recommendations:
    for action in bundle["recommendations"]:
        st.subheader(action["title"])
        st.write(action["rationale"])
        st.caption(f"{action['priority'].upper()} / {action['action_type']}")
        review = bundle["reviews"].get(action["action_id"])
        st.caption(f"Review: {review['decision'].upper()}" if review else "Review: PENDING")
        if review:
            st.write(review["note"])
        for citation in action["evidence"]:
            st.text(f"{citation['document_id']} / page {citation['page'] or 'n/a'} / {citation['start']}:{citation['end']}")
            st.text(citation["quote"])
    st.subheader("Limitations")
    for limitation in bundle["limitations"]:
        st.write(limitation)
with evidence:
    st.dataframe([{"Field": fact["field"], "Value": fact["value"]} for fact in bundle["extracted_facts"]], width="stretch", hide_index=True)
    for document in bundle["source_documents"]:
        st.text(f"{document['document_id']} / {document['content_type']}")
        if st.button("Fetch evidence", key=f"fetch-{bundle['run_id']}-{document['document_id']}", icon=":material/folder_open:"):
            result = call("GET", f"{base}/documents/{document['document_id']}")
            st.download_button("Download evidence", result.content, document["document_id"], key=f"download-{document['document_id']}", icon=":material/download:")
with assessments:
    for assessment in bundle["assessments"]:
        st.subheader(f"{assessment['specialist'].title()} / {assessment['status']}")
        st.write(assessment["summary"])
        for finding in assessment["findings"]:
            st.write(finding["statement"])
            for citation in finding["evidence"]:
                st.text(f"{citation['document_id']}: {citation['quote']}")
with history:
    st.json({"bundle_revision": bundle["bundle_revision"], "status": bundle["status"], "reviewed_by": bundle["reviewed_by"],
             "reviewed_at": bundle["reviewed_at"], "review_note": bundle["review_note"], "actions": bundle["reviews"]})
    with st.form(f"review-{bundle['run_id']}-{bundle['bundle_revision']}"):
        decisions = {}
        for action in bundle["recommendations"]:
            st.subheader(action["title"])
            key = action["action_id"]
            decision = st.selectbox("Decision", ["Not reviewed", "Approve", "Edit", "Reject"], key=f"decision-{key}")
            note = st.text_input("Action reason", key=f"note-{key}")
            title = st.text_input("Edited title", value=action["title"], key=f"title-{key}")
            rationale = st.text_area("Edited rationale", value=action["rationale"], key=f"rationale-{key}")
            decisions[key] = {"decision": decision.lower(), "note": note}
            if decision == "Edit":
                decisions[key].update(edited_title=title, edited_rationale=rationale)
        review_note = st.text_area("Review reason")
        submitted = st.form_submit_button("Publish reviewed bundle", disabled=not current["is_current"] or current["state"] != "completed")
    if submitted:
        if not review_note.strip() or any(value["decision"] == "not reviewed" or not value["note"].strip() for value in decisions.values()):
            st.error("Every recommendation requires a decision and reason")
        else:
            key = f"review-event-{bundle['run_id']}-{bundle['bundle_revision']}"
            event_id = st.session_state.setdefault(key, str(uuid.uuid4()))
            call("POST", f"{base}/reviews", {"event_id": event_id, "expected_bundle_revision": bundle["bundle_revision"], "actions": decisions, "note": review_note})
            st.rerun()