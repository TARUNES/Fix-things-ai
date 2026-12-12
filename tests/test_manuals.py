"""Maker manuals: catalog integrity, lookup, highlights, rendering, API.

Runs offline: a tiny generated PDF stands in for the downloaded manuals. When
the real PDFs are present (python -m app.manuals fetch), every curated
highlight is also checked against the real page.
"""
import json
import sys
from pathlib import Path

import pytest

from app import manuals

DATA = Path(__file__).resolve().parent.parent / "data"
PHRASE = "Check the coolant level each eight-hour shift"


def make_pdf(lines_per_page: list[list[str]]) -> bytes:
    """A minimal valid PDF with Helvetica text, one list of lines per page."""
    objs: list[bytes] = []
    kids = []
    n_pages = len(lines_per_page)
    font_id = 3 + 2 * n_pages
    for i, lines in enumerate(lines_per_page):
        page_id, content_id = 3 + 2 * i, 4 + 2 * i
        kids.append(f"{page_id} 0 R")
        ops = "".join(f"BT /F1 12 Tf 72 {720 - 20 * k} Td ({t}) Tj ET\n" for k, t in enumerate(lines))
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Contents {content_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>".encode())
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}endstream".encode())
    head = [b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {n_pages} >>".encode()]
    body = head + objs + [b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, obj in enumerate(body, start=1):
        offsets.append(len(out))
        out += f"{num} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(body) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(body) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _modules():
    # `fresh` re-imports the app, so patch both this file's module and the live one.
    live = sys.modules.get("app.manuals", manuals)
    return {id(m): m for m in (manuals, live)}.values()


def _clear_caches():
    for m in _modules():
        m._open.cache_clear()
        m._page_tokens.cache_clear()


@pytest.fixture
def no_manuals(tmp_path, monkeypatch):
    for m in _modules():
        monkeypatch.setattr(m, "MANUALS_DIR", tmp_path / "manuals")
    _clear_caches()
    yield tmp_path / "manuals"
    _clear_caches()


@pytest.fixture
def fake_mill(no_manuals):
    """A 3-page stand-in for haas_mill with the curated phrase on page 2."""
    no_manuals.mkdir(parents=True)
    pdf = make_pdf([["Introduction"], ["7.2 Daily Maintenance", PHRASE, "Wipe the spindle taper"],
                    ["Tool changer alarm reset"]])
    (no_manuals / "haas_mill.pdf").write_bytes(pdf)
    return no_manuals


# ------------------------------------------------------------------ catalog
def test_every_machine_has_a_manual_and_guides_point_at_real_pages():
    lib = manuals.library()
    machine_ids = {m["id"] for m in json.loads((DATA / "machines.json").read_text(encoding="utf-8"))}
    assert set(lib["machines"]) == machine_ids
    docs = manuals.documents()
    for mid, entry in lib["machines"].items():
        assert entry["model"] and entry["docs"], mid
        assert all(d in docs for d in entry["docs"]), mid
        assert any(g["doc"] in entry["docs"] for g in lib["guides"]), f"{mid} has no guide"
    for g in lib["guides"]:
        doc = docs[g["doc"]]
        assert 1 <= g["page"] <= doc["pages"] and g["highlight"] and g["steps"], g["id"]
        for s in g["steps"]:
            assert 1 <= s["page"] <= docs[s.get("doc", g["doc"])]["pages"], g["id"]
    for doc_id, items in lib["faq"].items():
        assert all(1 <= f["page"] <= docs[doc_id]["pages"] for f in items), doc_id
    for d in lib["documents"]:
        assert d["url"].startswith("https://") and len(d["sha256"]) == 64
        assert d["kind"] in ("maker", "reference", "brochure")
    for items in lib["links"].values():
        assert all(x["url"].startswith("https://") for x in items)


def test_printed_page_labels():
    mill = manuals.document("haas_mill")
    assert manuals.page_label(mill, 395) == "375"  # printed page number
    assert manuals.page_label(manuals.document("grundfos_crt"), 11) == "11"


# ------------------------------------------------------------------ lookup
def test_lookup_picks_the_fault_guide_without_the_pdf(no_manuals):
    r = manuals.lookup("CNC-3", "CNC 3 coolant leak", ["coolant", "leak"])
    assert r["model"] == "Haas VF-2" and r["match"] == "guide"
    g = r["guide"]
    assert g["id"] == "mill_coolant" and g["label"] == "375"
    assert g["available"] is False and g["image"] is None and g["highlights"] == []
    assert [s["label"] for s in r["steps"]][:2] == ["375", "375"]
    assert r["faq"] and r["faq"][0]["page"] in {s["page"] for s in r["steps"]}
    assert all(x["url"].startswith("https://") for x in r["links"])


def test_lookup_routes_each_family_to_its_own_manual(no_manuals):
    cases = {("CNC-1", "coolant not flowing"): "lathe_coolant",
             ("CNC-6", "control panel fuse blown"): "mill_electrical",
             ("PUMP-1", "seal leak"): "grundfos_seal",
             ("PUMP-2", "hydraulic unit noisy"): "bucher_trouble",
             ("LOOM-1", "shuttle jam thread break"): "loom_shuttle",
             ("LOOM-2", "belt slipping"): "loom_drive"}
    for (mid, text), guide in cases.items():
        assert manuals.lookup(mid, text)["guide"]["id"] == guide, mid
    assert manuals.lookup("NOPE-1", "x") is None


def test_service_maps_tamil_words_before_lookup(fresh, no_manuals):
    # "satham" is Tamil for noise; the synonym bucket maps it to "sound".
    m = fresh.service.manual_for("PUMP-2", "Pump 2 la satham varudhu")
    assert m["guide"]["id"] == "bucher_trouble"


def test_past_fixes_rank_same_machine_first(fresh, no_manuals):
    fixes = fresh.service.past_fixes("CNC-3", "spindle vibration coolant leak")
    assert fixes and fixes[0]["machine_id"] == "CNC-3" and fixes[0]["same_machine"]
    assert fixes[0]["source"] == "Ticket 2026-03-12"
    assert fresh.service.past_fixes("NOPE-9", "x") == []


def test_diagnose_returns_manual_and_previous_fixes(fresh, no_manuals):
    r = fresh.client.post("/diagnose", json={"transcript": "CNC 3 la spindle vibration, coolant leak",
                                             "confidence": 0.95}).json()
    assert r["action"] == "diagnose"
    m = r["manual"]
    assert m["model"] == "Haas VF-2" and m["guide"]["doc"] == "haas_mill"
    assert any(f["source"] == "Ticket 2026-03-12" for f in m["past_fixes"])


def test_refusal_carries_no_manual(fresh, no_manuals):
    r = fresh.client.post("/diagnose", json={"transcript": "CNC 3 office lunch menu enna",
                                             "confidence": 0.95}).json()
    assert r["action"] == "none" and "manual" not in r


# ------------------------------------------------------------- pdf handling
def test_highlight_render_and_search_on_a_real_pdf(fake_mill):
    boxes = manuals.highlight_boxes("haas_mill", 2, [PHRASE, "not on this page"])
    assert boxes and all(b["phrase"] == PHRASE for b in boxes)
    for b in boxes:
        assert 0 <= b["x"] < 1 and 0 <= b["y"] < 1 and 0 < b["w"] <= 1 and 0 < b["h"] < 0.1
    png = manuals.render_png("haas_mill", 2, 1.0)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert (fake_mill / "cache" / "haas_mill" / "2@1.0.png").exists()
    assert manuals.search("haas_mill", "tool changer alarm")[0]["page"] == 3
    with pytest.raises(manuals.ManualError):
        manuals.render_png("haas_mill", 99)


def test_lookup_falls_back_to_manual_text_search(fake_mill):
    r = manuals.lookup("CNC-4", "tool changer alarm")
    assert r["match"] == "search" and r["guide"]["page"] == 3


def test_manual_api(fresh, fake_mill):
    c = fresh.client
    cat = c.get("/api/manuals").json()
    assert cat["total"] == 6 and cat["downloaded"] == 1
    mill = next(d for d in cat["documents"] if d["id"] == "haas_mill")
    assert mill["available"] and "CNC-3" in mill["machines"] and mill["guides"]
    r = c.get("/api/manuals/haas_mill/page/2.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert "immutable" in r.headers["cache-control"]
    page = c.get(f"/api/manuals/haas_mill/page/2?q={PHRASE}").json()
    # Printed label would be 2-20 < 1, so the PDF index is shown instead.
    assert page["highlights"] and page["label"] == "2"
    assert c.get("/api/manuals/haas_mill/search?q=alarm").json()["results"][0]["page"] == 3
    assert c.get("/api/manuals/haas_lathe/page/1.png").status_code == 404  # not downloaded
    assert c.get("/api/manuals/nope/page/1.png").status_code == 404
    assert c.get("/api/manuals/haas_mill/page/9.png").status_code == 404
    assert c.get("/api/manuals/lookup?machine_id=PUMP-1&q=seal leak").json()["guide"]["id"] == "grundfos_seal"
    assert c.get("/api/manuals/lookup?machine_id=NOPE-1").status_code == 404


def test_fetch_rejects_a_page_that_is_not_a_pdf(no_manuals, monkeypatch):
    class Fake:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1):
            out, self.body = self.body[:n], self.body[n:]
            return out

    monkeypatch.setattr(manuals.urllib.request, "urlopen",
                        lambda req, timeout=0: Fake(b"<html>Just a moment...</html>"))
    report = manuals.fetch(log=lambda *_: None)
    assert all(v.startswith("failed: not a PDF") for v in report.values())
    assert not list(no_manuals.glob("*.pdf")) and not list(no_manuals.glob("*.part"))


def test_fetch_rejects_a_changed_file(no_manuals, monkeypatch):
    pdf = make_pdf([["hello"]])

    class Fake:
        def __init__(self): self.body = pdf
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n=-1):
            out, self.body = self.body[:n], self.body[n:]
            return out

    monkeypatch.setattr(manuals.urllib.request, "urlopen", lambda req, timeout=0: Fake())
    report = manuals.fetch(log=lambda *_: None)
    assert all("sha256 changed" in v for v in report.values())


@pytest.mark.skipif(not all(manuals.available(d["id"]) for d in manuals.library()["documents"]),
                    reason="real manuals not downloaded (python -m app.manuals fetch)")
def test_every_curated_highlight_is_on_its_real_page():
    assert manuals.check() == []


# ------------------------------------------------------------------ UI wiring
STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def test_qr_uses_wifi_address_when_shared_on_lan(fresh, monkeypatch):
    import dataclasses
    m = fresh.main
    local = {"Host": "127.0.0.1:8000"}
    # Not shared: the QR keeps the address the console was opened on.
    assert fresh.client.get("/api/qr?machine_id=CNC-3", headers=local).json()["base"].startswith("http://127.0.0.1")
    monkeypatch.setattr(m, "settings", dataclasses.replace(m.settings, bind_host="0.0.0.0",
                                                           bind_port=8000, public_base_url=""))
    monkeypatch.setattr(m, "lan_ip", lambda: "192.168.0.3")
    assert fresh.client.get("/api/qr?machine_id=CNC-3", headers=local).json()["base"] == "http://192.168.0.3:8000"
    # An explicit https tunnel always wins.
    r = fresh.client.get("/api/qr?machine_id=CNC-3&base=https://x.trycloudflare.com", headers=local).json()
    assert r["base"] == "https://x.trycloudflare.com"


def test_operator_and_console_render_the_manual():
    index = (STATIC / "index.html").read_text(encoding="utf-8")
    app_js = (STATIC / "app.js").read_text(encoding="utf-8")
    for el in ("manualCard", "manualSheet", "manualPage", "manualMarks", "manualSteps", "manualFixes"):
        assert f'id="{el}"' in index
    assert 'case "manual"' in app_js and "showManual(r.manual)" in app_js
    console = (STATIC / "console.html").read_text(encoding="utf-8")
    console_js = (STATIC / "console.js").read_text(encoding="utf-8")
    assert 'id="mvModal"' in console and 'id="manualsGrid"' in console
    assert "/api/manuals" in console_js and "machineManualHtml" in console_js
