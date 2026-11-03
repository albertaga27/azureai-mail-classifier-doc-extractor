"""Render the target architecture (draft) as a self-contained SVG and a PNG.

The layout is drawn directly in SVG: four lanes (intake, event backbone, workflow and MCP
modules, AI and data services), numbered badges that match the flow table in
GAP_ANALYSIS.md section 8, and official Microsoft architecture icons from ./icons.

Requirements: pip install cairosvg pillow

Fonts: the diagram is designed for Segoe UI and Consolas; browsers fall back to system fonts.
For the PNG, set DIAGRAM_FONT_DIR to a folder that holds segoeui.ttf, seguisb.ttf, segoeuib.ttf,
consola.ttf and consolab.ttf. The default, /mnt/c/Windows/Fonts, works under WSL.

    python Architecture/diagrams/render_target.py
"""

import base64
import html
import io
import math
import os
import tempfile
from pathlib import Path

from PIL import Image, ImageFont

HERE = Path(__file__).resolve().parent
ICONS = HERE / "icons"
OUT_DIR = HERE.parent
NAME = "target-architecture"
FONT_DIR = Path(os.environ.get("DIAGRAM_FONT_DIR", "/mnt/c/Windows/Fonts"))

W, H = 1680, 1108
LANE_TOP, LANE_BOTTOM = 196, 896

INK = "#1B1B1F"
TEXT = "#3B4350"
MUTED = "#5F6B7A"
BLUE = "#0F6CBD"
CODE = "#0B4A85"
TEAL = "#13837A"
GRAY = "#8A8886"
LANE_FILL = "#F6F8FB"
LANE_STROKE = "#E1E7EF"
CARD_STROKE = "#D6DEE8"
BANNER = "#EEF4FA"
BAND = "#F2F5F9"
AZURE_FILL = "#F3F8FD"
AZURE_STROKE = "#A9CBEF"

CARD_KINDS = {  # fill, stroke, dash
    "default": ("#FFFFFF", CARD_STROKE, None),
    "highlight": ("#EAF3FC", "#9CC3EA", None),
    "teal": ("#EDF7F6", "#8CC9C2", None),
    "dashed": ("#FFFFFF", "#A19F9D", "5 4"),
}

SANS = "'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, 'Helvetica Neue', Arial, sans-serif"
MONO = "Consolas, 'Cascadia Mono', 'SF Mono', Menlo, monospace"
FONT_FILES = {
    "regular": "segoeui.ttf",
    "semibold": "seguisb.ttf",
    "bold": "segoeuib.ttf",
    "mono": "consola.ttf",
    "monobold": "consolab.ttf",
}
_fonts = {}
_icons = {}


def _configure_fonts():
    """Point fontconfig (used by cairo for the PNG) at DIAGRAM_FONT_DIR."""
    if "FONTCONFIG_FILE" in os.environ or not (FONT_DIR / "segoeui.ttf").exists():
        return
    cache = Path.home() / ".cache" / "fontconfig-diagrams"
    conf = Path(tempfile.gettempdir()) / "diagram-fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
        '<include ignore_missing="yes">/etc/fonts/fonts.conf</include>'
        f"<dir>{FONT_DIR}</dir><cachedir>{cache}</cachedir></fontconfig>",
        encoding="utf-8",
    )
    os.environ["FONTCONFIG_FILE"] = str(conf)


def text_width(text, style="regular", size=11, spacing=0.0):
    path = FONT_DIR / FONT_FILES[style]
    if not path.exists():  # rough estimate without the font files
        return len(text) * size * (0.55 if "mono" in style else 0.52) + spacing * len(text)
    key = (style, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(str(path), size=round(size * 10))
    return _fonts[key].getlength(text) / 10 + spacing * len(text)


def icon_uri(name):
    if name not in _icons:
        svg = ICONS / f"{name}.svg"
        if svg.exists():
            _icons[name] = "data:image/svg+xml;base64," + base64.b64encode(svg.read_bytes()).decode()
        else:
            image = Image.open(ICONS / f"{name}.png").convert("RGBA")
            image.thumbnail((96, 96), Image.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, "PNG", optimize=True)
            _icons[name] = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    return _icons[name]


def _rounded(points, radius):
    d = f"M {points[0][0]:.1f} {points[0][1]:.1f}"
    for (x0, y0), (x1, y1), (x2, y2) in zip(points, points[1:], points[2:]):
        l1, l2 = math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x1, y2 - y1)
        r = min(radius, l1 / 2, l2 / 2)
        ax, ay = x1 - (x1 - x0) / l1 * r, y1 - (y1 - y0) / l1 * r
        bx, by = x1 + (x2 - x1) / l2 * r, y1 + (y2 - y1) / l2 * r
        d += f" L {ax:.1f} {ay:.1f} Q {x1:.1f} {y1:.1f} {bx:.1f} {by:.1f}"
    return d + f" L {points[-1][0]:.1f} {points[-1][1]:.1f}"


