"""Static UI checks: CSP-safe markup, element ids, touch targets, assets."""
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"
PAGES = {"index.html": ["app.js", "audio.js"], "console.html": ["console.js", "present.js"]}


@pytest.mark.parametrize("page", list(PAGES))
def test_no_inline_scripts_or_event_handlers(page):
    html = (STATIC / page).read_text(encoding="utf-8")
    for body in re.findall(r"<script\b[^>]*>(.*?)</script>", html, flags=re.S | re.I):
        assert not body.strip(), f"inline script in {page}"
    assert not re.search(r"\son[a-z]+\s*=", html, flags=re.I), f"inline handler in {page}"


@pytest.mark.parametrize("script", ["app.js", "console.js", "audio.js", "orb.js", "present.js"])
def test_generated_markup_has_no_inline_handlers(script):
    js = (STATIC / script).read_text(encoding="utf-8")
    assert not re.search(r"<[^>]+\son(click|change|submit|load)\s*=", js), script


@pytest.mark.parametrize("page,scripts", list(PAGES.items()))
def test_every_referenced_id_exists(page, scripts):
    html = (STATIC / page).read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    for script in scripts:
        js = (STATIC / script).read_text(encoding="utf-8")
        refs = set(re.findall(r'\$\("([^"]+)"\)', js))
        missing = refs - ids
        assert not missing, f"{script} references missing ids {missing}"


def _min_height(css: str, selector: str) -> int:
    m = re.search(re.escape(selector) + r"\s*\{[^}]*?(?:min-height|height):\s*(\d+)px", css)
    assert m, selector
    return int(m.group(1))


def test_touch_targets_are_large_enough():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    for sel in (".btn", ".ctrl", ".quick", ".icon-btn"):
        assert _min_height(css, sel) >= 44, sel
    assert _min_height(css, ".ctrl.main") >= 64
    assert _min_height(css, ".hazard-btn") >= 48
    console = (STATIC / "console.css").read_text(encoding="utf-8")
    assert _min_height(console, ".nav-item") >= 44


def test_dark_theme_tokens_shared():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    for token in ("--bg:", "--violet:", "--blue:", "--orange:", "--danger:"):
        assert token in css
    for page in PAGES:
        assert '/static/style.css?v=' in (STATIC / page).read_text(encoding="utf-8")


def test_operator_is_full_screen_with_local_3d_orb():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    phone = re.search(r"\.phone\s*\{([^}]*)\}", css).group(1)
    assert "max-width" not in phone and "border" not in phone
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<script type="module" src="/static/orb\.js\?v=\d+"></script>', html)
    orb = (STATIC / "orb.js").read_text(encoding="utf-8")
    assert 'from "/static/vendor/three/three.module.min.js"' in orb  # no CDN at runtime
    assert not re.search(r"https?://", orb)


def test_operator_has_no_explainer_paragraphs():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)[^>]*>.*?</\1>", "", html, flags=re.S))
    longest = max((len(t.split()) for t in re.split(r"\s{2,}", text) if t.strip()), default=0)
    assert longest <= 6, "operator copy must stay at label length"


def test_pages_and_assets_served(fresh):
    for path in ("/", "/console", "/m/CNC-3", "/qr/sheet"):
        assert fresh.client.get(path).status_code == 200, path
    for asset in ("app.js", "audio.js", "capture-worklet.js", "console.js", "present.js",
                  "style.css", "console.css", "qr.css", "orb.js",
                  "vendor/three/three.module.min.js", "vendor/three/three.core.js"):
        assert fresh.client.get(f"/static/{asset}").status_code == 200, asset
    # ES modules are rejected by browsers unless served as JavaScript.
    for asset in ("orb.js", "vendor/three/three.module.min.js", "vendor/three/three.core.js"):
        ctype = fresh.client.get(f"/static/{asset}").headers["content-type"]
        assert "javascript" in ctype, (asset, ctype)
    # UI must revalidate so a redesign never shows a stale cached layout.
    for path in ("/", "/console", "/static/console.css", "/static/style.css"):
        assert fresh.client.get(path).headers.get("cache-control") == "no-cache", path
    index = fresh.client.get("/").text
    for el in ("callBtn", "chatThread", "readbackSheet", "hazardOverlay", "langSelect"):
        assert f'id="{el}"' in index
    console = fresh.client.get("/console").text
    for el in ("alarmBar", "isoFloor", "attnGrid", "gaugeArc", "tankFill", "stockBody"):
        assert f'id="{el}"' in console


