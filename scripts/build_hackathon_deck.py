from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(r"c:\D\Projects\Fix-things-ai")
TEMPLATE = ROOT / "[PUB] Built With Gemini _ Idea Submission Template.pptx"
OUTPUT = ROOT / "FixThings_Hackathon_Presentation.pptx"

FONT = "Google Sans"
FONT_MEDIUM = "Google Sans Medium"
FONT_MONO = "Courier New"

NAVY = "0B2559"
BLUE = "1A73E8"
BLUE_DARK = "174EA6"
TEAL = "008C83"
GREEN = "188038"
MAROON = "7A1530"
INK = "18243A"
MUTED = "5B6575"
BORDER = "D7DFEC"
PALE = "F5F7FB"
PALE_BLUE = "EDF4FF"
PALE_TEAL = "E8F7F4"
PALE_GREEN = "ECF7EE"
PALE_MAROON = "F8ECEF"
WHITE = "FFFFFF"
DARK = "0D1729"
DARK_CARD = "16243A"
DARK_BORDER = "2B3B53"
AMBER = "B06000"


def rgb(value):
    return RGBColor.from_string(value)


def set_fill(shape, color, transparency=0):
    shape.fill.solid()
    shape.fill.fore_color.rgb = rgb(color)
    if transparency:
        shape.fill.transparency = transparency


def set_line(shape, color=None, width=1):
    if color is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = rgb(color)
        shape.line.width = Pt(width)


def card(slide, x, y, w, h, fill=WHITE, line=BORDER, radius=True):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(w), Inches(h)
    )
    set_fill(shape, fill)
    set_line(shape, line, 0.8)
    if radius:
        try:
            shape.adjustments[0] = 0.12
        except Exception:
            pass
    return shape


def text(slide, x, y, w, h, value, size=12, color=INK, font=FONT,
         bold=False, align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP,
         margin=0, line_spacing=1.0, name=None):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    if name:
        box.name = name
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    lines = str(value).split("\n")
    for index, line in enumerate(lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.text = line
        paragraph.alignment = align
        paragraph.space_before = Pt(0)
        paragraph.space_after = Pt(0)
        paragraph.line_spacing = line_spacing
        for run in paragraph.runs:
            run.font.name = FONT_MEDIUM if bold else font
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = rgb(color)
    return box


def rich(slide, x, y, w, h, paragraphs, margin=0, valign=MSO_ANCHOR.TOP):
    """paragraphs: [{runs:[(text, size, color, bold, font)], align, spacing, after}]"""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    frame = box.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.margin_left = frame.margin_right = Inches(margin)
    frame.margin_top = frame.margin_bottom = Inches(margin)
    frame.vertical_anchor = valign
    for p_index, spec in enumerate(paragraphs):
        paragraph = frame.paragraphs[0] if p_index == 0 else frame.add_paragraph()
        paragraph.alignment = spec.get("align", PP_ALIGN.LEFT)
        paragraph.space_before = Pt(spec.get("before", 0))
        paragraph.space_after = Pt(spec.get("after", 0))
        paragraph.line_spacing = spec.get("spacing", 1.0)
        if spec.get("level") is not None:
            paragraph.level = spec["level"]
        for run_spec in spec["runs"]:
            value, size, color, bold, font = run_spec
            run = paragraph.add_run()
            run.text = value
            run.font.name = FONT_MEDIUM if bold else font
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = rgb(color)
    return box


def pill(slide, x, y, w, label, fill=PALE_BLUE, color=BLUE, h=0.28, size=9.5):
    card(slide, x, y, w, h, fill, None)
    text(slide, x, y + 0.005, w, h - 0.01, label, size, color, FONT_MEDIUM,
         True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)


def badge(slide, x, y, label, fill=BLUE, diameter=0.32, size=10.5):
    shape = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(diameter), Inches(diameter))
    set_fill(shape, fill)
    set_line(shape, None)
    text(slide, x, y, diameter, diameter, label, size, WHITE, FONT_MEDIUM,
         True, PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)


def title(slide, value, number, subtitle=None):
    text(slide, 0.34, 0.55, 8.75, 0.45, value, 20, NAVY, FONT_MEDIUM, True)
    text(slide, 9.15, 0.60, 0.51, 0.25, f"{number:02d} / 12", 9, MUTED, FONT_MEDIUM,
         False, PP_ALIGN.RIGHT)
    if subtitle:
        text(slide, 0.34, 0.98, 9.32, 0.28, subtitle, 10.5, MUTED)


def bullet_list(slide, x, y, w, items, size=11.2, color=INK, bullet_color=BLUE,
                row_h=0.46, dot=0.075):
    for index, item in enumerate(items):
        yy = y + index * row_h
        dot_shape = slide.shapes.add_shape(
            MSO_SHAPE.OVAL, Inches(x), Inches(yy + 0.105), Inches(dot), Inches(dot)
        )
        set_fill(dot_shape, bullet_color)
        set_line(dot_shape, None)
        text(slide, x + 0.17, yy, w - 0.17, row_h, item, size, color)


