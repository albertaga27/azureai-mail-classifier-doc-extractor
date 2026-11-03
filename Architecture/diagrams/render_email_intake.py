"""Render the insurance prototype using the existing architecture drawing helpers."""

from pathlib import Path
import xml.etree.ElementTree as ET

import render_target as drawing


OUT_DIR = Path(__file__).resolve().parent.parent
NAME = "email-intake-target-architecture"
SVG_NS = "http://www.w3.org/2000/svg"
TITLE = "Email Intake: Insurance FNOL Case Preparation"


def configure():
    drawing.W, drawing.H = 2000, 1460
    drawing.LANE_TOP, drawing.LANE_BOTTOM = 220, 1180
    fonts = Path("/usr/share/fonts/truetype/dejavu")
    if (fonts / "DejaVuSans.ttf").exists():
        drawing.FONT_DIR = fonts
        drawing.FONT_FILES = {
            "regular": "DejaVuSans.ttf",
            "semibold": "DejaVuSans-Bold.ttf",
            "bold": "DejaVuSans-Bold.ttf",
            "mono": "DejaVuSansMono.ttf",
            "monobold": "DejaVuSansMono-Bold.ttf",
        }
        drawing.SANS = "'DejaVu Sans', 'Segoe UI', Arial, sans-serif"
        drawing.MONO = "'DejaVu Sans Mono', Consolas, monospace"


def draw_header(s):
    s.text(28, 35, "INSURANCE OPERATIONS / PROTOTYPE ARCHITECTURE", 11, "semibold", drawing.BLUE, spacing=1.2)
    s.text(28, 76, TITLE, 29, "bold", drawing.INK)
    s.text(
        28, 109,
        "Shared mailbox to Blob evidence, durable Python processing and a reviewable case bundle",
        14, fill=drawing.MUTED,
    )
    s.text(1972, 35, "MICROSOFT 365 + MICROSOFT AZURE", 11, "semibold", drawing.INK, anchor="end")
    s.text(1972, 108, "No agent framework / No MCP / No customer-system registration", 11, fill=drawing.MUTED, anchor="end")
    for x, label, color, dash in [
        (1390, "Workflow", drawing.BLUE, None),
        (1542, "Data / state", drawing.TEAL, None),
        (1717, "Human / exception", drawing.GRAY, "5 4"),
    ]:
        s.arrow([(x, 69), (x + 28, 69)], color=color, dash=dash, head=(7, 3.5))
        s.text(x + 38, 73, label, 11)

    s.rect(28, 145, 1944, 52, rx=10, fill=drawing.BANNER)
    s.section(48, 176, "CASE JOURNEY", drawing.BLUE, 10.5)
    for index, label in enumerate([
        "Receive", "Preserve", "Read evidence", "Classify + validate", "Review / resume",
    ]):
        x = 205 + index * 207
        s.polygon(
            [(x, 153), (x + 190, 153), (x + 204, 171), (x + 190, 189),
             (x, 189), (x + (12 if index else 0), 171)],
            "#FFFFFF", "#C7D9EE",
        )
        s.text(x + 105, 176, label, 11.5, "semibold", drawing.INK, anchor="middle")
    s.text(1950, 166, "Prototype stops at a case handoff bundle", 12, "semibold", drawing.INK, anchor="end")
    s.text(1950, 184, "Incomplete or uncertain cases remain visible for a handler", 10.5, fill=drawing.MUTED, anchor="end")


def draw_intake(s):
    s.lane(28, 328, "01", "INTAKE", "Shared mailbox intake", "Microsoft Graph / app-only access")
    s.card(44, 322, 268, 76, "Claim notifications", [
        "New mail, replies and documents",
        "One loss per case for the pilot",
    ], icon="m365-building-people", title_size=12, line_size=10)
    s.card(44, 438, 268, 106, "Exchange Online", [
        "One configured shared mailbox",
        "Folder-scoped intake",
        "Include messages without files",
    ], icon="m365-mail", title_size=12, line_size=10)
    s.card(44, 594, 268, 102, "Microsoft Graph", [
        "Messages, MIME and attachments",
        "Immutable IDs + reply headers",
        "Mailbox-scoped authorization",
    ], icon="m365-mail-alert", title_size=12, line_size=10)
    s.card(44, 744, 268, 142, "Python timer intake", [
        "Paginated delta, not unread polling",
        "Preserve original + normalize body",
        "Record every attachment outcome",
        "Commit cursor after durable intake",
    ], icon="python", kind="highlight", title_size=12, line_size=10)
    s.note(44, 924, 268, 116, "Replies are evidence, too", [
        "Known reply -> existing case",
        "Ambiguous or multi-loss -> review",
        "Never merge on subject alone",
        "Read status is not an acknowledgment",
    ])
    s.card(44, 1070, 268, 82, "Later: Graph notifications", [
        "Keep delta for reconciliation",
        "No webhook dependency in v1",
    ], kind="dashed", title_size=11.5, line_size=10)


