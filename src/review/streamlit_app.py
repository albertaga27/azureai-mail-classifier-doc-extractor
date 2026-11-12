import base64
import json
import os
import uuid

import requests
import streamlit as st

from common.review_client import request_api


st.set_page_config(page_title="Email intake case review", layout="wide")
st.title("Motor notification review")
st.caption("OD Repair / OD Theft prototype. No claim registration or customer email sending.")
api_url = st.sidebar.text_input("Case API URL", os.environ.get("EMAIL_INTAKE_API_URL", "http://127.0.0.1:8000")).rstrip("/")
token = st.sidebar.text_input("Bearer token (Entra in Azure; test token for local Durable)", type="password")


def call(method: str, path: str, body: dict | None = None, *, params: dict[str, str] | None = None) -> requests.Response:
    try:
        return request_api(method, api_url, path, body, token=token, params=params)
    except (requests.RequestException, ValueError) as error:
        detail = error.response.text if isinstance(error, requests.RequestException) and error.response is not None else str(error)
        st.error(f"API operation failed: {detail}")
        st.stop()


health = call("GET", "/health").json()
if health["mode"] == "local":
    st.warning(
        "Synthetic local mode: deterministic labeled-text fixtures and SQLite case state, not Azure AI or Cosmos DB. "
        + ("Durable Functions is the workflow runtime." if health.get("runtime") == "durable_functions" else "Run the local fixture worker separately; it is not Durable runtime emulation.")
    )
if health["synthetic_only"]:
    with st.expander("Submit a synthetic .eml fixture"):
        fixture = st.file_uploader("Email fixture", type=["eml"])
        approved = st.checkbox("I confirm this file contains synthetic data only")
        if st.button("Preserve fixture and queue intake", disabled=not fixture or not approved):
            if fixture is not None:
                result = call("POST", "/fixtures/messages", {
                    "raw_mime_base64": base64.b64encode(fixture.getvalue()).decode(), "synthetic": True,
                }).json()
                st.success(f"Accepted receipt {result['receipt_key']}; refresh after the worker processes it.")

page_after = st.sidebar.text_input("List cursor (optional)", "")
listing = call("GET", "/cases", params={"limit": "50", "after": page_after}).json()
cases = listing["items"]
st.dataframe([{
    "case_id": case["id"], "status": case["status"], "case_type": case["case_type"],
    "version": case["version"], "evidence_version": case["evidence_version"],
} for case in cases], use_container_width=True)
if listing["next_after"]:
    st.caption(f"Next list cursor: {listing['next_after']}")
if not cases:
    st.info("No cases yet. Submit a fixture and start the local worker, or wait for Azure processing.")
    st.stop()

selected = st.selectbox("Case", [case["id"] for case in cases])
case = call("GET", f"/cases/{selected}").json()
st.subheader(f"{case['case_type']} / {case['status']}")
st.write({"case_version": case["version"], "evidence_version": case["evidence_version"], "session": case["last_session"]})
with st.expander("Classification evidence and notification intent"):
    st.json(case.get("classification"))
st.dataframe([{"field": name, "value": field["value"], "confirmed_by": field["confirmed_by"]} for name, field in case["fields"].items()])
st.json(case["issues"])
with st.expander("Field evidence and competing values"):
    st.json(case["fields"])
with st.expander("Message and decision history"):
    st.json(call("GET", f"/cases/{selected}/events").json())
with st.expander("Email evidence"):
    for message in call("GET", f"/cases/{selected}/messages").json()["items"]:
        st.write({"subject": message["subject"], "sender": message["sender"], "received": message["received_at"]})
        st.text(message["body"])
        if st.button("Fetch original MIME", key=message["message_key"]):
            result = call("GET", f"/cases/{selected}/messages/{message['message_key']}/original")
            st.download_button("Save original email", result.content, "original.eml", key=f"mime-{message['message_key']}")
with st.expander("Processing sessions and audit"):
    st.json(call("GET", f"/cases/{selected}/sessions").json())
    st.json(call("GET", f"/cases/{selected}/audit").json())
with st.expander("Supporting documents"):
    for document in call("GET", f"/cases/{selected}/documents").json()["items"]:
        st.write({"filename": document["filename"], "problem": document["problem"], "document_id": document["document_id"]})
        if st.button(f"Fetch {document['filename']}", key=document["document_id"]):
            result = call("GET", f"/cases/{selected}/documents/{document['document_id']}")
            st.download_button("Save evidence", result.content, file_name=document["filename"], key=f"save-{document['document_id']}")

busy = bool(case["active_session"] or case["pending_events"])
with st.form("decision"):
    st.caption("Only non-empty field inputs are corrections. Decisions use the displayed version; stale changes are rejected.")
    corrections = {
        name: st.text_input(f"Correction: {name}", "")
        for name in ("policy_reference", "claimant_name", "vehicle_registration", "loss_date", "loss_description")
    }
    confirmed_type = st.selectbox("Classification confirmation", ["No change", "OD Repair", "OD Theft"])
    sufficient = st.checkbox("Confirm documentary sufficiency for this evidence revision")
    policy_confirmed = st.checkbox("Confirm policy match manually for this evidence revision")
    assigned_to = st.text_input("Handler assignment (optional)", case["assigned_to"] or "")
    note = st.text_area("Decision reason (required)", "")
    submitted = st.form_submit_button("Submit review decision", disabled=busy)
if submitted:
    if not note.strip():
        st.error("A decision reason is required.")
    else:
        call("POST", f"/cases/{selected}/decisions", {
            "event_id": str(uuid.uuid4()), "expected_version": case["version"],
            "corrections": {name: value for name, value in corrections.items() if value.strip()},
            "case_type": None if confirmed_type == "No change" else confirmed_type,
            "documents_sufficient": True if sufficient else None,
            "policy_match_confirmed": True if policy_confirmed else None,
            "assigned_to": assigned_to or None, "note": note,
        })
        st.success("Decision accepted for processing. Refresh after the worker completes it.")

retry_reason = st.text_input("Retry reason")
if st.button("Request processing retry", disabled=not retry_reason.strip()):
    call("POST", f"/cases/{selected}/retry", {
        "event_id": str(uuid.uuid4()), "expected_version": case["version"], "note": retry_reason,
    })
    st.success("Retry accepted.")
if case["bundle_path"]:
    bundle = call("GET", f"/cases/{selected}/handoff").json()
    st.download_button("Download versioned handoff bundle", json.dumps(bundle, indent=2), file_name=f"{selected}-handoff.json")