class Svg:
    def __init__(self, png):
        self.png = png
        self.parts = []
        self.warnings = []

    def add(self, element):
        self.parts.append(element)

    # Primitives -------------------------------------------------------------------------

    def font(self, style):
        if style == "semibold":  # cairo only knows normal and bold, so name the face for the PNG
            return ("Segoe UI Semibold", "normal") if self.png else (SANS, "600")
        return {
            "regular": (SANS, "normal"),
            "bold": (SANS, "bold"),
            "mono": (MONO, "normal"),
            "monobold": (MONO, "bold"),
        }[style]

    def text(self, x, y, text, size=11, style="regular", fill=TEXT, anchor="start", spacing=None, max_width=None):
        family, weight = self.font(style)
        attrs = f'x="{x:.1f}" y="{y:.1f}" font-family="{family}" font-size="{size}" font-weight="{weight}" fill="{fill}"'
        if anchor != "start":
            attrs += f' text-anchor="{anchor}"'
        if spacing:
            attrs += f' letter-spacing="{spacing}"'
        if max_width is not None and text_width(text, style, size, spacing or 0) > max_width + 0.5:
            self.warnings.append(f"text overflows by {text_width(text, style, size, spacing or 0) - max_width:.0f}px: {text!r}")
        self.add(f"<text {attrs}>{html.escape(text, quote=False)}</text>")

    def rect(self, x, y, w, h, rx=8, fill="#FFFFFF", stroke=None, width=1, dash=None, opacity=None):
        attrs = f'x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}"'
        if stroke:
            attrs += f' stroke="{stroke}" stroke-width="{width}"'
        if dash:
            attrs += f' stroke-dasharray="{dash}"'
        if opacity is not None:
            attrs += f' fill-opacity="{opacity}"'
        self.add(f"<rect {attrs}/>")

    def polygon(self, points, fill, stroke=None):
        pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
        stroke_attr = f' stroke="{stroke}" stroke-width="1"' if stroke else ""
        self.add(f'<polygon points="{pts}" fill="{fill}"{stroke_attr}/>')

    def icon(self, name, x, y, size):
        self.add(
            f'<image x="{x:.1f}" y="{y:.1f}" width="{size}" height="{size}" '
            f'preserveAspectRatio="xMidYMid meet" xlink:href="{icon_uri(name)}"/>'
        )

    def arrow(self, points, color=BLUE, dash=None, width=1.6, head=(9.0, 4.6), radius=8):
        points = [(float(x), float(y)) for x, y in points]
        (x1, y1), (x2, y2) = points[-2], points[-1]
        length = math.hypot(x2 - x1, y2 - y1)
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        head_len, head_half = head
        bx, by = x2 - ux * head_len, y2 - uy * head_len
        points[-1] = (bx + ux, by + uy)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<path d="{_rounded(points, radius)}" fill="none" stroke="{color}" stroke-width="{width}" '
            f'stroke-linecap="round" stroke-linejoin="round"{dash_attr}/>'
        )
        px, py = -uy, ux
        self.polygon([(x2, y2), (bx + px * head_half, by + py * head_half), (bx - px * head_half, by - py * head_half)], color)

    def badge(self, x, y, number, color=BLUE):
        self.add(f'<circle cx="{x}" cy="{y}" r="10" fill="{color}" stroke="#FFFFFF" stroke-width="2"/>')
        self.text(x, y + 3.9, str(number), 10.5 if number < 10 else 9.5, "bold", "#FFFFFF", anchor="middle")

    def label(self, x, y, text, fill=TEXT, bg="#FFFFFF", size=10, style="regular"):
        w = text_width(text, style, size) + 14
        self.rect(x - w / 2, y - 8, w, 16, rx=8, fill=bg)
        self.text(x, y + 3.5, text, size, style, fill, anchor="middle")

    # Components -------------------------------------------------------------------------

    def section(self, x, y, text, color=MUTED, size=9.5, max_width=None):
        self.text(x, y, text, size, "semibold", color, spacing=1.0, max_width=max_width)

    def tag(self, right, y, text, color=BLUE, fill="#DCEBFA"):
        w = text_width(text, "semibold", 8.5, 0.6) + 12
        self.rect(right - w, y, w, 15, rx=7.5, fill=fill)
        self.text(right - w / 2 + 0.3, y + 10.6, text, 8.5, "semibold", color, anchor="middle", spacing=0.6)
        return w

    def chip(self, x, y, text, kind="blue", size=11, h=22):
        fill, stroke, color = {
            "blue": ("#FFFFFF", "#9CC3EA", BLUE),
            "teal": ("#FFFFFF", "#8CC9C2", TEAL),
            "plain": ("#F3F7FC", "#C7D9EE", CODE),
        }[kind]
        w = text_width(text, "semibold", size) + (20 if h > 20 else 14)
        self.rect(x, y, w, h, rx=h / 2, fill=fill, stroke=stroke)
        self.text(x + w / 2, y + h / 2 + size * 0.36, text, size, "semibold", color, anchor="middle")
        return w

    def frame(self, x, y, w, h, kind="default", rx=8):
        fill, stroke, dash = CARD_KINDS[kind]
        if kind != "dashed":
            self.rect(x, y + 1.5, w, h, rx=rx, fill="#0B1F35", opacity=0.06)
        self.rect(x, y, w, h, rx=rx, fill=fill, stroke=stroke, dash=dash)

    def card(self, x, y, w, h, title, lines=(), icon=None, kind="default", icon_size=26, title_style="semibold",
             title_size=12.5, line_size=10.5, tag=None, align="center"):
        """Card with an icon on the left, a title and lines; a line is text or (text, style[, color])."""
        self.frame(x, y, w, h, kind)
        tx = x + 12
        if icon:
            self.icon(icon, x + 12, y + (h - icon_size) / 2 if align == "center" else y + 12, icon_size)
            tx += icon_size + 10
        right = x + w - 10
        block = 12 if not lines else 27 + 14 * (len(lines) - 1)
        base = (y + (h - block) / 2 if align == "center" else y + 12) + 9
        tag_w = self.tag(right + 2, y + 7, tag) + 6 if tag else 0
        self.text(tx, base, title, title_size, title_style, INK, max_width=right - tx - tag_w)
        for i, line in enumerate(lines):
            text, style, color = (line + (CODE,))[:3] if isinstance(line, tuple) else (line, "regular", TEXT)
            self.text(tx, base + 15 + 14 * i, text, line_size, style, color, max_width=right - tx)

    def note(self, x, y, w, h, title, lines):
        self.rect(x, y, w, h, rx=8, fill="#FFFFFF", stroke=LANE_STROKE)
        self.rect(x, y + 10, 3, h - 20, rx=1.5, fill=BLUE)
        self.text(x + 14, y + 22, title, 11.5, "semibold", INK, max_width=w - 24)
        for i, line in enumerate(lines):
            self.text(x + 14, y + 40 + 14 * i, line, 10.5, "regular", TEXT, max_width=w - 24)

    def lane(self, x0, x1, number, name, heading, caption, icons=()):
        self.rect(x0, LANE_TOP, x1 - x0, LANE_BOTTOM - LANE_TOP, rx=12, fill=LANE_FILL, stroke=LANE_STROKE)
        self.text(x0 + 16, LANE_TOP + 22, number, 12, "bold", BLUE)
        self.text(x0 + 22 + text_width(number, "bold", 12), LANE_TOP + 22, "/  " + name, 10.5, "semibold", MUTED, spacing=1.2)
        icon_room = len(icons) * 30
        self.text(x0 + 16, LANE_TOP + 44, heading, 15, "semibold", INK, max_width=x1 - x0 - 32 - icon_room)
        self.text(x0 + 16, LANE_TOP + 61, caption, 10.5, "regular", MUTED, max_width=x1 - x0 - 32)
        for i, name in enumerate(reversed(icons)):
            self.icon(name, x1 - 40 - i * 30, LANE_TOP + 10, 24)

    def render(self):
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
            "<title>Email intake, classification and routing: target architecture (draft)</title>"
            + "".join(self.parts)
            + "</svg>"
        )