def metric(slide, x, y, w, h, value, label, accent=BLUE, fill=WHITE, value_size=24):
    card(slide, x, y, w, h, fill, BORDER)
    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(0.055), Inches(h))
    set_fill(shape, accent)
    set_line(shape, None)
    text(slide, x + 0.18, y + 0.14, w - 0.32, 0.40, value, value_size, NAVY, FONT_MEDIUM, True)
    text(slide, x + 0.18, y + h - 0.46, w - 0.32, 0.34, label, 9.8, MUTED)


def section_label(slide, x, y, w, label, color=BLUE):
    text(slide, x, y, w, 0.25, label.upper(), 9.2, color, FONT_MEDIUM, True)


def arrow(slide, x, y, w=0.28, h=0.24, color=BLUE):
    shape = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y), Inches(w), Inches(h))
    set_fill(shape, color)
    set_line(shape, None)
    return shape


def add_notes(slide, value):
    try:
        slide.notes_slide.notes_text_frame.text = value
    except Exception:
        pass


def new_slide_content(slide):
    for shape in list(slide.shapes):
        if shape.shape_type != 13:  # Preserve the template's full-slide background picture.
            element = shape._element
            element.getparent().remove(element)


prs = Presentation(TEMPLATE)
for slide in prs.slides:
    new_slide_content(slide)

# 1 — Cover
slide = prs.slides[0]
text(slide, 0.34, 3.06, 9.32, 0.34,
     "FIXTHINGS  ·  THE TANGLISH VOICE COPILOT FOR THE FACTORY FLOOR",
     10.5, BLUE, FONT_MEDIUM, True)
rich(slide, 0.34, 3.48, 9.32, 0.56, [{"runs": [
    ("Team Name : ", 15, INK, True, FONT_MEDIUM),
    ("Team FixThings", 15, INK, False, FONT),
]}])
rich(slide, 0.34, 4.02, 9.32, 0.40, [{"runs": [
    ("Team Leader Name : ", 14, INK, True, FONT_MEDIUM),
    ("Muskan P", 14, INK, False, FONT),
]}])
rich(slide, 0.34, 4.55, 9.32, 0.82, [{"runs": [
    ("Problem Statement : ", 14, INK, True, FONT_MEDIUM),
    ("Voice-Powered Enterprise Knowledge & Decision Agent", 14, INK, False, FONT),
]}, {"runs": [
    ("FixThings: grounded diagnosis, spoken confirmation and coordinated action — in one call.", 12.5, MUTED, False, FONT),
]}])
add_notes(slide, "Open with the product promise: FixThings turns a spoken machine fault into a cited repair recommendation and coordinated action in one Tanglish call.")

# 2 — Brief about the idea
slide = prs.slides[1]
title(slide, "The idea: from machine fault to finished work order — in one call", 2)
pill(slide, 0.34, 1.08, 1.40, "ONE CONVERSATION", PALE_BLUE, BLUE)
text(slide, 0.34, 1.48, 5.60, 0.74,
     "An operator speaks naturally in Tanglish. FixThings understands the machine and symptom, finds the plant’s own repair knowledge, and guides the next best action by voice.",
     13, INK, FONT, False, line_spacing=1.06)
card(slide, 0.34, 2.38, 5.60, 2.65, PALE, None)
section_label(slide, 0.54, 2.58, 5.15, "The positive flow")
flow_items = [
    ("01", "Ground", "Manuals, past tickets, repair chats and live stock"),
    ("02", "Confirm", "A spoken read-back captures every detail and correction"),
    ("03", "Coordinate", "Work order, spare reservation and technician alert move together"),
    ("04", "Improve", "Supervisor-approved close-outs enrich the next answer"),
]
for i, (num, head, body) in enumerate(flow_items):
    yy = 2.94 + i * 0.50
    badge(slide, 0.54, yy, num, BLUE if i < 2 else TEAL, 0.29, 8.5)
    text(slide, 0.94, yy - 0.01, 1.00, 0.28, head, 11.2, NAVY, FONT_MEDIUM, True)
    text(slide, 1.92, yy - 0.01, 3.82, 0.43, body, 10.4, INK)
metric(slide, 6.20, 1.22, 3.46, 1.12, "1 call", "Diagnosis + coordinated action", BLUE, WHITE, 25)
metric(slide, 6.20, 2.47, 3.46, 1.12, "3 actions", "Work order · stock · technician", TEAL, WHITE, 25)
metric(slide, 6.20, 3.72, 3.46, 1.31, "12 machines", "A connected demo floor with 7 technicians", MAROON, WHITE, 23)
add_notes(slide, "Explain that the product is an action layer, not just a question-answering interface. Every recommendation comes from plant knowledge and every action follows confirmation.")