def draw_handoff(s):
    s.lane(376, 712, "02", "EVIDENCE + HANDOFF", "Blob-first, recoverable intake", "Originals first / reference-only queue messages")
    s.frame(392, 322, 304, 242, "highlight")
    s.icon("storage-accounts", 408, 341, 30)
    s.text(450, 360, "Azure Blob Storage", 14, "semibold", drawing.INK)
    s.section(408, 394, "PRESERVED SOURCE EVIDENCE", drawing.BLUE, 9)
    for index, line in enumerate([
        "original.eml + email.json",
        "attachments / stable attachment ID",
        "Original name, MIME, size and SHA-256",
        "manifest.json written LAST",
    ]):
        s.text(408, 418 + index * 23, line, 10.5, "mono" if index in (0, 3) else "regular", max_width=272)
    s.text(408, 527, "No case trigger for individual attachments", 10, fill=drawing.MUTED, max_width=272)
    s.text(408, 545, "File problems stay explicit in the manifest", 10, fill=drawing.MUTED, max_width=272)
    s.card(392, 648, 304, 106, "case-work", [
        "Azure Storage Queue",
        "Manifest / command references only",
        "At-least-once; deduplicate receipts",
    ], title_style="mono", title_size=14, line_size=10.5, kind="highlight")
    s.card(392, 814, 304, 82, "case-work-poison", [
        "Exhausted delivery -> alert + replay",
        "Never silently discard intake",
    ], kind="dashed", title_style="mono", title_size=12, line_size=10.5)
    s.note(392, 946, 304, 94, "Pending work is persisted", [
        "Receipt + stable message/event keys",
        "Timer reconciliation retries dispatch",
        "Cosmos intake-index holds the ledger",
    ])
    s.note(392, 1070, 304, 82, "No cross-service transaction", [
        "Blob, Cosmos and queue can fail apart",
        "Replay pages / resend pending refs",
    ])


def draw_backend(s):
    s.lane(
        760, 1510, "03", "PYTHON BACKEND / AZURE FUNCTIONS",
        "FastAPI + Durable Functions", "One Function App / native triggers and plain-Python activity modules",
        icons=("python",),
    )
    s.card(778, 322, 714, 96, "FastAPI through ASGI", [
        "Authenticated case status, evidence, corrections and explicit retries",
        "Persist commands -> case-work queue; return 202, not a completed result",
    ], icon="python", title_size=15, line_size=11.5)
    s.badge(1467, 345, 6, drawing.GRAY)
    s.card(778, 458, 714, 88, "Queue-triggered case dispatcher", [
        "Correlate case -> deduplicated inbox -> Durable start / external event",
        "Conditional ownership + pending intents; one active lifecycle per case",
    ], icon="python", title_size=14, line_size=11)

    s.frame(778, 592, 714, 190, "highlight")
    s.icon("python", 796, 614, 34)
    s.text(845, 636, "Durable Functions: case lifecycle", 16, "semibold", drawing.INK)
    s.text(845, 660, "Case sessions in Cosmos / runtime checkpoints in the task hub", 11, fill=drawing.MUTED)
    x = 845
    for label in ("load evidence", "run stages", "gate", "wait / resume"):
        width = s.chip(x, 682, label, size=11, h=24)
        x += width + 25
    s.text(845, 735, "Bounded retries + durable timers + persisted events", 11.5, max_width=627)
    s.text(845, 758, "Deterministic control flow; all I/O and model calls run in activities", 10.8, max_width=627)

    s.frame(778, 828, 714, 172)
    s.section(794, 850, "PLAIN-PYTHON ACTIVITY MODULES / NO AGENT FRAMEWORK", drawing.MUTED, 9.5)
    s.card(794, 864, 332, 54, "Document reader", [
        "OCR + pages / spans / source regions",
    ], icon="python", title_size=11.5, line_size=9.5)
    s.card(1144, 864, 332, 54, "Claim classifier", [
        "LOB + case type + intent / Unknown",
    ], icon="python", title_size=11.5, line_size=9.5)
    s.card(794, 932, 332, 54, "Field extractor", [
        "Typed JSON + per-field provenance",
    ], icon="python", title_size=11.5, line_size=9.5)
    s.card(1144, 932, 332, 54, "Validation / review", [
        "Rules + missing data + conflicts",
    ], icon="python", title_size=11.5, line_size=9.5)

    s.card(778, 1048, 344, 104, "Handler review", [
        "Evidence, corrections and assignment",
        "Resume via API / matching badge 6",
        "API first; Streamlit client optional",
    ], icon="m365-people-team", title_size=13, line_size=10, kind="teal")
    s.badge(1097, 1069, 6, drawing.GRAY)
    s.card(1140, 1048, 352, 104, "Case handoff bundle", [
        "Fields + evidence + document inventory",
        "Missing items and decisions retained",
        "NOT a registered claim",
    ], icon="m365-clipboard-task-list", title_size=13, line_size=10, kind="teal")


