"""Render the current (as-is) architecture diagram as PNG and self-contained SVG.

The target diagram is drawn by render_target.py.

Requires Graphviz (`dot` on PATH) and `pip install diagrams`. Run from anywhere:
    python Architecture/diagrams/generate_diagrams.py
"""

import base64
import html
import re
from pathlib import Path

import diagrams
from diagrams import Cluster, Diagram, Edge, Node
from diagrams.azure.aimachinelearning import AzureOpenai, FormRecognizers, Language
from diagrams.azure.storage import BlobStorage
from diagrams.generic.storage import Storage
from diagrams.onprem.client import Users
from diagrams.programming.language import Python

RESOURCES = Path(diagrams.__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
OUT_DIR = HERE.parent
MAILBOX_ICON = HERE / "icons" / "mailbox.png"

RED = "#C62828"
GREY = "#4B5563"
GRAPH_ATTR = {
    "fontsize": "22",
    "fontcolor": "#111827",
    "pad": "0.5",
    "nodesep": "0.5",
    "ranksep": "1.1",
    "splines": "spline",
    "labelloc": "t",
}
EDGE_ATTR = {"fontsize": "10", "fontcolor": "#374151", "color": "#6B7280"}


def _esc(text):
    return html.escape(text, quote=False)


def _lines(lines, color):
    return [f'<FONT POINT-SIZE="10" COLOR="{color}">{_esc(line)}</FONT>' for line in lines]


def icon(source, title, *lines, gaps=(), size=56):
    """Icon above text; `source` is a diagrams node class or a PNG path, `gaps` render in red."""
    image = source if isinstance(source, Path) else RESOURCES / source._icon_dir / source._icon
    cells = [f'<TD FIXEDSIZE="TRUE" WIDTH="{size}" HEIGHT="{size}"><IMG SRC="{image}" SCALE="TRUE"/></TD>']
    cells += [f"<TD><B>{_esc(title)}</B></TD>"]
    cells += [f"<TD>{text}</TD>" for text in _lines(lines, GREY) + _lines(gaps, RED)]
    rows = "".join(f"<TR>{cell}</TR>" for cell in cells)
    table = f'<TABLE BORDER="0" CELLBORDER="0" CELLSPACING="0" CELLPADDING="1">{rows}</TABLE>'
    return Node(f"<{table}>", shape="plain", fixedsize="false")


def box(title, *lines, gaps=(), dashed=False):
    parts = [f"<B>{_esc(title)}</B>"] + _lines(lines, GREY) + _lines(gaps, RED)
    return Node(
        "<" + "<BR/>".join(parts) + ">",
        shape="box",
        style="rounded,dashed" if dashed else "rounded",
        fixedsize="false",
        width="0",
        height="0",
        margin="0.2,0.12",
        labelloc="c",
    )


def zone(title, bg, pen, dashed=False):
    return Cluster(
        f"<<B>{html.escape(title, quote=False)}</B>>",
        graph_attr={
            "bgcolor": bg,
            "pencolor": pen,
            "penwidth": "1.4",
            "style": "rounded,dashed" if dashed else "rounded",
            "fontsize": "13",
            "fontcolor": "#111827",
            "labeljust": "l",
            "margin": "18",
        },
    )


def link(*lines, n=None, **attrs):
    """Edge with an optional bold step number; `a << link() << b` keeps a left of b but points at a."""
    text = "<BR/>".join(_esc(line) for line in lines)
    if n is not None:
        text = f"<B>{n}</B>  {text}"
    return Edge(label=f"<{text}>" if text else "", **{"fontsize": "11", "fontcolor": "#374151", **attrs})


def build_current():
    senders = icon(Users, "Clients", "counterparties")

    with zone("Microsoft 365 tenant", "#EEF6FF", "#0F6CBD"):
        mailbox = icon(MAILBOX_ICON, "Exchange Online mailbox", "single mailbox (OFFICE365_USER_EMAIL)")

    with zone("Single Python process · laptop / VM (no container)", "#FFF8E6", "#B7791F"):
        with zone("Entry points", "#FFFFFF", "#D6BC8A"):
            cli = icon(Python, "main.py", "once · --continuous · --skip-mailbox")
            ui = icon(Python, "streamlit_app.py", "simulated emails · dashboard", gaps=["no authentication"])
        env = box(
            ".env", "Azure OpenAI / DI / Language keys", "Graph client secret",
            gaps=["G5  secrets in a file; tenant-wide", "Mail.ReadWrite (legacy access policy)"],
        )
        orch = icon(
            Python, "orchestrator.py", "sequential loop, in-process",
            gaps=["G4  no decide / route / assign,", "no approval, no mailbox write-back"],
        )
        mail = icon(
            Python, "mail_agent.py", "Graph polling · attachments → Blob",
            gaps=["G1  isRead used as state: failed", "mails still marked read; folder ignored"],
        )
        clf = icon(
            Python, "classifier_agent.py", "1 chat completion (json_object)",
            gaps=["G2  runs before extraction: sees only", "attachment names; single label"],
        )
        ext = icon(
            Python, "extractor_agent.py", "prebuilt-layout → markdown",
            gaps=["G3  markdown only: no field schema,", "validation or confidence"],
        )
        disk = icon(Storage, "Local disk", "results/*.json · extracted_documents/*.md", gaps=["client data on local disk"])

    with zone("Azure subscription · API keys", "#F5F7FA", "#6B7280"):
        aoai = icon(
            AzureOpenai, "Azure OpenAI", "Chat Completions",
            gaps=["gpt-4.1-mini deprecated (retires 2027-04-14)", "preview API version 2024-08-01"],
        )
        di = icon(FormRecognizers, "Document Intelligence", "prebuilt-layout")
        blob = icon(BlobStorage, "Blob Storage", "{email_id}/ metadata · attachments · output")
        lang = icon(Language, "Azure AI Language", "configured, never called")

    senders >> link("emails + attachments") >> mailbox
    cli >> orch
    ui >> link("process on demand") >> orch
    env >> link("load_dotenv()", style="dotted", arrowhead="none") >> orch
    orch >> [mail, clf, ext]

    mailbox >> link("poll unread, top N", "Graph app-only, client secret", n=1) >> mail
    mail >> link("attachments + metadata", n=2) >> blob
    clf >> link("subject + 2,000 chars of body", "+ attachment names", n=3) >> aoai
    ext << link("download", n=4) << blob
    ext >> link("analyze", n=4) >> di
    orch >> link("processing_result.json", n=5) >> blob
    orch >> link("local copies", n=5) >> disk
    mailbox << link("mark ALL fetched as read", n=6, color=RED, fontcolor=RED) << mail
    ext >> Edge(style="invis") >> lang


def _inline_images(svg_path):
    def to_data_uri(match):
        data = base64.b64encode(Path(match.group(2)).read_bytes()).decode("ascii")
        return f'{match.group(1)}"data:image/png;base64,{data}"'

    svg = svg_path.read_text(encoding="utf-8")
    svg_path.write_text(re.sub(r'(xlink:href=)"([^"]+\.png)"', to_data_uri, svg), encoding="utf-8")


def render(title, filename, build):
    for outformat, extra in (("svg", {}), ("png", {"dpi": "150"})):
        with Diagram(
            title,
            filename=str(OUT_DIR / filename),
            outformat=outformat,
            show=False,
            direction="LR",
            curvestyle="curved",
            graph_attr={**GRAPH_ATTR, **extra},
            edge_attr=EDGE_ATTR,
        ):
            build()
    # Graphviz links icons by absolute path; embed them so the SVG renders anywhere.
    _inline_images(OUT_DIR / f"{filename}.svg")


if __name__ == "__main__":
    render("Current solution (as-is) · mail classifier prototype", "current-architecture", build_current)