# 3 — Opportunity
slide = prs.slides[2]
title(slide, "Opportunity: voice is the shortest path from downtime to action", 3)
columns = [
    (0.34, "01", "DIFFERENT BY DESIGN", "A new factory-floor experience", BLUE, PALE_BLUE, [
        "Hands-free Tanglish conversation",
        "Built for gloves, glare and noisy floors",
        "Understands each plant’s machines and vocabulary",
        "Combines an answer with real operational action",
    ]),
    (3.52, "02", "HOW IT SOLVES THE PROBLEM", "From symptom to synchronized work", TEAL, PALE_TEAL, [
        "Resolves the machine and captures the symptom",
        "Finds the most relevant manual, ticket or repair chat",
        "Reads back priority, technician and spare for confirmation",
        "Coordinates the work order, inventory and alert together",
    ]),
    (6.71, "03", "THE FIXTHINGS USP", "Trusted intelligence that compounds", MAROON, PALE_MAROON, [
        "Fixes and files in one call",
        "Every recommendation carries its source",
        "Every write follows a spoken yes",
        "Every approved repair strengthens future answers",
    ]),
]
for x, num, label, heading, accent, fill, items in columns:
    card(slide, x, 1.25, 2.95, 3.72, WHITE, BORDER)
    card(slide, x, 1.25, 2.95, 0.10, accent, None, False)
    badge(slide, x + 0.18, 1.49, num, accent, 0.35, 9.5)
    text(slide, x + 0.64, 1.51, 2.10, 0.24, label, 8.7, accent, FONT_MEDIUM, True)
    text(slide, x + 0.18, 2.02, 2.58, 0.60, heading, 14, NAVY, FONT_MEDIUM, True)
    bullet_list(slide, x + 0.18, 2.76, 2.58, items, 10.4, INK, accent, 0.52)
card(slide, 0.34, 5.08, 9.32, 0.34, NAVY, None)
text(slide, 0.50, 5.12, 9.00, 0.24,
     "SPEAK NATURALLY   →   HEAR THE ANSWER   →   SAY “AAMAAM”   →   GET BACK TO WORK",
     10.2, WHITE, FONT_MEDIUM, True, PP_ALIGN.CENTER)
add_notes(slide, "Position the differentiation around the complete loop: voice-first access, plant-grounded knowledge and action with a confirmation gate.")

# 4 — Features
slide = prs.slides[3]
title(slide, "Eight capabilities. One seamless operator experience.", 4)
features = [
    ("01", "Tanglish voice + chat", "Natural audio-to-audio conversation, interruption handling and the same intelligent session in text.", BLUE, PALE_BLUE),
    ("02", "Grounded retrieval", "Searches English manuals, past tickets and repair chats from a Tamil-English question.", TEAL, PALE_TEAL),
    ("03", "Cited recommendations", "Every repair suggestion names its ticket, manual page or approved field note.", BLUE, PALE_BLUE),
    ("04", "Clarifies before acting", "Resolves spoken machine names and asks a focused question when two assets sound similar.", MAROON, PALE_MAROON),
    ("05", "Spoken read-back", "Reads the live draft aloud; a correction refreshes the draft and starts a clean confirmation.", TEAL, PALE_TEAL),
    ("06", "One-call execution", "Creates the work order, reserves the spare and sends the technician alert together.", BLUE, PALE_BLUE),
    ("07", "Human safety escalation", "Application-level hazard detection opens an escalation and places a human in control.", MAROON, PALE_MAROON),
    ("08", "Approved learning loop", "A supervisor reviews the close-out note before it becomes searchable knowledge.", TEAL, PALE_TEAL),
]
for i, (num, heading, body, accent, fill) in enumerate(features):
    col = i % 4
    row = i // 4
    x = 0.34 + col * 2.37
    y = 1.24 + row * 2.00
    card(slide, x, y, 2.20, 1.82, WHITE, BORDER)
    card(slide, x, y, 2.20, 0.40, fill, None)
    text(slide, x + 0.14, y + 0.09, 0.38, 0.22, num, 9.2, accent, FONT_MEDIUM, True)
    text(slide, x + 0.51, y + 0.075, 1.54, 0.28, heading, 10.6, NAVY, FONT_MEDIUM, True)
    text(slide, x + 0.14, y + 0.57, 1.92, 1.08, body, 10.1, INK, line_spacing=1.04)
add_notes(slide, "Walk across the top row for the conversational experience and the bottom row for action, safety and learning.")

# 5 — Process flow
slide = prs.slides[4]
title(slide, "One call. Seven coordinated moments.", 5)
pill(slide, 0.34, 1.05, 1.32, "FIX · UNDERSTAND", PALE_BLUE, BLUE)
pill(slide, 5.18, 1.05, 1.32, "FILE · ACT", PALE_TEAL, TEAL)
steps = [
    (0.34, 1.48, "1", "Operator speaks", "“Printer A1 la nozzle block aagudhu, under extrusion.”", BLUE),
    (2.70, 1.48, "2", "Understand", "Resolves Printer A1, symptom, urgency and spoken aliases.", BLUE),
    (5.06, 1.48, "3", "Retrieve + cite", "12 March ticket · FDM manual p.7 · live nozzle stock.", BLUE),
    (7.42, 1.48, "4", "Answer in Tanglish", "A clear likely fix, next step and named sources.", BLUE),
    (0.34, 3.38, "5", "Read back + refine", "Machine, priority, technician and 0.4 mm brass nozzle; corrections refresh the draft.", TEAL),
    (2.70, 3.38, "6", "Confirm + act", "“Aamaam” unlocks the work order, stock reservation and technician alert.", TEAL),
    (5.06, 3.38, "7", "Close + learn", "The repair note is approved by a supervisor and joins plant knowledge.", TEAL),
]
for x, y, num, heading, body, accent in steps:
    card(slide, x, y, 2.08, 1.55, WHITE, BORDER)
    badge(slide, x + 0.13, y + 0.13, num, accent, 0.31, 9.5)
    text(slide, x + 0.53, y + 0.15, 1.40, 0.30, heading, 11.0, NAVY, FONT_MEDIUM, True)
    text(slide, x + 0.14, y + 0.59, 1.80, 0.79, body, 9.8, INK, line_spacing=1.02)