def draw_services(s):
    s.lane(1560, 1972, "04", "AI + PERSISTENCE", "Azure services and case state", "Direct SDK calls / managed identity where supported")
    s.card(1578, 322, 376, 180, "Azure Cosmos DB", [
        "case-data /caseId",
        "Cases, sessions, inbox and audit events",
        "intake-index /key",
        "Receipts, correlation and delta cursors",
        "ETags + versions + conditional creates",
        "BUSINESS state, not the Durable task hub",
    ], icon="cosmos-db", title_size=14, line_size=10.2, kind="highlight")
    s.card(1578, 550, 376, 130, "Durable task-hub Storage", [
        "Separate Azure Storage account",
        "Tables + Queues + Blobs",
        "Replay history, timers and checkpoints",
        "Runtime state, not the case database",
    ], icon="storage-accounts", title_size=13, line_size=10.5)

    s.rect(1578, 728, 376, 286, rx=10, fill=drawing.AZURE_FILL, stroke=drawing.AZURE_STROKE)
    s.section(1594, 750, "AI SERVICES / NO HOSTED AGENT RUNTIME", drawing.BLUE, 9)
    s.card(1592, 766, 348, 98, "Document Intelligence", [
        "Layout + OCR + page/span evidence",
        "Persist operation ID; durable polling",
        "Raw layout JSON + markdown -> Blob",
    ], icon="document-intelligence", title_size=12, line_size=9.7)
    s.card(1592, 880, 348, 114, "Azure OpenAI", [
        "Direct Python SDK calls",
        "Schema-bound classification + fields",
        "Candidates and source references",
        "Never invent missing facts",
    ], icon="azure-openai", title_size=12.5, line_size=10)
    s.card(1578, 1048, 376, 104, "Versioned prototype rules", [
        "Pilot Motor types + Unknown / review",
        "Field, document and conflict checks",
        "Policy match stays unverified / manual",
    ], icon="m365-clipboard-task-list", title_size=12.5, line_size=10.2)


def draw_flows(s):
    s.arrow([(178, 398), (178, 438)])
    s.arrow([(178, 544), (178, 594)])
    s.arrow([(178, 696), (178, 744)])
    s.badge(178, 720, 1)
    s.arrow([(312, 814), (350, 814), (350, 443), (392, 443)])
    s.badge(350, 565, 2)

    s.arrow([(544, 564), (544, 648)])
    s.label(544, 607, "manifest committed, then enqueue", size=9.5, bg=drawing.LANE_FILL)
    s.arrow([(544, 754), (544, 814)], color=drawing.GRAY, dash="5 4")
    s.label(544, 785, "delivery failure", size=9.5, bg=drawing.LANE_FILL)
    s.arrow([(696, 701), (738, 701), (738, 502), (778, 502)])
    s.badge(738, 610, 3)

    s.arrow([(1136, 418), (1136, 458)])
    s.label(1136, 437, "via persisted command + case-work", size=9.5, bg=drawing.LANE_FILL)
    s.arrow([(1136, 546), (1136, 592)])
    s.arrow([(1136, 782), (1136, 828)])
    s.label(1136, 807, "activities / bounded document fan-out", size=9.5, bg=drawing.LANE_FILL)
    s.arrow([(1492, 900), (1578, 900)])
    s.badge(1535, 900, 4)
    s.arrow([(1492, 502), (1540, 502), (1540, 412), (1578, 412)], color=drawing.TEAL)
    s.badge(1540, 455, 5, drawing.TEAL)
    s.arrow([(1492, 650), (1578, 650)], color=drawing.TEAL)
    s.arrow([(1578, 1100), (1530, 1100), (1530, 974), (1492, 974)], color=drawing.TEAL)
    s.arrow([(950, 1000), (950, 1048)], color=drawing.GRAY, dash="5 4")
    s.arrow([(1316, 1000), (1316, 1048)], color=drawing.TEAL)
    s.label(950, 1024, "needs information / review", size=9, bg=drawing.LANE_FILL)
    s.label(1316, 1024, "ready for handoff", size=9, bg=drawing.LANE_FILL)