OVERVIEW_IDS = (
    "alarmBar alarmText alarmView alarmAck isoFloor attnGrid gaugeArc tankFill stockBody streamPill "
    "navLive navApprovals navAlerts navGaps plantName onlinePill attnDot attnCount attnAlert attnAck "
    "kMttr kMttrUnit kDowntime kCited kAtMachine kRepeat kOpenNote kShift kReply kAudio kCost trendChart "
    "langMix nowLive nowOpen nowEsc nowApprovals nowGaps liveCalls liveFeed floorGrid callsList "
    "approvalsList escalationsList gapsList msgList uploadForm docFile docKind docMachineType "
    "docMachineId uploadStatus docsList evalBtn evalResults setupMachineStatus setupDocsStatus "
    "setupEvalStatus setupCallStatus drawer drawerTitle drawerBody drawerClose main "
    "presentBtn impactStrip safetyBody").split()
TABS = "overview live floor calls approvals alerts safety gaps stock docs eval start".split()


def test_console_keeps_ids_and_tabs():
    html = (STATIC / "console.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    assert not set(OVERVIEW_IDS) - ids
    for tab in TABS:
        assert 'class="nav-item' in html and f'data-tab="{tab}"' in html, tab
        assert f'id="tab-{tab}"' in html, tab


def test_every_local_asset_url_is_versioned():
    for page in PAGES:
        html = (STATIC / page).read_text(encoding="utf-8")
        urls = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
        assert urls
        for url in urls:
            assert re.search(r"\?v=\d+$", url), (page, url)
    for page in PAGES:
        assert not re.search(r'(?:src|href)="https?://', (STATIC / page).read_text(encoding="utf-8"))


def test_console_frame_is_full_window():
    css = (STATIC / "console.css").read_text(encoding="utf-8")
    frame = re.search(r"\.frame\s*\{([^}]*)\}", css).group(1)
    for banned in ("max-width", "border", "radius"):
        assert banned not in frame, banned
    assert "minmax(0, 1fr)" in css and "max-height: 820px" in css


def test_every_overview_card_has_an_info_button():
    html = (STATIC / "console.html").read_text(encoding="utf-8")
    overview = re.search(r'<section id="tab-overview".*?</section>', html, flags=re.S).group(0)
    cards = overview.count("<article")
    assert cards >= 9
    assert overview.count('class="info-btn"') >= cards - 1  # stats card shares the voice key
    js = (STATIC / "console.js").read_text(encoding="utf-8")
    for key in set(re.findall(r'data-info="([^"]+)"', overview)):
        assert re.search(rf"\b{key}:\s*\[", js), key


def test_present_mode_steps_exist_in_console():
    html = (STATIC / "console.html").read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', html))
    js = (STATIC / "present.js").read_text(encoding="utf-8")
    targets = re.findall(r'target:\s*"([^"]+)"', js)
    tabs = re.findall(r'tab:\s*"([^"]+)"', js)
    assert len(targets) == len(tabs) == 8
    assert not set(targets) - ids
    assert set(tabs) <= set(TABS)
    for name in ("presentBar", "presentStep", "presentCaption", "presentPrev", "presentNext", "presentClose"):
        assert name in ids


def test_operator_secure_context_warning():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    m = re.search(r'id="secureWarn"[^>]*>([^<]*)<', html)
    assert m and 'hidden' in html[m.start() - 80:m.start() + 70]
    assert len(m.group(1).split()) <= 6
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "isSecureContext" in js and "secureWarn" in js


def test_http_readback_voice_answer_is_exact_only():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'via = "voice"' in js and "operator_words" in js
    yes = re.search(r"const YES = /(.*)/i;", js).group(1)
    no = re.search(r"const NO = /(.*)/i;", js).group(1)
    assert yes.startswith("^(") and yes.endswith(")$") and no.startswith("^(") and no.endswith(")$")
    assert "aamaam" in yes and "file pannunga" in yes and "illa" in no and "nahi" in no
    assert "Say yes / no" in js and "What should change?" in js
