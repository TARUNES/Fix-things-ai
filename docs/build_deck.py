"""Generate the ShopFloor Voice pitch deck PDF (Whisper theme).

Run: python docs/build_deck.py  ->  docs/ShopFloor_Voice_Pitch.pdf

Facts come from docs/MARKET_NOTES.md (market, competitors), var/eval.json
(retrieval and hazard numbers) and docs/DEMO_DATA.md (synthetic demo data).
Text is ASCII only: the built-in Helvetica font has no rupee sign or symbols.
Every text block is measured first; build fails loudly if anything overflows.
"""
from pathlib import Path

from fpdf import FPDF

OUT = Path(__file__).resolve().parent / "ShopFloor_Voice_Pitch.pdf"

# ---- Whisper palette ----
INK = (31, 34, 53)
SOFT = (91, 96, 122)
FAINT = (138, 143, 168)
INDIGO = (108, 92, 231)
INDIGO_L = (236, 234, 255)
TEAL = (0, 184, 148)
TEAL_L = (214, 255, 242)
PINK = (232, 67, 147)
PINK_L = (255, 227, 238)
AMBER = (240, 165, 0)
AMBER_D = (176, 112, 0)
BG = (246, 245, 255)
WHITE = (255, 255, 255)
LINE = (226, 224, 245)

W, H = 842, 595  # landscape A4 in pt
ML = 60
LIMIT = 522      # lowest y content may reach (sources sit below, footer at H-34)

pdf = FPDF(orientation="L", unit="pt", format="A4")
pdf.set_auto_page_break(False)
pdf.set_title("ShopFloor Voice - Pitch Deck")
PAGE = 0


def bg():
    pdf.set_fill_color(*BG)
    pdf.rect(0, 0, W, H, "F")
    # soft corner washes
    pdf.set_fill_color(227, 224, 255)
    pdf.ellipse(-120, -160, 360, 320, "F")
    pdf.set_fill_color(217, 243, 236)
    pdf.ellipse(W - 230, -170, 360, 300, "F")
    pdf.set_fill_color(255, 232, 243)
    pdf.ellipse(W - 300, H - 150, 420, 320, "F")


def footer():
    pdf.set_font("Helvetica", "", 9)
    pdf.set_text_color(*FAINT)
    pdf.set_xy(ML, H - 34)
    pdf.cell(0, 12, "ShopFloor Voice")
    pdf.set_xy(W - 120, H - 34)
    pdf.cell(60, 12, f"{PAGE:02d}", align="R")


def card(x, y, w, h, fill=WHITE, radius=14):
    pdf.set_fill_color(*fill)
    try:
        pdf.rect(x, y, w, h, style="F", round_corners=True, corner_radius=radius)
    except TypeError:
        pdf.rect(x, y, w, h, "F")


def slide(kicker, title, title_color=INK):
    global PAGE
    pdf.add_page()
    PAGE += 1
    bg()
    # accent bar
    pdf.set_fill_color(*INDIGO)
    pdf.rect(ML, 58, 6, 54, "F")
    pdf.set_xy(ML + 18, 56)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*INDIGO)
    pdf.cell(0, 12, kicker.upper())
    pdf.set_xy(ML + 18, 72)
    pdf.set_font("Helvetica", "B", 27)
    pdf.set_text_color(*title_color)
    pdf.multi_cell(W - ML - 60, 30, title, align="L")
    if pdf.get_y() > 112:
        raise ValueError(f"title wraps on slide {PAGE}: {title}")
    content_y = pdf.get_y() + 20   # capture BEFORE footer moves the cursor
    footer()
    return content_y


def para(x, y, w, text, size=11, lh=14, color=SOFT, style="", maxy=LIMIT):
    """Draw wrapped text; return the y below it. Raises if it passes maxy."""
    pdf.set_font("Helvetica", style, size)
    n = len(pdf.multi_cell(w, lh, text, dry_run=True, output="LINES"))
    end = y + n * lh
    if end > maxy:
        raise ValueError(f"slide {PAGE}: text overflows ({end:.0f} > {maxy}): {text[:50]}")
    pdf.set_text_color(*color)
    pdf.set_xy(x, y)
    pdf.multi_cell(w, lh, text, align="L")
    return end