def draw_guardrails(s):
    s.rect(28, 1204, 1944, 104, rx=12, fill=drawing.BAND, stroke=drawing.LANE_STROKE)
    s.section(48, 1234, "SHARED GUARDRAILS", drawing.BLUE, 10)
    s.text(48, 1258, "All components", 10.5, fill=drawing.MUTED)
    for x, icon, title, lines in [
        (264, "entra-id", "Identity and secrets", [
            "Entra API auth / mailbox-scoped Graph",
            "Managed identity + RBAC / Key Vault",
        ]),
        (700, "defender-for-cloud", "Untrusted documents", [
            "Limits + explicit quarantine / scan gate",
            "Real customer mail requires enforced scanning",
        ]),
        (1170, "application-insights", "Observable and recoverable", [
            "Case/session correlation / redacted logs",
            "Retry exhaustion + poison-work alerts",
        ]),
        (1604, "m365-person", "Human accountability", [
            "No silent closure / no auto-send",
            "No claim registration in this prototype",
        ]),
    ]:
        s.icon(icon, x, 1234, 30)
        s.text(x + 44, 1235, title, 11.5, "semibold", drawing.INK)
        for index, line in enumerate(lines):
            s.text(x + 44, 1257 + index * 18, line, 9.5)

    s.rect(28, 1328, 1944, 76, rx=12, fill="#FFFFFF", stroke=drawing.LANE_STROKE)
    s.section(48, 1356, "SCOPE + ASSUMPTIONS", drawing.BLUE, 10)
    s.text(
        290, 1355,
        "First slice: one mailbox, agreed pilot Motor types, one loss per case, review API and a versioned handoff bundle.",
        11, max_width=1640,
    )
    s.text(
        290, 1379,
        "New evidence / handler decisions resume the same case. Detailed field rules need confirmation; policy match is not automated.",
        11, max_width=1640,
    )
    s.text(28, 1434, "Design draft / 2026-10-21 / logical flows, not a deployment inventory / no application changes", 10, fill=drawing.MUTED)
    s.text(1972, 1434, "Visual style and Microsoft/Python icons reused from the existing repository diagram", 10, fill=drawing.MUTED, anchor="end")


def build():
    configure()
    s = drawing.Svg(png=False)
    s.rect(0, 0, drawing.W, drawing.H, rx=0)
    draw_header(s)
    draw_intake(s)
    draw_handoff(s)
    draw_backend(s)
    draw_services(s)
    draw_flows(s)
    draw_guardrails(s)
    if s.warnings:
        raise ValueError("Diagram text overflow:\n" + "\n".join(s.warnings))
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ET.fromstring(s.render())
    root.find(f"{{{SVG_NS}}}title").text = TITLE
    description = ET.SubElement(root, f"{{{SVG_NS}}}desc")
    description.text = (
        "A four-lane insurance prototype: shared-mailbox Graph intake, preserved Blob evidence "
        "and reference queue, FastAPI plus Durable Functions with plain-Python activities, "
        "and Azure AI services with Cosmos business state and a separate Azure Storage task hub. "
        "Human decisions and replies resume cases; customer-system registration is excluded."
    )
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode")


def main():
    import cairosvg

    svg = build()
    svg_path = OUT_DIR / f"{NAME}.svg"
    png_path = OUT_DIR / f"{NAME}.png"
    svg_path.write_text(svg, encoding="utf-8")
    cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=str(png_path), scale=1.2)
    print(f"SVG: {svg_path}")
    print(f"PNG: {png_path}")
    print(f"Layout: {drawing.W} x {drawing.H}; all checked labels fit.")


if __name__ == "__main__":
    main()