# Sections -------------------------------------------------------------------------------


def draw_header(s):
    s.text(24, 34, "P&C OPERATIONS  ·  SOLUTION ARCHITECTURE", 11, "semibold", BLUE, spacing=1.4)
    s.text(24, 66, "Email Intake, Classification & Routing", 26, "bold", INK)
    s.text(
        24, 92,
        "Target architecture (draft) · one shared-mailbox connection, reusable MCP platform modules and pluggable team modules",
        13, "regular", MUTED, max_width=1000,
    )
    s.text(W - 24, 34, "Microsoft 365  +  Microsoft Azure  +  Apache Kafka", 12, "semibold", INK, anchor="end")
    x = W - 24
    for label, color, dash in reversed([
        ("Workflow / invocation", BLUE, None),
        ("Data / results", TEAL, None),
        ("Optional, human or exception path", GRAY, "5 4"),
    ]):
        s.text(x, 66, label, 11, "regular", TEXT, anchor="end")
        x -= text_width(label, "regular", 11) + 8
        s.arrow([(x - 30, 62), (x, 62)], color=color, dash=dash, head=(7, 3.6))
        x -= 30 + 24
    s.text(W - 24, 92, "Python containers · no Foundry runtime or hosted agents · AI services by endpoint + key", 11, "regular", MUTED, anchor="end")