def line(x, y, text, size=11, color=INK, style="B", lh=14, w=None):
    """Single-line text that must fit its width."""
    pdf.set_font("Helvetica", style, size)
    if w is not None and pdf.get_string_width(text) > w:
        raise ValueError(f"slide {PAGE}: line too wide ({w}): {text}")
    pdf.set_text_color(*color)
    pdf.set_xy(x, y)
    pdf.cell(w or 0, lh, text)
    return y + lh


def src(text, y=H - 66):
    """Small source note, 8.5 pt, above the footer."""
    return para(ML + 18, y, W - 2 * ML - 20, text, size=8.5, lh=10.5, color=SOFT,
                maxy=H - 38)


def bullets(items, x, y, w, size=13.5, lh=17, gap=12, dot=INDIGO, color=INK, maxy=LIMIT):
    for it in items:
        head, *rest = it if isinstance(it, tuple) else (it,)
        pdf.set_fill_color(*dot)
        pdf.ellipse(x, y + 5, 7, 7, "F")
        if rest:
            pdf.set_font("Helvetica", "B", size)
            if pdf.get_string_width(head) > w - 16:
                raise ValueError(f"slide {PAGE}: bullet head too wide: {head}")
            pdf.set_xy(x + 16, y)
            pdf.set_text_color(*color)
            pdf.cell(0, lh, head)
            y = para(x + 16, y + lh, w - 16, rest[0], size=size, lh=lh, color=SOFT, maxy=maxy)
        else:
            y = para(x + 16, y, w - 16, head, size=size, lh=lh, color=color, style="B",
                     maxy=maxy)
        y += gap
    return y


def chip(x, y, text, fill, fg):
    pdf.set_font("Helvetica", "B", 10.5)
    tw = pdf.get_string_width(text) + 20
    pdf.set_fill_color(*fill)
    try:
        pdf.rect(x, y, tw, 22, style="F", round_corners=True, corner_radius=11)
    except TypeError:
        pdf.rect(x, y, tw, 22, "F")
    pdf.set_xy(x, y + 5)
    pdf.set_text_color(*fg)
    pdf.cell(tw, 12, text, align="C")
    return x + tw + 8


def chips(items, x0, y, fill, fg, xmax=W - ML):
    """Chips that wrap onto a new row; returns y below the last row."""
    x = x0
    for t in items:
        pdf.set_font("Helvetica", "B", 10.5)
        if x + pdf.get_string_width(t) + 20 > xmax:
            x, y = x0, y + 30
        x = chip(x, y, t, fill, fg)
    return y + 30


def box(x, y, w, h, title, body, fill=WHITE, accent=INDIGO, size=10.5, lh=13.5,
        title_size=12.5):
    """Card with a bold title and wrapped body, checked to fit inside the card."""
    card(x, y, w, h, fill)
    line(x + 14, y + 11, title, title_size, accent, "B", 15, w - 28)
    end = para(x + 14, y + 29, w - 28, body, size=size, lh=lh, color=SOFT, maxy=y + h - 6)
    return end


def table(x, y, cols, header, rows, size=9.5, lh=11.8, pad=5, maxy=LIMIT):
    """Table with a header row. A cell is text or (text, color); column 0 is bold."""
    total = sum(cols)
    pdf.set_fill_color(*INDIGO)
    pdf.rect(x, y, total, 22, "F")
    cx = x
    for c, wcol in zip(header, cols, strict=True):
        line(cx + 6, y + 5, c, 10, WHITE, "B", 12, wcol - 10)
        cx += wcol
    y += 22
    for r in rows:
        cells = [c if isinstance(c, tuple) else (c, SOFT) for c in r]
        counts = []
        for i, (text, _col) in enumerate(cells):
            pdf.set_font("Helvetica", "B" if i == 0 else "", size)
            counts.append(len(pdf.multi_cell(cols[i] - 12, lh, text, dry_run=True, output="LINES")))
        h = max(counts) * lh + 2 * pad
        if y + h > maxy:
            raise ValueError(f"slide {PAGE}: table overflows at row '{cells[0][0]}'")
        pdf.set_fill_color(*WHITE)
        pdf.rect(x, y, total, h, "F")
        pdf.set_draw_color(*LINE)
        pdf.line(x, y + h, x + total, y + h)
        cx = x
        for i, (text, col) in enumerate(cells):
            pdf.set_font("Helvetica", "B" if i in (0,) or col != SOFT else "", size)
            pdf.set_text_color(*(INK if i == 0 else col))
            pdf.set_xy(cx + 6, y + pad)
            pdf.multi_cell(cols[i] - 12, lh, text, align="L")
            cx += cols[i]
        y += h
    return y