for xx in [2.46, 4.82, 7.18]:
    arrow(slide, xx, 2.08, 0.20, 0.25, BLUE)
arrow(slide, 8.45, 3.00, 0.24, 0.26, TEAL)
for xx in [2.46, 4.82]:
    arrow(slide, xx, 4.01, 0.20, 0.25, TEAL)
card(slide, 7.42, 3.38, 2.08, 1.55, PALE_MAROON, MAROON)
text(slide, 7.56, 3.54, 1.80, 0.28, "ALWAYS-ON SAFETY", 9.2, MAROON, FONT_MEDIUM, True)
text(slide, 7.56, 3.96, 1.80, 0.76,
     "Smoke, sparks or shock trigger an immediate supervisor escalation at any step.",
     10.0, INK, line_spacing=1.03)
card(slide, 0.34, 5.07, 9.32, 0.34, PALE_BLUE, None)
text(slide, 0.52, 5.12, 8.96, 0.23,
     "ONE CONVERSATION  ·  ONE CONFIRMATION  ·  WORK ORDER + SPARE + TECHNICIAN SYNCHRONIZED",
     9.9, BLUE_DARK, FONT_MEDIUM, True, PP_ALIGN.CENTER)
add_notes(slide, "Use the seeded Printer A1 story. Show the correction, then the spoken yes, then all three connected outcomes.")

# 6 — Product experience
slide = prs.slides[5]
title(slide, "Product experience: calm for the operator, clear for the supervisor", 6)
# Operator phone
card(slide, 0.34, 1.24, 3.02, 3.98, DARK, DARK_BORDER)
card(slide, 0.34, 1.24, 3.02, 0.44, DARK_CARD, DARK_BORDER)
text(slide, 0.52, 1.35, 1.72, 0.20, "FIXTHINGS  /  OPERATOR", 8.8, WHITE, FONT_MEDIUM, True)
pill(slide, 2.46, 1.34, 0.72, "LIVE", "163A32", "71E6B1", 0.22, 8.0)
text(slide, 0.56, 1.84, 2.56, 0.25, "கேட்கிறேன்  ·  Listening", 11.0, "B9C8DE", FONT_MEDIUM, False, PP_ALIGN.CENTER)
for diameter, color in [(1.05, "183C5B"), (0.79, "176B87"), (0.52, "25B7A5")]:
    shape = slide.shapes.add_shape(
        MSO_SHAPE.OVAL, Inches(1.85 - diameter / 2), Inches(2.56 - diameter / 2), Inches(diameter), Inches(diameter)
    )
    set_fill(shape, color)
    set_line(shape, None)
text(slide, 0.61, 3.18, 2.46, 0.62,
     "“12 March ticket-la nozzle cleaning panni, cold pull pannirukkom.”",
     10.2, WHITE, FONT, False, PP_ALIGN.CENTER)
card(slide, 0.55, 3.92, 2.60, 0.92, DARK_CARD, DARK_BORDER)
text(slide, 0.70, 4.04, 2.30, 0.22, "CONFIRM WORK ORDER  ·  WO-1000", 8.6, "71E6B1", FONT_MEDIUM, True)
text(slide, 0.70, 4.34, 2.30, 0.35, "Printer A1 · High priority · 0.4 mm brass nozzle", 9.6, WHITE)
card(slide, 0.70, 4.99, 1.02, 0.35, "25B7A5", None)
text(slide, 0.70, 5.04, 1.02, 0.22, "YES", 9.4, DARK, FONT_MEDIUM, True, PP_ALIGN.CENTER)
card(slide, 1.84, 4.99, 1.02, 0.35, DARK_CARD, DARK_BORDER)
text(slide, 1.84, 5.04, 1.02, 0.22, "CHANGE", 9.0, WHITE, FONT_MEDIUM, True, PP_ALIGN.CENTER)
# Supervisor console
card(slide, 3.58, 1.24, 6.08, 3.98, WHITE, BORDER)
card(slide, 3.58, 1.24, 6.08, 0.44, NAVY, None)
text(slide, 3.77, 1.35, 2.10, 0.20, "FIXTHINGS  /  CONSOLE", 8.8, WHITE, FONT_MEDIUM, True)
text(slide, 6.21, 1.35, 3.20, 0.20, "Floor   Calls   Approvals   Setup", 8.6, "D5E3F7", FONT, False, PP_ALIGN.RIGHT)
section_label(slide, 3.80, 1.83, 2.00, "Live floor · 12 machines")
for i, (name, state, color, fill) in enumerate([
    ("Printer A1", "IN PROGRESS", BLUE, PALE_BLUE),
    ("Printer A2", "RUNNING", GREEN, PALE_GREEN),
    ("Resin Printer 1", "RUNNING", GREEN, PALE_GREEN),
]):
    xx = 3.80 + i * 1.88
    card(slide, xx, 2.15, 1.73, 0.69, fill, None)
    text(slide, xx + 0.12, 2.27, 1.48, 0.20, name, 9.4, NAVY, FONT_MEDIUM, True)
    text(slide, xx + 0.12, 2.57, 1.48, 0.17, state, 7.9, color, FONT_MEDIUM, True)