def draw_banner(s):
    y, cy, ch = 120, 127, 30
    s.rect(24, y, W - 48, 44, rx=10, fill=BANNER)
    s.section(44, y + 26, "EMAIL JOURNEY", color=BLUE, size=10.5)
    x, cw = 172, 172
    for i, (name, steps) in enumerate([
        ("Receive", "1–4"), ("Read & extract", "5–7"), ("Classify", "8"), ("Decide", "8–9"), ("Route & act", "10"),
    ]):
        notch = 12 if i else 0
        s.polygon(
            [(x, cy), (x + cw - 12, cy), (x + cw, cy + ch / 2), (x + cw - 12, cy + ch), (x, cy + ch), (x + notch, cy + ch / 2)],
            "#FFFFFF", "#C7D9EE",
        )
        name_w, steps_w = text_width(name, "semibold", 12), text_width(steps, "semibold", 10.5)
        start = x + (cw + notch) / 2 - 6 - (name_w + 7 + steps_w) / 2
        s.text(start, cy + 19.5, name, 12, "semibold", INK)
        s.text(start + name_w + 7, cy + 19.5, steps, 10.5, "semibold", BLUE)
        x += cw - 6
    s.text(W - 44, y + 19, "Human oversight at every decision point", 12, "semibold", INK, anchor="end")
    s.text(W - 44, y + 35, "approval before any mailbox action · payments and credits executed by a person", 10.5, "regular", MUTED, anchor="end")


def draw_intake(s):
    s.lane(24, 264, "01", "INTAKE", "Client email intake", "Microsoft 365 tenant")
    s.card(38, 272, 212, 58, "Clients", ["instructions, statements,", "confirmations (PDF, scans)"], icon="m365-building-people")
    s.card(38, 362, 212, 120, "Exchange Online", ["shared operations mailboxes,", "one per team"], icon="m365-mail", align="top")
    x = 50
    s.chip(x, 428, "P&C credits & payments", "plain", size=9.5, h=18)
    for team in ("Trade", "Settlement", "Advisory"):
        x += s.chip(x, 452, team, "plain", size=9.5, h=18) + 5
    s.card(38, 510, 212, 74, "Microsoft Graph", ["change notifications", "mail API: app-only, scoped with", "RBAC for Applications"], icon="m365-mail-alert")
    s.note(38, 640, 212, 98, "One connection, every team", [
        "Mailboxes, folders and owners",
        "are configuration. A new team",
        "adds a mailbox entry and a",
        "team module, not new code.",
    ])
    s.card(38, 818, 212, 58, "Client replies", ["drafted by the workflow,", "sent by an operator"], icon="m365-person", kind="dashed")
    s.arrow([(144, 330), (144, 362)])
    s.text(154, 350, "email + attachments", 10, "regular", MUTED)
    s.arrow([(144, 482), (144, 510)])
    s.text(154, 500, "new mail", 10, "regular", MUTED)