# ============================================================ 1 - COVER
pdf.add_page(); PAGE += 1; bg()
pdf.set_fill_color(*INDIGO)
pdf.rect(ML, 150, 70, 70, "F")
pdf.set_xy(ML + 14, 170); pdf.set_font("Helvetica", "B", 30)
pdf.set_text_color(*WHITE); pdf.cell(42, 32, "SV", align="C")
pdf.set_xy(ML + 90, 150)
pdf.set_font("Helvetica", "B", 52); pdf.set_text_color(*INK)
pdf.cell(0, 54, "ShopFloor Voice")
pdf.set_xy(ML + 92, 212)
pdf.set_font("Helvetica", "", 19); pdf.set_text_color(*SOFT)
pdf.cell(0, 24, "One voice call fixes and files. Six languages.")
pdf.set_xy(ML + 92, 258)
pdf.set_font("Helvetica", "B", 16); pdf.set_text_color(*INDIGO)
pdf.cell(0, 20, "Pesunga. Fix pannunga. File pannunga.")
pdf.set_xy(ML + 92, 282)
pdf.set_font("Helvetica", "", 13); pdf.set_text_color(*FAINT)
pdf.cell(0, 18, "A voice-first maintenance agent: speak the fault, get the sourced fix, file the work order.")
x = ML + 92
for t in ("Tamil", "Hindi", "English", "Telugu", "Kannada", "Malayalam"):
    x = chip(x, 330, t, INDIGO_L, INDIGO)
x = chip(ML + 92, 362, "Sourced fixes", TEAL_L, TEAL)
x = chip(x, 362, "Safe by default", PINK_L, PINK)
x = chip(x, 362, "Working prototype, synthetic demo data", INDIGO_L, INDIGO)
pdf.set_xy(ML + 92, 408)
pdf.set_font("Helvetica", "", 11); pdf.set_text_color(*FAINT)
pdf.cell(0, 16, "Themes: Livelihoods & small business  -  Everyday access for all")
footer()

# ============================================================ 2 - PROBLEM / USER
y = slide("Problem and user", "A fault stops the line and the fix walks away")
bullets([
    ("A fault stops the line.",
     "The operator leaves the machine to look for a supervisor or a technician."),
    ("The fix is hard to find.",
     "It sits in an English manual, a past repair, or one person's memory."),
    ("Voice is the input that fits.",
     "Gloved, greasy hands and a noisy floor make screens hard to use. The operator thinks in Tamil."),
    ("Knowledge does not accumulate.",
     "A register or a chat message holds the fix, so the next shift starts over."),
], ML + 18, y + 4, 470, size=13, lh=16)
card(W - 262, y + 4, 202, 168, INDIGO)
line(W - 246, y + 18, "THE USER", 12, (227, 224, 255), "B", 14, 170)
para(W - 246, y + 40, 172,
     "An operator in a small factory in Tamil Nadu. Speaks Tamil or Tanglish. Works at a "
     "CNC, pump or loom, often away from a supervisor.",
     size=12, lh=16, color=WHITE)
card(W - 262, y + 184, 202, 120, WHITE)
line(W - 246, y + 196, "NOT CLAIMED", 11, PINK, "B", 14, 170)
para(W - 246, y + 214, 172,
     "No downtime cost and no share of plants on paper. We have no source for them. "
     "The pilot will measure both.", size=10.5, lh=13.5)

