"""Real maker manuals: download, page images, exact-phrase highlights, lookup.

The PDFs (Haas, Grundfos, Bucher, Laxmi, AWET) are committed in data/manuals/
so a clone works offline. Copyright stays with each maker; see the NOTICE there.

    python -m app.manuals fetch      # re-download any missing PDF + verify sha256
    python -m app.manuals check      # every curated highlight exists on its page

When a fault is reported, lookup() picks the curated guide for that machine's
manual whose fault words overlap the report, and returns the page image URL,
the boxes of the exact manual sentences to highlight, short steps with page
references, related FAQ and official maker links. If no guide matches, it
falls back to the manual page whose text best matches the report.

Without the PDFs everything still answers from the catalog (steps, FAQ, page
numbers); only images and highlights are missing, and the response says so.
This module never feeds the verified-fix retriever, so eval results do not
change.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIBRARY_FILE = ROOT / "data" / "manual_library.json"
# Committed with the repo so a fresh clone has every page; `fetch` re-downloads
# and verifies them if any are missing.
MANUALS_DIR = ROOT / "data" / "manuals"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
SCALES = (0.6, 1.0, 1.6, 2.2)
_PDF_LOCK = threading.RLock()  # pdfium is not thread-safe
_STOP = {"the", "a", "an", "and", "or", "is", "it", "to", "of", "in", "on", "la", "le",
         "mein", "hai", "ho", "raha", "please", "help", "machine", "cnc", "pump", "loom",
         "varudhu", "konjam", "paarunga", "dekhiye", "has", "with", "from", "for"}


class ManualError(Exception):
    def __init__(self, message: str, status_code: int = 404) -> None:
        super().__init__(message)
        self.status_code = status_code


# --------------------------------------------------------------------- catalog
@lru_cache(maxsize=1)
def library() -> dict:
    with open(LIBRARY_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def documents() -> dict[str, dict]:
    return {d["id"]: d for d in library()["documents"]}


def document(doc_id: str) -> dict:
    doc = documents().get(doc_id)
    if not doc:
        raise ManualError(f"unknown manual: {doc_id}")
    return doc


def pdf_path(doc_id: str, base: Path | None = None) -> Path:
    document(doc_id)
    return (base or MANUALS_DIR) / f"{doc_id}.pdf"


def available(doc_id: str, base: Path | None = None) -> bool:
    p = pdf_path(doc_id, base)
    return p.exists() and p.stat().st_size > 0


def page_label(doc: dict, page: int) -> str:
    """The page number printed on the page (falls back to the PDF index)."""
    printed = page + int(doc.get("label_offset") or 0)
    return str(printed if printed > 0 else page)


def machine_entry(machine_id: str | None) -> dict | None:
    if not machine_id:
        return None
    return library()["machines"].get(machine_id.upper())


def catalog(base: Path | None = None) -> dict:
    """Public listing: documents with availability and the machines they cover."""
    covers: dict[str, list[str]] = {}
    for mid, entry in library()["machines"].items():
        for d in entry["docs"]:
            covers.setdefault(d, []).append(mid)
    docs = []
    for d in library()["documents"]:
        docs.append({
            "id": d["id"], "title": d["title"], "edition": d["edition"],
            "publisher": d["publisher"], "kind": d["kind"], "url": d["url"],
            "home": d.get("home"), "source_note": d["source_note"], "pages": d["pages"],
            "available": available(d["id"], base), "machines": sorted(covers.get(d["id"], [])),
            "label_offset": int(d.get("label_offset") or 0),
            "guides": [{"id": g["id"], "title": g["title"], "page": g["page"],
                        "label": page_label(d, g["page"]), "highlight": g["highlight"],
                        "steps": [s["text"] for s in g["steps"]],
                        "figure": g["figure"] if g.get("figure")
                        and g["figure"].get("doc", d["id"]) == d["id"] else None}
                       for g in library()["guides"] if g["doc"] == d["id"]],
            "faq": [{**f, "label": page_label(d, f["page"])}
                    for f in library()["faq"].get(d["id"], [])],
            "links": library()["links"].get(d["id"], []),
            "cover": f"/api/manuals/{d['id']}/page/1.png?scale=0.6",
        })
    return {"documents": docs, "machines": library()["machines"],
            "downloaded": sum(1 for d in docs if d["available"]), "total": len(docs)}


# ---------------------------------------------------------------------- fetch
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(base: Path | None = None, *, force: bool = False, timeout: float = 120.0,
          log=print) -> dict:
    """Download every manual, verify size + sha256, keep only verified files."""
    base = base or MANUALS_DIR
    base.mkdir(parents=True, exist_ok=True)
    report = {}
    for d in library()["documents"]:
        dest = pdf_path(d["id"], base)
        if dest.exists() and not force and _sha256(dest) == d["sha256"]:
            report[d["id"]] = "present"
            log(f"  ok      {d['id']:13} already verified")
            continue
        tmp = dest.with_suffix(".part")
        try:
            req = urllib.request.Request(d["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as out:
                while chunk := resp.read(1 << 16):
                    out.write(chunk)
            with open(tmp, "rb") as fh:
                if fh.read(5) != b"%PDF-":
                    raise ValueError("not a PDF (the site may block downloads)")
            digest = _sha256(tmp)
            if digest != d["sha256"]:
                raise ValueError(f"sha256 changed upstream ({digest[:12]}...); pages may differ")
            tmp.replace(dest)
            report[d["id"]] = "downloaded"
            log(f"  ok      {d['id']:13} {dest.stat().st_size // 1024} KB")
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            tmp.unlink(missing_ok=True)
            report[d["id"]] = f"failed: {exc}"
            log(f"  FAILED  {d['id']:13} {exc}")
    return report


# --------------------------------------------------------------- pdf helpers
@lru_cache(maxsize=8)
def _open(path: str):
    import pypdfium2 as pdfium  # noqa: PLC0415 - optional at import time
    return pdfium.PdfDocument(path)


def _doc_handle(doc_id: str, base: Path | None = None):
    if not available(doc_id, base):
        raise ManualError(f"{doc_id} is not downloaded; run: python -m app.manuals fetch")
    return _open(str(pdf_path(doc_id, base)))


def _check_page(doc_id: str, page: int, base: Path | None = None) -> int:
    pdf = _doc_handle(doc_id, base)
    if not 1 <= int(page) <= len(pdf):
        raise ManualError(f"{doc_id} has no page {page}")
    return int(page)


def page_text(doc_id: str, page: int, base: Path | None = None) -> str:
    with _PDF_LOCK:
        page = _check_page(doc_id, page, base)
        tp = _doc_handle(doc_id, base)[page - 1].get_textpage()
        return tp.get_text_bounded()


def highlight_boxes(doc_id: str, page: int, phrases: list[str],
                    base: Path | None = None) -> list[dict]:
    """Boxes (0..1, top-left origin) around each phrase found on the page."""
    out: list[dict] = []
    with _PDF_LOCK:
        page = _check_page(doc_id, page, base)
        pg = _doc_handle(doc_id, base)[page - 1]
        # Text rects use page space; the rendered image is the crop box.
        cx0, cy0, cx1, cy1 = pg.get_cropbox()
        width, height = cx1 - cx0, cy1 - cy0
        tp = pg.get_textpage()
        for phrase in phrases:
            phrase = " ".join(str(phrase).split())
            if len(phrase) < 3:
                continue
            searcher = tp.search(phrase, match_case=False, match_whole_word=False)
            hit = searcher.get_next()
            while hit:
                index, count = hit
                for i in range(tp.count_rects(index, count)):
                    left, bottom, right, top = tp.get_rect(i)
                    out.append({
                        "x": round((left - cx0) / width, 4), "y": round((cy1 - top) / height, 4),
                        "w": round((right - left) / width, 4),
                        "h": round((top - bottom) / height, 4), "phrase": phrase,
                    })
                hit = searcher.get_next()
    return out


def render_png(doc_id: str, page: int, scale: float = 1.0, base: Path | None = None) -> bytes:
    """PNG bytes of one page, cached on disk per scale."""
    scale = min(SCALES, key=lambda s: abs(s - float(scale or 1.0)))
    base = base or MANUALS_DIR
    page = _check_page(doc_id, page, base)
    cache = base / "cache" / doc_id / f"{page}@{scale}.png"
    if cache.exists():
        return cache.read_bytes()
    with _PDF_LOCK:
        image = _doc_handle(doc_id, base)[page - 1].render(scale=scale).to_pil()
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(buf.getvalue())
    except OSError:
        pass  # read-only install (e.g. Docker): serve without caching
    return buf.getvalue()


@lru_cache(maxsize=8)
def _page_tokens(path: str) -> list[set[str]]:
    with _PDF_LOCK:
        pdf = _open(path)
        return [_tokens(pdf[i].get_textpage().get_text_bounded()) for i in range(len(pdf))]


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9-]{2,}", (text or "").lower()) if w not in _STOP}


def search(doc_id: str, query: str, limit: int = 5, base: Path | None = None) -> list[dict]:
    """Pages whose text shares the most words with the query."""
    doc = document(doc_id)
    q = _tokens(query)
    if not q or not available(doc_id, base):
        return []
    scored = []
    for i, words in enumerate(_page_tokens(str(pdf_path(doc_id, base)))):
        hit = q & words
        if hit:
            scored.append((len(hit), -i, i + 1, sorted(hit)))
    scored.sort(reverse=True)
    return [{"doc": doc_id, "page": p, "label": page_label(doc, p), "matched": words}
            for _n, _i, p, words in scored[:limit]]


# --------------------------------------------------------------------- lookup
def _page_ref(doc_id: str, page: int, phrases: list[str], base: Path | None,
              caption: str = "") -> dict:
    doc = document(doc_id)
    ref = {"doc": doc_id, "doc_title": doc["title"], "publisher": doc["publisher"],
           "page": page, "label": page_label(doc, page), "caption": caption,
           "image": None, "highlights": [], "available": available(doc_id, base)}
    if ref["available"]:
        ref["image"] = f"/api/manuals/{doc_id}/page/{page}.png"
        try:
            ref["highlights"] = highlight_boxes(doc_id, page, phrases, base)
        except Exception:  # noqa: BLE001 - a missing highlight never blocks the page
            ref["highlights"] = []
    return ref


def _score(guide: dict, words: set[str]) -> int:
    return len(set(guide["match"]) & words)


def guide(guide_id: str | None) -> dict | None:
    return next((g for g in library()["guides"] if g["id"] == guide_id), None)


def lookup(machine_id: str | None, text: str = "", symptoms: list[str] | None = None,
           base: Path | None = None) -> dict | None:
    """The manual page, steps, FAQ and links for a reported fault on a machine."""
    entry = machine_entry(machine_id)
    if not entry:
        return None
    words = _tokens(text) | {s.lower() for s in (symptoms or [])}
    guides = [g for g in library()["guides"] if g["doc"] in entry["docs"]]
    ranked = sorted(guides, key=lambda g: (_score(g, words), -guides.index(g)), reverse=True)
    guide = ranked[0] if ranked and _score(ranked[0], words) > 0 else None

    result = {"machine_id": machine_id.upper(), "model": entry["model"],
              "docs": [{"id": d, "title": document(d)["title"], "kind": document(d)["kind"],
                        "publisher": document(d)["publisher"], "pages": document(d)["pages"],
                        "label_offset": int(document(d).get("label_offset") or 0),
                        "url": document(d)["url"], "available": available(d, base)}
                       for d in entry["docs"]],
              "guide": None, "figure": None, "steps": [], "faq": [], "links": [],
              "match": "none"}
    if guide:
        doc = document(guide["doc"])
        result["match"] = "guide"
        result["guide"] = {"id": guide["id"], "title": guide["title"], "kind": doc["kind"],
                           "source_url": doc["url"], "edition": doc["edition"],
                           **_page_ref(guide["doc"], guide["page"], guide["highlight"], base)}
        fig = guide.get("figure")
        if fig:
            result["figure"] = _page_ref(fig.get("doc", guide["doc"]), fig["page"],
                                         fig.get("highlight", []), base, fig.get("caption", ""))
        for s in guide["steps"]:
            sdoc = document(s.get("doc", guide["doc"]))
            result["steps"].append({"text": s["text"], "doc": sdoc["id"], "page": s["page"],
                                    "label": page_label(sdoc, s["page"])})
    else:
        for d in entry["docs"]:
            hits = search(d, text, limit=1, base=base)
            if hits:
                result["match"] = "search"
                doc = document(d)
                result["guide"] = {"id": None, "title": doc["title"], "kind": doc["kind"],
                                   "source_url": doc["url"], "edition": doc["edition"],
                                   **_page_ref(d, hits[0]["page"], hits[0]["matched"][:4], base)}
                break

    faq_pages = {s["page"] for s in result["steps"]}
    for d in entry["docs"]:
        doc = document(d)
        items = library()["faq"].get(d, [])
        items = sorted(items, key=lambda f: (f["page"] in faq_pages
                                             or bool(_tokens(f["q"] + " " + f["a"]) & words)),
                       reverse=True)
        for f in items:
            result["faq"].append({**f, "doc": d, "label": page_label(doc, f["page"])})
        for link in library()["links"].get(d, []):
            if set(link.get("match", [])) & words or not words:
                result["links"].append({k: link[k] for k in ("title", "url", "kind", "publisher")})
    result["faq"] = result["faq"][:4]
    seen: set[str] = set()
    result["links"] = [x for x in result["links"]
                       if not (x["url"] in seen or seen.add(x["url"]))][:3]
    return result


def check(base: Path | None = None) -> list[str]:
    """Problems: missing files, pages out of range, highlights not on their page."""
    problems = []
    for g in library()["guides"]:
        refs = [(g["doc"], g["page"], g["highlight"])]
        if g.get("figure"):
            f = g["figure"]
            refs.append((f.get("doc", g["doc"]), f["page"], f.get("highlight", [])))
        for doc_id, page, phrases in refs:
            if not available(doc_id, base):
                problems.append(f"{g['id']}: {doc_id} not downloaded")
                continue
            for phrase in phrases:
                if not highlight_boxes(doc_id, page, [phrase], base):
                    problems.append(f"{g['id']}: '{phrase}' not on {doc_id} p{page}")
        for s in g["steps"]:
            doc = document(s.get("doc", g["doc"]))
            if not 1 <= s["page"] <= doc["pages"]:
                problems.append(f"{g['id']}: step page {s['page']} out of range")
    for doc_id, items in library()["faq"].items():
        for f in items:
            if not 1 <= f["page"] <= document(doc_id)["pages"]:
                problems.append(f"faq {doc_id}: page {f['page']} out of range")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Maker manuals: fetch and verify.")
    ap.add_argument("command", choices=["fetch", "check", "list"])
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    if args.command == "fetch":
        print(f"Downloading manuals into {MANUALS_DIR}")
        report = fetch(force=args.force)
        failed = [k for k, v in report.items() if v.startswith("failed")]
        print(f"{len(report) - len(failed)}/{len(report)} manuals ready")
        return 1 if failed else 0
    if args.command == "check":
        problems = check()
        for p in problems:
            print("  " + p)
        print("all highlights verified" if not problems else f"{len(problems)} problems")
        return 1 if problems else 0
    for d in catalog()["documents"]:
        print(f"{'ok ' if d['available'] else '-- '} {d['id']:13} {d['pages']:4}p  {d['title']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
