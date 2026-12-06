"""The single service serves both UIs with safe headers, and the UIs follow the design rules."""

import re

from fastapi.testclient import TestClient

from tests.conftest import ROOT
from tests.helpers import make_world


def test_operator_and_console_are_served(indexed_store):
    app, *_ = make_world(indexed_store)
    with TestClient(app) as client:
        for path, marker in [("/", "composer"), ("/app.js", "toggleMic"), ("/sw.js", "CACHE"),
                             ("/manifest.webmanifest", "standalone"), ("/console/", "loginForm"),
                             ("/console/console.js", "EventSource")]:
            r = client.get(path)
            assert r.status_code == 200 and marker in r.text, path
        r = client.get("/")
        assert "script-src 'self'" in r.headers["content-security-policy"]
        assert r.headers["x-frame-options"] == "DENY"
        assert "microphone=(self)" in r.headers["permissions-policy"]
        stray = client.get("/api/does-not-exist")
        assert stray.status_code == 404 and "<main" not in stray.text


def test_html_has_no_inline_scripts():
    for page in ("web/operator/index.html", "web/console/index.html"):
        html = (ROOT / page).read_text(encoding="utf-8")
        for tag in re.findall(r"<script[^>]*>", html):
            assert "src=" in tag, f"inline script in {page}"
        assert not re.search(r"\son[a-z]+=", html), f"inline handler in {page}"


def test_operator_touch_targets_and_type_sizes():
    css = (ROOT / "web/operator/app.css").read_text(encoding="utf-8")
    assert re.search(r"\.btn \{[^}]*min-height: 64px", css)          # read-back Yes/Change
    assert re.search(r"#text \{[^}]*min-height: 56px", css)          # composer input
    assert re.search(r"\.mic, \.send \{[^}]*min-height: 56px", css)  # mic and send buttons
    size = int(re.search(r"\.msg \.bubble \{[^}]*font-size: (\d+)px", css).group(1))
    assert size >= 18                                                # readable at arm's length
    # red is reserved for hazards: --danger only appears in hazard rules or as its definition
    for m in re.finditer(r"([.#][\w-]+(?:[^{]*))\{([^}]*)\}", css):
        if "var(--danger)" in m.group(2):
            assert "hazard" in m.group(1) or "hz-" in m.group(1) or "pill" in m.group(1), m.group(1)


def test_voice_mode_keeps_chat_input_available():
    css = (ROOT / "web/operator/app.css").read_text(encoding="utf-8")
    js = (ROOT / "web/operator/app.js").read_text(encoding="utf-8")
    assert re.search(r"\.app\[data-call\] \.composer \{[^}]*display: block", css)
    assert "voicePlaceholder" in js


def _luminance(hex_colour: str) -> float:
    rgb = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_colour_contrast_meets_wcag_aa():
    pairs = [
        ("#f2f7f3", "#080b09"),  # text on the graphite field (both apps)
        ("#aab8b0", "#1a251d"),  # muted text on the lightest gradient stop
        ("#12180b", "#b8f35a"),  # ink on the electric-lime primary accent
        ("#ffffff", "#c8102e"),  # white text on the hazard / alert surface
    ]
    for fg, bg in pairs:
        assert contrast(fg, bg) >= 4.5, (fg, bg, round(contrast(fg, bg), 2))