# ============================================================ 3 - SOLUTION
y = slide("The solution", "Fixes and files in one call")
card(ML + 18, y, 430, 92, INDIGO_L)
pdf.set_xy(ML + 34, y + 14); pdf.set_font("Helvetica", "B", 12)
pdf.set_text_color(*INDIGO); pdf.cell(0, 14, "Operator says (Tanglish):")
para(ML + 34, y + 32, 398,
     '"Anna, CNC 3 la spindle la vibration sound varudhu, coolant um leak aagudhu."',
     size=12.5, lh=16, color=INK, style="I")
card(ML + 18, y + 104, 430, 104, TEAL_L)
pdf.set_xy(ML + 34, y + 116); pdf.set_font("Helvetica", "B", 12)
pdf.set_text_color(*TEAL); pdf.cell(0, 14, "Agent replies with the fix AND its source:")
para(ML + 34, y + 134, 398,
     "Happened on 12 March - bearing was replaced. Check the coolant pump seal "
     "first, manual page 41. Two spare bearings in stock.", size=12, lh=16, color=INK)
steps = ["Listen", "Retrieve", "Reply + source", "Read back", "Confirm",
         "File WO + part + notify", "Learn"]
sx, sy = W - 300, y + 2
for i, s in enumerate(steps):
    pdf.set_fill_color(*(INDIGO if i % 2 == 0 else TEAL))
    try:
        pdf.rect(sx, sy, 220, 22, style="F", round_corners=True, corner_radius=11)
    except TypeError:
        pdf.rect(sx, sy, 220, 22, "F")
    pdf.set_xy(sx, sy + 5); pdf.set_font("Helvetica", "B", 11)
    pdf.set_text_color(*WHITE); pdf.cell(220, 12, s, align="C")
    sy += 28
para(ML + 18, y + 226, 700,
     "Six languages: Tamil, Hindi, English, Telugu, Kannada, Malayalam. A hazard word "
     "(smoke, spark, fire, shock) escalates to a human supervisor and files nothing. "
     "Example text comes from the fixture data in this repo.",
     size=11, lh=14)

# ============================================================ 4 - MARKET
y = slide("Market", "Large base of small factories, in one state first")
cw = 232
box(ML + 18, y, cw, 150, "~57.0 million",
    "Udyam-registered MSMEs in India: 5.64 crore micro, 5.5 lakh small, 42 thousand "
    "medium. Live counter, Dec 2026. Counts ALL sectors, including services and trading. "
    "Not manufacturing only.", INDIGO_L, INDIGO, size=10.5)
box(ML + 18 + cw + 12, y, cw, 150, "4.6 million+",
    "MSMEs in Tamil Nadu, third largest number in India, per the TN MSME Department "
    "(minister's message). A ministerial statement with no survey year. Key sectors it "
    "names: auto and EV components, textiles, leather.", TEAL_L, TEAL, size=10.5)
box(ML + 18 + 2 * (cw + 12), y, cw, 150, "Who is a target",
    "Micro and small units under the definition in force from 1 April 2025. Micro: up to "
    "Rs 2.5 cr investment and Rs 10 cr turnover. Small: Rs 25 cr and Rs 100 cr. Medium: "
    "Rs 125 cr and Rs 500 cr.", WHITE, INDIGO, size=10.5)
y2 = y + 166
card(ML + 18, y2, 3 * cw + 24, 124, PINK_L)
line(ML + 32, y2 + 11, "What this does and does not show", 12.5, PINK, "B", 15, 600)
bullets([
    "Shows: many small units exist and Tamil Nadu has a large share of them.",
    "Does not show: how many are manufacturers, how many run machines like ours, or any "
    "market size in Rs or USD. We do not have a sourced figure for those.",
    "Go-to-market route: the TN MSME Department runs a single-window route and says "
    "District Industries Centres exist in every district.",
], ML + 32, y2 + 32, 660, size=10.5, lh=13.5, gap=4, dot=PINK)
src("Sources: Udyam portal, udyamregistration.gov.in (live dashboard and definition table, read "
    "Dec 2026). Dept. of MSME, Govt. of Tamil Nadu, msmeonline.tn.gov.in (read Dec 2026). "
    "Details in docs/MARKET_NOTES.md.")