def draw_backbone(s):
    s.lane(306, 596, "02", "EVENT BACKBONE", "Event Hubs + Apache Kafka", "Kafka protocol end to end", icons=("event-hubs", "kafka"))
    mono = {"title_style": "monobold"}
    s.card(320, 272, 262, 56, "mail.notifications", ["Event Hubs · Kafka endpoint", "Graph change notifications"], icon="event-hubs", kind="highlight", **mono)
    s.card(320, 376, 262, 56, "intake-worker", ["validate · dedupe on immutable ID", "delta catch-up · renew subscriptions"], icon="python", **mono)
    s.card(320, 482, 262, 56, "mail.cases", ["work queue · key = conversation ID", "offset committed once the case is saved"], icon="kafka", kind="highlight", **mono)
    s.card(320, 566, 262, 60, "mail.cases.retry", [("+ mail.cases.dlq", "mono"), "delayed retries, then dead letter"], icon="kafka", **mono)
    s.note(320, 648, 262, 92, "Work-queue rules", [
        "one case at a time per conversation",
        "idempotent on the immutable message ID",
        "pause the partition while a case runs",
    ])
    s.card(320, 762, 262, 56, "mail.approvals", ["reviewer decisions from ops-review-ui", "harness resumes from its checkpoint"], icon="kafka", **mono)
    s.card(320, 832, 262, 52, "mail.case-events", ["lifecycle events for audit and reporting"], icon="kafka", **mono)


def draw_harness(s, x, y, w, h):
    s.frame(x, y, w, h, "highlight")
    s.icon("python", x + 14, y + 16, 32)
    tx = x + 60
    s.text(tx, y + 28, "agent-harness", 14, "monobold", INK)
    s.text(tx + text_width("agent-harness", "monobold", 14) + 12, y + 28, "Microsoft Agent Framework workflow · MCP client", 11, "regular", MUTED)
    cx, cy = tx, y + 40
    steps = [("extract", "blue"), ("classify", "blue"), ("decide", "blue"), ("approval gate", "teal"), ("route", "blue")]
    for i, (step, kind) in enumerate(steps):
        cx += s.chip(cx, cy, step, kind)
        if i < len(steps) - 1:
            s.arrow([(cx + 4, cy + 11), (cx + 18, cy + 11)], width=1.3, head=(6, 3.2))
            cx += 22
    s.text(tx, y + 84, "fixed sequence; the model is used only at decision points", 10.5, "regular", TEXT, max_width=x + w - 12 - tx)
    s.text(tx, y + 100, "checkpoints in the case store · resumes on mail.approvals · OpenTelemetry traces", 10.5, "regular", TEXT, max_width=x + w - 12 - tx)


def draw_workflow(s):
    s.lane(
        638, 1238, "03", "WORKFLOW & MCP MODULES", "Python services on containers",
        "Azure Container Apps, AKS or OpenShift · private network · MCP over Streamable HTTP",
        icons=("python", "container-apps"),
    )
    mono = {"title_style": "monobold", "icon_size": 28}
    s.section(654, 286, "PLATFORM MODULES · SHARED BY EVERY TEAM")
    s.card(654, 294, 276, 84, "mailbox-mcp", [
        "one connection for every team mailbox", "list · get · attachments → Blob", "categorize · move · forward · draft",
    ], icon="python", **mono)
    s.card(946, 294, 276, 84, "extract-mcp", [
        "layout → markdown with page markers", "schema fields + quote, page, confidence", "start-and-poll jobs for large files",
    ], icon="python", **mono)
    draw_harness(s, 654, 436, 568, 124)

    s.rect(654, 594, 568, 152, rx=10, fill="#FFFFFF", stroke="#C9D6E5")
    s.section(668, 612, "TEAM MODULES · ONE MCP SERVER PER OPERATIONS TEAM")
    team = {"icon": "python", "icon_size": 22, "title_size": 12}
    s.card(666, 622, 266, 44, "P&C credits & payments", [("pnc-ops-mcp", "mono")], tag="PILOT", **team)
    s.card(944, 622, 266, 44, "Trade operations", [("trade-ops-mcp", "mono")], **team)
    s.card(666, 674, 266, 44, "Settlement", [("settlement-mcp", "mono")], **team)
    s.card(944, 674, 266, 44, "Advisory & corporate actions", [("advisory-mcp", "mono")], **team)
    s.text(
        668, 736, "same tool contract: classify · validate · route · suggest_execution · rules and schemas are versioned config",
        10, "regular", MUTED, max_width=540,
    )

    s.card(654, 778, 276, 60, "ops-review-ui", ["Entra SSO · proposals from the case store", "approve · correct · assign"],
           icon="m365-people-team", title_style="monobold")
    s.card(946, 778, 276, 60, "Governed actions", ["mailbox update through mailbox-mcp", "case assigned · executed by a person"],
           icon="m365-lock-shield", kind="teal")