section_label(slide, 3.80, 3.03, 2.00, "Call detail · Printer A1")
card(slide, 3.80, 3.34, 2.68, 1.65, PALE, None)
text(slide, 3.95, 3.48, 2.38, 0.20, "GROUNDED SOURCES", 8.2, BLUE, FONT_MEDIUM, True)
text(slide, 3.95, 3.80, 2.38, 0.92,
     "12 Mar ticket\nNozzle cleaning + cold pull\n\nFDM manual · page 7\n0.4 mm brass nozzle in stock",
     9.3, INK, line_spacing=1.03)
card(slide, 6.63, 3.34, 2.83, 1.65, PALE_TEAL, None)
text(slide, 6.78, 3.48, 2.52, 0.20, "ACTIONS COMPLETED", 8.2, TEAL, FONT_MEDIUM, True)
for i, item in enumerate(["WO-1000 created", "Nozzle reserved", "Technician notified"]):
    badge(slide, 6.79, 3.82 + i * 0.34, "✓", TEAL, 0.20, 8.0)
    text(slide, 7.10, 3.80 + i * 0.34, 2.10, 0.25, item, 9.4, INK)
card(slide, 0.34, 5.34, 9.32, 0.20, PALE, None, False)
text(slide, 0.48, 5.34, 9.04, 0.20,
     "VOICE + CHAT SHARE THE SAME TOOLS, CONFIRMATION GATE AND SAFETY RULES",
     8.8, MUTED, FONT_MEDIUM, True, PP_ALIGN.CENTER)
add_notes(slide, "This slide mirrors the two real product surfaces: a focused operator call screen and a live supervisor console with sources and actions.")

# 7 — Architecture
slide = prs.slides[6]
title(slide, "Architecture: Gemini at the conversation layer, deterministic control around action", 7)
arch_columns = [
    (0.34, 1.48, "EXPERIENCE", BLUE, PALE_BLUE),
    (2.74, 2.04, "GEMINI INTELLIGENCE", MAROON, PALE_MAROON),
    (5.24, 2.20, "APPLICATION TRUST LAYER", TEAL, PALE_TEAL),
    (7.88, 1.78, "CONNECTED SYSTEMS", BLUE, PALE_BLUE),
]
for x, w, label, accent, fill in arch_columns:
    text(slide, x, 1.20, w, 0.24, label, 8.7, accent, FONT_MEDIUM, True, PP_ALIGN.CENTER)
# Experience
card(slide, 0.34, 1.58, 1.48, 1.35, WHITE, BORDER)
text(slide, 0.48, 1.76, 1.20, 0.28, "Operator", 12, NAVY, FONT_MEDIUM, True)
text(slide, 0.48, 2.17, 1.20, 0.56, "Phone or headset\nTanglish voice + chat", 10, INK)
card(slide, 0.34, 3.10, 1.48, 1.35, WHITE, BORDER)
text(slide, 0.48, 3.28, 1.20, 0.28, "Supervisor", 12, NAVY, FONT_MEDIUM, True)
text(slide, 0.48, 3.69, 1.20, 0.56, "Live floor, calls\napprovals + setup", 10, INK)
# Gemini
card(slide, 2.74, 1.58, 2.04, 2.87, NAVY, NAVY)
text(slide, 2.92, 1.82, 1.68, 0.48, "Gemini Live API", 15, WHITE, FONT_MEDIUM, True, PP_ALIGN.CENTER)
text(slide, 2.92, 2.40, 1.68, 0.24, "ON GOOGLE CLOUD", 8.2, "A9C7F5", FONT_MEDIUM, True, PP_ALIGN.CENTER)
bullet_list(slide, 2.94, 2.83, 1.64,
            ["Native audio in / out", "Tanglish code-switching", "Interruption handling", "Reasoning + function calls"],
            9.5, WHITE, "79A7F2", 0.39, 0.06)
# Trust layer
card(slide, 5.24, 1.58, 2.20, 2.87, WHITE, BORDER)
text(slide, 5.40, 1.80, 1.88, 0.28, "FastAPI on Cloud Run", 12, NAVY, FONT_MEDIUM, True, PP_ALIGN.CENTER)
for i, (head, body) in enumerate([
    ("Read-back gate", "A matching yes unlocks writes"),
    ("Grounded retrieval", "Citations travel with answers"),
    ("Hazard detection", "Immediate human escalation"),
    ("Idempotent tools", "Retries preserve one outcome"),
]):
    yy = 2.25 + i * 0.52
    text(slide, 5.42, yy, 1.84, 0.20, head, 9.8, TEAL, FONT_MEDIUM, True)
    text(slide, 5.42, yy + 0.22, 1.84, 0.22, body, 8.9, INK)