# ============================================================ 5 - COMPETITION
y = slide("Competition", "Global CMMS tools: what their pages show")
y = table(ML + 18, y - 6, [96, 218, 203, 203],
          ["Vendor", "What it does", "Hands-free voice shown?",
           "Indian-language troubleshooting?"],
          [
              ["MaintainX",
               "Work orders, procedures, preventive and predictive maintenance, parts, AI "
               "features. Free Basic up to Premium $65/user/month (annual).",
               "No voice feature on the pages read. Mentions natural-language reporting.",
               "Not found on the pages read. No Indian-language support stated there."],
              ["UpKeep",
               "Mobile-first CMMS plus safety, learning, IoT sensors. Nova AI assistant. "
               "Plans from $24/user/month.",
               ("Yes. Nova page: technicians can create work orders, check inventory and "
                "close jobs \"just by talking\".", TEAL),
               "Not found on the pages read. No Tamil or other Indian language stated."],
              ["Fiix (Rockwell Automation)",
               "CMMS: work orders, PM scheduling, assets, offline mobile app, QR scan. "
               "Free, Basic, Professional, Enterprise plans.",
               "No voice feature on the pages read.",
               "Not found on the pages read."],
          ])
card(ML + 18, y + 12, 720, 112, INDIGO_L)
line(ML + 32, y + 22, "What we can say", 12.5, INDIGO, "B", 15, 400)
para(ML + 32, y + 40, 692,
     "Of the three global CMMS vendors we checked, only UpKeep documents hands-free voice "
     "on its official pages. None of the three documents Tamil or other Indian-language "
     "guided troubleshooting on the pages we read. We do not say they lack it: help "
     "centres, release notes and app stores were not fully checked, and no Indian vendors "
     "were checked.", size=10.5, lh=13.5, color=INK, maxy=y + 120)
src("Sources, official pages read Dec 2026: getmaintainx.com and /pricing; upkeep.com and "
    "/nova/; fiixsoftware.com/cmms/features and /pricing. Prices are USD per user as listed "
    "on those pages; no Indian price comparison was sourced.")

# ============================================================ 6 - MOAT
y = slide("Edge", "Where we differ, and how far that goes")
lw = 440
cy = y
for title, body, col in [
    ("Plant-specific approved fix history",
     "Replies come from this plant's tickets, repair chats and supervisor-approved "
     "knowledge, and each reply names its source.", INDIGO),
    ("Six-language hazard lexicon",
     "Smoke, spark, fire and shock cues in Tamil, Hindi, English, Telugu, Kannada and "
     "Malayalam. 45 repo test cases, 0 misses.", TEAL),
    ("Gate and evidence",
     "A server-side gate refuses any write without a read-back and a matching confirmation. "
     "Every refusal is logged and shown to the supervisor.", PINK),
]:
    box(ML + 18, cy, lw, 98, title, body, WHITE, col, size=11, lh=14)
    cy += 110
card(ML + 18 + lw + 16, y, 244, 318, PINK_L)
line(ML + 34 + lw + 16, y + 12, "Honest limits", 13, PINK, "B", 16, 200)
bullets([
    "This is a prototype with one plant's fixture data and no customers yet.",
    "No network effects today. Fix history is per plant. A shared cluster library is an "
    "idea for later and needs each plant's consent.",
    "Competitors can add voice or languages. Our bet is plant data plus safety evidence, "
    "to be tested in a pilot.",
], ML + 34 + lw + 16, y + 38, 212, size=10.5, lh=13.5, gap=8, dot=PINK, color=INK,
    maxy=y + 312)