def draw_services(s):
    s.lane(1280, 1656, "04", "AI & DATA SERVICES", "Azure services & client systems", "endpoint + key · private endpoints")
    s.rect(1294, 270, 348, 370, rx=10, fill=AZURE_FILL, stroke=AZURE_STROKE)
    s.section(1308, 289, "MICROSOFT AZURE · AI SERVICES", color=BLUE)
    s.card(1306, 298, 324, 54, "Azure OpenAI", ["v1 API · current GA model", "strict structured outputs"], icon="azure-openai")
    s.card(1306, 360, 324, 54, "Azure AI Document Intelligence", ["layout model → markdown", "word-level OCR confidence"], icon="document-intelligence")
    s.card(1306, 422, 324, 54, "Azure AI Content Safety", ["Prompt Shields on email body", "and attachment text"], icon="content-safety")
    s.section(1308, 500, "DATA & EVIDENCE", color=BLUE)
    s.card(1306, 508, 324, 54, "Azure Blob Storage", [".eml · attachments · extractions", "malware scan · immutability policy"], icon="storage-accounts")
    s.card(1306, 570, 324, 54, "Case store", ["Azure Cosmos DB or Azure SQL", "state · proposals · audit trail"], icon="cosmos-db")
    s.card(1294, 680, 348, 58, "Work IQ MCP", ["Microsoft 365 · suggests who should handle a case", "runs with the signed-in operator's account"],
           icon="m365-bot", kind="dashed", tag="OPTIONAL")
    s.card(1294, 778, 348, 60, "Team work queues & core systems", ["case assigned to a person", "payments and credits executed by a person"],
           icon="m365-clipboard-task-list")


def draw_flows(s):
    # Microsoft Graph API, used by mailbox-mcp (read, then write back after approval)
    s.arrow([(654, 318), (617, 318), (617, 181), (276, 181), (276, 380), (250, 380)])
    s.label(451, 181, "Microsoft Graph API · app-only, RBAC for Applications")
    # 1-4: notification, intake, case queue, harness
    s.arrow([(250, 547), (294, 547), (294, 300), (320, 300)])
    s.arrow([(451, 328), (451, 376)])
    s.arrow([(451, 432), (451, 482)])
    s.arrow([(451, 538), (451, 566)], color=GRAY, dash="4 3")
    s.text(462, 556, "on failure", 9.5, "regular", MUTED)
    s.arrow([(582, 510), (654, 510)])
    # 5-8: MCP calls and AI services
    s.arrow([(792, 436), (792, 378)])
    s.arrow([(1084, 436), (1084, 378)])
    s.label(938, 407, "MCP calls · Streamable HTTP", bg=LANE_FILL)
    s.arrow([(1222, 334), (1294, 334)])
    s.arrow([(1222, 466), (1294, 466)])
    s.arrow([(938, 560), (938, 594)])
    s.text(956, 581, "classify · validate · route", 10, "regular", MUTED)
    s.arrow([(1222, 540), (1259, 540), (1259, 566), (1294, 566)], color=TEAL)
    # Work IQ is delegated-only, so it is called from the UI where the operator is signed in
    s.arrow([(900, 778), (900, 762), (1259, 762), (1259, 709), (1294, 709)], color=GRAY, dash="5 4")
    s.label(1100, 762, "as the signed-in operator", fill=MUTED, bg=LANE_FILL)
    # 9-10: approval, resume, governed actions
    s.arrow([(654, 806), (582, 806)], color=TEAL)
    s.arrow([(582, 776), (617, 776), (617, 544), (654, 544)])
    s.arrow([(1000, 838), (1000, 858), (582, 858)], color=TEAL)
    s.label(800, 858, "case events", fill=TEAL, bg=LANE_FILL)
    s.arrow([(1222, 808), (1294, 808)], color=TEAL)
    s.arrow([(1150, 838), (1150, 914), (144, 914), (144, 876)], color=GRAY, dash="5 4")
    s.label(700, 914, "client reply drafted by the workflow, reviewed and sent by an operator", fill=MUTED)

    for x, y, n in [(294, 430, 1), (451, 352, 2), (451, 457, 3), (617, 510, 4), (792, 407, 5),
                    (1259, 466, 6), (1084, 407, 7), (938, 577, 8)]:
        s.badge(x, y, n)
    s.badge(617, 806, 9, TEAL)
    s.badge(1259, 808, 10, TEAL)