# Systems
systems = [
    ("Knowledge", "Manual PDFs · tickets · repair chats"),
    ("Firestore", "Work orders · inventory · call state"),
    ("Cloud Storage", "Documents + searchable indexes"),
    ("Messaging", "WhatsApp · Telegram · Twilio"),
]
for i, (head, body) in enumerate(systems):
    yy = 1.58 + i * 0.77
    card(slide, 7.88, yy, 1.78, 0.64, WHITE, BORDER)
    text(slide, 8.02, yy + 0.10, 1.50, 0.20, head, 10.1, NAVY, FONT_MEDIUM, True)
    text(slide, 8.02, yy + 0.34, 1.50, 0.22, body, 8.5, INK)
# Arrows
arrow(slide, 1.94, 2.70, 0.56, 0.28, BLUE)
text(slide, 1.88, 2.40, 0.70, 0.20, "AUDIO / TEXT", 7.1, MUTED, FONT_MEDIUM, True, PP_ALIGN.CENTER)
arrow(slide, 4.85, 2.70, 0.29, 0.28, MAROON)
text(slide, 4.80, 2.40, 0.44, 0.20, "TOOLS", 7.1, MUTED, FONT_MEDIUM, True, PP_ALIGN.CENTER)
arrow(slide, 7.52, 2.70, 0.26, 0.28, TEAL)
text(slide, 7.45, 2.40, 0.44, 0.20, "ACT", 7.1, MUTED, FONT_MEDIUM, True, PP_ALIGN.CENTER)
card(slide, 0.34, 4.74, 9.32, 0.62, PALE_GREEN, None)
rich(slide, 0.54, 4.88, 8.92, 0.34, [{"runs": [
    ("CONTINUOUS IMPROVEMENT   ", 9.5, GREEN, True, FONT_MEDIUM),
    ("Repair close-out → supervisor approval → searchable knowledge → a stronger next shift", 10.5, INK, False, FONT),
], "align": PP_ALIGN.CENTER}])
add_notes(slide, "Emphasize the separation of responsibilities: Gemini leads the conversation while application code controls retrieval, state, confirmation and action.")

# 8 — Technologies
slide = prs.slides[7]
title(slide, "Technology chosen for real-time conversation, grounded action and simple deployment", 8)
tech = [
    ("GEMINI", "Voice + reasoning", ["Gemini Live API · native audio", "Function calling + interruption", "Multilingual embeddings + query rewrite"], BLUE, PALE_BLUE),
    ("BACKEND", "Python + FastAPI", ["Async call controller + WebSockets", "Tool router + confirmation gate", "REST APIs for console and setup"], TEAL, PALE_TEAL),
    ("KNOWLEDGE", "Retrieval + ingestion", ["PDF manuals · CSV / JSON tickets", "WhatsApp chat exports", "Source-linked, plant-specific answers"], MAROON, PALE_MAROON),
    ("CLOUD", "Google Cloud", ["Cloud Run · Firestore · Storage", "Secret Manager + Cloud Logging", "One container · one service"], BLUE, PALE_BLUE),
    ("EXPERIENCE", "Lightweight web experience", ["HTML · CSS · ES modules", "Responsive operator voice + chat", "Live supervisor operations console"], TEAL, PALE_TEAL),
    ("TRUST", "Engineering + integrations", ["Confirmation tokens + idempotency", "WhatsApp · Telegram · Twilio", "Docker + 125 automated tests"], MAROON, PALE_MAROON),
]
for i, (label, heading, items, accent, fill) in enumerate(tech):
    col = i % 3
    row = i // 3
    x = 0.34 + col * 3.18
    y = 1.25 + row * 2.00
    card(slide, x, y, 2.95, 1.81, WHITE, BORDER)
    pill(slide, x + 0.16, y + 0.16, 0.92, label, fill, accent, 0.25, 8.0)
    text(slide, x + 0.16, y + 0.55, 2.62, 0.31, heading, 12.3, NAVY, FONT_MEDIUM, True)
    bullet_list(slide, x + 0.16, y + 0.98, 2.62, items, 9.7, INK, accent, 0.27, 0.055)
add_notes(slide, "Keep this slide fast. The architecture is deliberately simple to deploy while still separating real-time AI from operational controls.")

# 9 — Gemini and agent design
slide = prs.slides[8]
title(slide, "Gemini leads the conversation. FixThings turns each turn into trusted progress.", 9)
card(slide, 0.34, 1.24, 4.48, 3.77, PALE_BLUE, None)
section_label(slide, 0.56, 1.47, 3.98, "How Gemini is used")
text(slide, 0.56, 1.80, 3.98, 0.45, "A native audio-to-audio agent for the factory floor", 15, NAVY, FONT_MEDIUM, True)
gemini_steps = [
    ("HEAR", "Understands Tanglish, code-switching and natural interruptions."),
    ("GROUND", "Calls retrieval tools and turns plant sources into a spoken answer."),
    ("DECIDE", "Chooses the next tool, fills the draft and asks for clarity."),
    ("ACT", "Calls work-order, inventory and messaging tools after confirmation."),
]
for i, (label, body) in enumerate(gemini_steps):
    yy = 2.40 + i * 0.61
    pill(slide, 0.56, yy, 0.82, label, WHITE, BLUE, 0.25, 8.0)
    text(slide, 1.52, yy - 0.01, 3.04, 0.52, body, 10.2, INK)