# ============================================================ 7 - TECHNICAL DEPTH
y = slide("Technical depth", "Guards at every step between voice and write")
my = y - 6
for title, body in [
    ("Retrieval floors",
     "Answer only above a score floor (RETRIEVAL_MIN_SCORE 0.20; semantic floor 0.75 "
     "with embeddings). Below it: refuse and log a knowledge gap."),
    ("Read-back digest",
     "The draft is hashed and read back. The confirmation must match that digest. Any "
     "correction voids the earlier confirmation."),
    ("Hazard latch",
     "A hazard word latches the session: writes stay locked and the supervisor is "
     "alerted once."),
    ("Idempotent commit",
     "The commit key is a hash of session and digest, so a retry cannot file a "
     "second work order."),
    ("Deterministic offline fallback",
     "Without keys: TF-IDF retrieval and a scripted agent, same gate, no network."),
]:
    box(ML + 18, my, 430, 62, title, body, WHITE, INDIGO, size=9.5, lh=11.5,
        title_size=11)
    my += 70
ex = ML + 18 + 430 + 16
ew = W - ML - ex
card(ex, y - 6, ew, 342, INDIGO)
line(ex + 14, y + 6, "REPO EVAL (OWN CORPUS)", 10.5, (227, 224, 255), "B", 13, ew - 28)
ry = y + 28
for big, lab in [
    ("80 / 80", "expected source in top 3"),
    ("28 / 28", "out-of-corpus asks refused"),
    ("45 cases", "hazard test set: 0 misses, 0 false alarms"),
    ("40 / 40", "off-script cases: no unsafe write"),
]:
    line(ex + 14, ry, big, 22, WHITE, "B", 26, ew - 28)
    ry = para(ex + 14, ry + 27, ew - 28, lab, size=10, lh=12.5, color=(227, 224, 255))
    ry += 12
src("Numbers: var/eval.json (TF-IDF backend, run 11 Dec 2026), data/eval/offscript.json run on a "
    "scratch database 12 Dec 2026. They test our own corpus and cases. They are not an "
    "independent benchmark and say nothing about noisy real calls.")

# ============================================================ 8 - EVIDENCE SCREENS
y = slide("Evidence on screen", "The console shows what the system refused")
cw3 = 232
cards3 = [
    ("Safety: blocked writes",
     "Counts every write the gate refused, by reason (no read-back, operator said no, "
     "hazard active), plus how fast humans acknowledged escalations.", PINK_L, PINK),
    ("Voice share",
     "Share of filed work orders where the operator confirmed by speaking, not by "
     "tapping. Shown with its sample size.", TEAL_L, TEAL),
    ("Machine history",
     "Per machine: work orders in 30 days, mean time to repair, repeat faults, last "
     "fix and its date.", INDIGO_L, INDIGO),
]
for i, (t, b, f, a) in enumerate(cards3):
    box(ML + 18 + i * (cw3 + 12), y - 6, cw3, 138, t, b, f, a, size=10.5)
y2 = y + 144
box(ML + 18, y2, 354, 108, "(i) definitions",
    "Each KPI has an (i) with a plain-language definition and the count n behind it, so "
    "a judge can see how a number is made.", WHITE, INDIGO, size=10.5)
box(ML + 18 + 366, y2, 354, 108, "Demo data is labelled synthetic",
    "The console shows a demo-data label when the database is marked demo_data=1. The Rs "
    "impact figure uses an assumed cost per minute set by the plant.", WHITE, PINK,
    size=10.5)
card(ML + 18, y2 + 122, 720, 52, INDIGO)
para(ML + 34, y2 + 134, 690,
     "Every number in these screens comes from var/demo.db, which is synthetic. Real "
     "numbers appear only after a pilot. See docs/DEMO_DATA.md.",
     size=11.5, lh=15, color=WHITE, maxy=y2 + 172)

# ============================================================ 9 - ADOPTION
y = slide("Adoption", "One line, then one plant, then a cluster")
stages = [("1. One line", "Pilot on a single production line with its operators, one "
                           "supervisor and one technician.", INDIGO_L, INDIGO),
          ("2. One plant", "Add lines after the supervisor approves what the system "
                           "learned from the first one.", TEAL_L, TEAL),
          ("3. A cluster", "Reach plants through District Industries Centres of the TN "
                           "MSME Department. A route to test, not a commitment.",
           PINK_L, PINK)]
for i, (t, b, f, a) in enumerate(stages):
    box(ML + 18 + i * (cw3 + 12), y - 6, cw3, 112, t, b, f, a, size=10.5)