def draw_guardrails(s):
    y = 932
    s.rect(24, y, W - 48, 74, rx=12, fill=BAND, stroke=LANE_STROKE)
    s.section(44, y + 31, "GUARDRAILS", color=BLUE, size=10.5)
    s.text(44, y + 48, "used by every component", 10.5, "regular", MUTED)
    items = [
        ("entra-id", "Microsoft Entra ID", "Graph app-only certificate", "operator SSO · RBAC for Applications"),
        ("key-vault", "Azure Key Vault", "API keys · Kafka credentials", "Graph certificate · rotation"),
        ("application-insights", "Observability", "OpenTelemetry → Application Insights", "one trace per case"),
        ("defender-for-cloud", "Data protection & audit", "malware scan · immutable evidence", "retention · case events"),
        ("m365-person", "Human accountability", "approval gate before actions", "execution always by a person"),
    ]
    x0 = 214
    step = (W - 40 - x0) / len(items)
    for i, (icon, title, line1, line2) in enumerate(items):
        x = x0 + i * step
        s.add(f'<line x1="{x - 14:.1f}" y1="{y + 14}" x2="{x - 14:.1f}" y2="{y + 60}" stroke="#D6DEE8" stroke-width="1"/>')
        s.icon(icon, x, y + 20, 32)
        s.text(x + 42, y + 27, title, 12, "semibold", INK, max_width=step - 56)
        s.text(x + 42, y + 43, line1, 10.5, "regular", TEXT, max_width=step - 56)
        s.text(x + 42, y + 57, line2, 10.5, "regular", TEXT, max_width=step - 56)


def draw_notes(s):
    y = 1018
    s.rect(24, y, W - 48, 52, rx=12, fill="#FFFFFF", stroke=LANE_STROKE)
    s.section(44, y + 31, "NOTES", color=BLUE, size=10.5)
    for i, note in enumerate([
        "The fixed sequence keeps payments predictable, and the same MCP modules can later be driven by the new Agent Framework harness.",
        "“No Foundry” refers to the runtime, so Foundry evaluations can still be added.",
    ]):
        baseline = y + 21 + 17 * i
        s.add(f'<circle cx="217" cy="{baseline - 3.6}" r="2.2" fill="{BLUE}"/>')
        s.text(226, baseline, note, 11, "regular", TEXT, max_width=W - 40 - 226)


def draw_footer(s):
    s.text(
        24, 1092,
        "Draft target architecture · Option C: Graph change notifications to Event Hubs (Kafka endpoint), case topics on Apache Kafka"
        " · logical flows, not a deployment inventory",
        10, "regular", MUTED,
    )
    s.text(W - 24, 1092, "Official Microsoft architecture icons · Python and Apache Kafka logos belong to their owners", 10, "regular", MUTED, anchor="end")


def build(png):
    s = Svg(png)
    s.add(f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>')
    for draw in (draw_header, draw_banner, draw_intake, draw_backbone, draw_workflow, draw_services, draw_flows,
                 draw_guardrails, draw_notes, draw_footer):
        draw(s)
    return s


def main():
    _configure_fonts()
    import cairosvg  # after _configure_fonts, so cairo picks up the font folder

    svg = build(png=False)
    (OUT_DIR / f"{NAME}.svg").write_text(svg.render(), encoding="utf-8")
    cairosvg.svg2png(bytestring=build(png=True).render().encode(), write_to=str(OUT_DIR / f"{NAME}.png"), scale=2)
    for warning in svg.warnings:
        print("warning:", warning)
    print(f"wrote {NAME}.svg and {NAME}.png to {OUT_DIR}")


if __name__ == "__main__":
    main()