card(slide, 5.02, 1.24, 4.64, 3.77, WHITE, BORDER)
section_label(slide, 5.24, 1.47, 4.16, "How the agent is designed", MAROON)
text(slide, 5.24, 1.80, 4.16, 0.45, "Business rules live in application code", 15, NAVY, FONT_MEDIUM, True)
principles = [
    ("Grounded by design", "Recommendations travel with their sources."),
    ("Confirmed by design", "A matching confirmation token unlocks each write."),
    ("Clear by design", "Machine ambiguity becomes a focused operator question."),
    ("Safe by design", "Hazard state routes the call to a human supervisor."),
    ("Learning by design", "New knowledge enters search after supervisor approval."),
]
for i, (head, body) in enumerate(principles):
    yy = 2.37 + i * 0.51
    text(slide, 5.24, yy, 1.47, 0.23, head, 9.7, MAROON, FONT_MEDIUM, True)
    text(slide, 6.75, yy, 2.65, 0.41, body, 9.6, INK)
card(slide, 0.34, 5.13, 9.32, 0.31, NAVY, None)
text(slide, 0.52, 5.17, 8.96, 0.22,
     "GEMINI PROVIDES THE CONVERSATION  ·  FIXTHINGS PROVIDES THE STATE, TOOLS AND GUARANTEES",
     9.3, WHITE, FONT_MEDIUM, True, PP_ALIGN.CENTER)
add_notes(slide, "The agent is a partnership: Gemini handles natural language and reasoning; the application owns the workflow and tool guarantees.")

# 10 — Cost and value
slide = prs.slides[9]
title(slide, "Designed for fast payback and scalable plant value", 10)
metric(slide, 0.34, 1.18, 2.95, 1.00, "≈ ₹10", "Budget per 3-minute voice session", BLUE, WHITE, 23)
metric(slide, 3.52, 1.18, 2.95, 1.00, "17 min", "Modeled time saved per breakdown", TEAL, WHITE, 23)
metric(slide, 6.71, 1.18, 2.95, 1.00, "2.9×", "Illustrative customer ROI", MAROON, WHITE, 23)
# Session economics
card(slide, 0.34, 2.40, 4.48, 2.56, WHITE, BORDER)
section_label(slide, 0.56, 2.62, 4.04, "Illustrative session economics")
text(slide, 0.56, 2.96, 4.04, 0.30, "A three-minute Gemini Live conversation", 12.5, NAVY, FONT_MEDIUM, True)
session_rows = [
    ("Audio input", "$0.0135"),
    ("Audio output", "$0.0315"),
    ("Context + transcription", "$0.0140"),
]
for i, (label, value) in enumerate(session_rows):
    yy = 3.42 + i * 0.34
    text(slide, 0.58, yy, 2.80, 0.23, label, 10.1, INK)
    text(slide, 3.45, yy, 1.04, 0.23, value, 10.1, NAVY, FONT_MONO, False, PP_ALIGN.RIGHT)
card(slide, 0.56, 4.48, 4.04, 0.34, PALE_BLUE, None)
text(slide, 0.70, 4.54, 2.50, 0.20, "Estimated usage ≈ ₹5.30", 9.8, BLUE_DARK, FONT_MEDIUM, True)
text(slide, 3.15, 4.54, 1.27, 0.20, "2× BUFFER", 9.2, BLUE, FONT_MEDIUM, True, PP_ALIGN.RIGHT)
# Plant economics
card(slide, 5.02, 2.40, 4.64, 2.56, WHITE, BORDER)
section_label(slide, 5.24, 2.62, 4.18, "Illustrative plant model · 25 machines", TEAL)
text(slide, 5.24, 2.96, 4.18, 0.30, "60 faults each month · ₹25 per downtime minute", 12.1, NAVY, FONT_MEDIUM, True)
plant_rows = [
    ("Monthly downtime value recovered", "₹34,500"),
    ("Flat plant subscription", "₹12,000"),
    ("Cost to serve", "₹3,200"),
]
for i, (label, value) in enumerate(plant_rows):
    yy = 3.42 + i * 0.34
    text(slide, 5.26, yy, 2.86, 0.23, label, 10.0, INK)
    text(slide, 8.15, yy, 1.20, 0.23, value, 10.1, NAVY, FONT_MONO, False, PP_ALIGN.RIGHT)