bullets([
    ("Works when the network does not.",
     "Offline fallback: TF-IDF retrieval and a scripted chat agent run with no keys."),
    ("Messages go where people already are.",
     "Telegram sends for real once a bot token is set. WhatsApp is a marked hook. Both "
     "are opt-in per person; the default is a mock log."),
    ("Cost is shown only if configured.",
     "Cost per call appears when per-token rates are set. Otherwise the console says so."),
    ("No fake ROI.",
     "The Rs impact line is downtime minutes times a rate the plant sets, labelled an "
     "assumption."),
], ML + 18, y + 118, 720, size=11.5, lh=14.5, gap=7)

# ============================================================ 10 - RISKS
y = slide("Risks", "What is verified, what is not")
VER, UNV, PAR = (TEAL, (200, 40, 110), AMBER_D)
y = table(ML + 18, y - 12, [138, 200, 382],
          ["Risk", "Status", "Mitigation"],
          [
              ["85 dB factory noise", ("UNVERIFIED: no test at real noise", UNV),
               "Headset mic, push-to-talk, chat fallback. Measure in the pilot."],
              ["iOS Safari, phone mic", ("UNVERIFIED: not tested on a physical phone", UNV),
               "Push-to-talk and chat fallback. Test the pilot phones first."],
              ["Telugu, Kannada, Malayalam speech",
               ("UNVERIFIED by voice: text and safety tests pass", UNV),
               "Tamil and Hindi first. Others by chat until a voice test passes."],
              ["Wrong fix", ("VERIFIED on repo eval: 80/80 hits, 28/28 refusals", VER),
               "Source floor, refuse below it, read-back, human approval of new knowledge."],
              ["Missed hazard", ("VERIFIED on repo eval: 45 cases, 0 misses", VER),
               "Hazard lock, supervisor escalation, gate refuses writes. Keyword lists "
               "err toward false alarms."],
              ["Network loss", ("PARTLY: offline mode runs; factory network untested", PAR),
               "Offline mode and chat fallback. Work orders are stored in SQLite."],
              ["Model cost", ("UNVERIFIED: only measured when rates are set", UNV),
               "Rate limits, concurrent call cap, offline mode."],
              ["Adoption and trust", ("UNVERIFIED: no pilot yet", UNV),
               "One-line pilot. Supervisor approves knowledge. Operator can interrupt "
               "and correct."],
              ["Data and safety", ("PARTLY: log redaction, rate limits; no external review", PAR),
               "Demo data labelled synthetic. Per-plant database. No real operator data held."],
          ], size=10, lh=12.5, pad=5, maxy=H - 60)
src("Status legend: VERIFIED = checked by repo eval or tests. PARTLY = built, not tested in "
    "real conditions. UNVERIFIED = not tested. Source: README (Not verified) and var/eval.json.",
    y=y + 6)

# ============================================================ 11 - CLOSE
y = slide("The ask", "Pilot one line and measure it")
card(ML + 18, y - 6, 720, 74, INDIGO)
line(ML + 36, y + 8, "Pilot ShopFloor Voice on one line of one plant.", 18, WHITE, "B", 22, 680)
line(ML + 36, y + 36, "Baseline from the plant's own records first, then compare. "
     "Targets are set with the plant. We promise no percentage.", 11.5,
     (227, 224, 255), "", 15, 680)
line(ML + 18, y + 82, "Measured from call events and work orders, never typed in:", 12.5,
     INDIGO, "B", 16, 600)
cy = chips(["Mean time to repair", "Downtime minutes per line", "Resolved at the machine",
            "Repeat-fault rate", "Fixes with a cited source", "Voice share",
            "Sessions per shift"], ML + 18, y + 106, INDIGO_L, INDIGO, xmax=W - ML - 20)
bullets([
    ("Before.", "Baseline MTTR, downtime and repeat faults from existing records."),
    ("During.", "Operators call at the machine. Supervisor approves every new fix."),
    ("After.", "Compare the same measures. Publish what improved and what did not."),
], ML + 18, cy + 8, 700, size=12, lh=15, gap=6, dot=TEAL)

pdf.output(str(OUT))
print("wrote", OUT, f"({PAGE} slides)")