card(slide, 5.24, 4.48, 4.18, 0.34, PALE_TEAL, None)
text(slide, 5.38, 4.54, 3.90, 0.20, "73% GROSS MARGIN  ·  FIRST-MONTH PAYBACK", 9.4, TEAL, FONT_MEDIUM, True, PP_ALIGN.CENTER)
text(slide, 0.34, 5.15, 9.32, 0.23,
     "VALUE MODEL: 17 MINUTES SAVED PER FAULT + FASTER RESOLUTION OF REPEAT FAULTS  ·  PRICING: FLAT PER PLANT OR PER MACHINE",
     8.8, MUTED, FONT_MEDIUM, True, PP_ALIGN.CENTER)
add_notes(slide, "All figures are the illustrative business model from the previous deck. The operational value comes from faster resolution and fewer repeated diagnostic cycles.")

# 11 — Demo and measurable value
slide = prs.slides[10]
title(slide, "A four-minute demo with visible proof at every step", 11)
section_label(slide, 0.34, 1.17, 5.52, "The live story")
demo = [
    ("0:00", "The connected floor", "12 machines, live jobs, technician ownership and editable plant knowledge."),
    ("0:25", "Speak → cite → confirm → act", "Tanglish diagnosis, visible sources, a priority correction and three connected actions."),
    ("1:35", "Close the learning loop", "A repair close-out becomes searchable after supervisor approval."),
    ("2:05", "Trust in action", "Hazard escalation, machine clarification and source-grounded answers."),
    ("3:15", "Ready for every plant", "Machines, technicians, stock, manuals and languages adapt to each site."),
]
for i, (time_label, head, body) in enumerate(demo):
    yy = 1.50 + i * 0.76
    card(slide, 0.34, yy, 5.52, 0.64, WHITE, BORDER)
    pill(slide, 0.47, yy + 0.17, 0.70, time_label, PALE_BLUE, BLUE, 0.27, 8.5)
    text(slide, 1.32, yy + 0.10, 2.00, 0.22, head, 10.5, NAVY, FONT_MEDIUM, True)
    text(slide, 3.23, yy + 0.09, 2.45, 0.46, body, 9.0, INK)
section_label(slide, 6.12, 1.17, 3.54, "Proof points", TEAL)
metric(slide, 6.12, 1.50, 1.67, 1.22, "125", "Automated tests passing", BLUE, WHITE, 23)
metric(slide, 7.99, 1.50, 1.67, 1.22, "20 / 20", "Top-5 source retrieval¹", TEAL, WHITE, 20)
metric(slide, 6.12, 2.89, 1.67, 1.22, "3", "Actions per confirmation", MAROON, WHITE, 23)
metric(slide, 7.99, 2.89, 1.67, 1.22, "4 min", "Fault to approved learning", BLUE, WHITE, 20)
card(slide, 6.12, 4.28, 3.54, 0.64, PALE_MAROON, None)
text(slide, 6.28, 4.40, 3.22, 0.38,
     "THE CLOSE\n“Grounded answers. Confirmed actions. Human-guided learning.”",
     9.6, MAROON, FONT_MEDIUM, True, PP_ALIGN.CENTER)
text(slide, 6.12, 5.13, 3.54, 0.22, "¹ Synthetic Tanglish retrieval evaluation", 8.2, MUTED)
add_notes(slide, "Rehearse to four minutes. Let the audience see the sources, the confirmation gate, the action log and the supervisor-approved learning loop.")

# 12 — Closing
slide = prs.slides[11]
text(slide, 0.70, 1.76, 8.60, 0.62, "FIXTHINGS", 31, NAVY, FONT_MEDIUM, True, PP_ALIGN.CENTER)
text(slide, 1.10, 2.48, 7.80, 0.82,
     "The model converses. The application coordinates.\nThe factory keeps moving.",
     19, INK, FONT, False, PP_ALIGN.CENTER, line_spacing=1.08)
pill(slide, 1.28, 3.64, 2.22, "GROUNDED ANSWERS", PALE_BLUE, BLUE, 0.34, 9.0)
pill(slide, 3.89, 3.64, 2.22, "CONFIRMED ACTIONS", PALE_TEAL, TEAL, 0.34, 9.0)
pill(slide, 6.50, 3.64, 2.22, "HUMAN-GUIDED LEARNING", PALE_MAROON, MAROON, 0.34, 8.4)
text(slide, 1.10, 4.39, 7.80, 0.36, "THANK YOU", 14, NAVY, FONT_MEDIUM, True, PP_ALIGN.CENTER)
text(slide, 1.10, 4.85, 7.80, 0.28,
     "Built with Gemini  ·  Team FixThings  ·  Muskan P",
     10.5, MUTED, FONT, False, PP_ALIGN.CENTER)
add_notes(slide, "Close on the core idea: a natural voice interface backed by an auditable action layer for the factory floor.")

prs.core_properties.title = "FixThings — Built With Gemini Hackathon Presentation"
prs.core_properties.subject = "Voice-Powered Enterprise Knowledge & Decision Agent"
prs.core_properties.author = "Team FixThings"
prs.core_properties.keywords = "Gemini, FixThings, Tanglish, voice agent, factory, maintenance"
prs.core_properties.comments = "Built on the supplied hackathon template. Positive product flow and current FixThings implementation."
prs.save(OUTPUT)
print(f"Created {OUTPUT}")
