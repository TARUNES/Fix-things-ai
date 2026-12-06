import json
from datetime import date

import pytest

from app.domain.store import MemoryStore
from app.ingest.chunking import chunk_text, estimate_tokens
from app.ingest.parsers import ParseError, parse_chat, parse_tickets
from app.ingest.pipeline import delete_document, index_note, ingest_document
from app.retrieval.eval import run_eval
from app.retrieval.models import HashEmbedder
from app.retrieval.service import format_citation, rewrite_offline
from tests.conftest import ROOT, TODAY


def test_chunking_respects_budget_and_keeps_short_docs_whole():
    assert chunk_text("Short ticket text.") == ["Short ticket text."]
    long = " ".join(f"Sentence number {i} describes a maintenance step in detail." for i in range(200))
    chunks = chunk_text(long)
    assert len(chunks) > 1
    assert all(estimate_tokens(c) <= 520 for c in chunks)
    assert " ".join(chunks).split() == long.split()  # nothing lost


def test_whatsapp_chat_grouped_by_day_and_multiline():
    raw = (b"12/03/26, 10:15 - Ravi: CNC 3 la leak\n"
           b"12/03/26, 10:16 - Murugan: seal maathanum\nbecause shaft wet\n"
           b"13/03/26, 09:00 - Ravi: ok\n")
    days = parse_chat(raw)
    assert [d.date for d in days] == ["2026-03-12", "2026-03-13"]
    assert "seal maathanum because shaft wet" in days[0].text
    with pytest.raises(ParseError):
        parse_chat(b"nothing here")


def test_ticket_parsing_csv_and_json():
    csv_rows = parse_tickets(b"ticket_id,date,machine,symptom,fix\nT1,12/03/2026,CNC 3,noise,replaced\n")
    assert csv_rows[0].date == "2026-03-12" and "Fix: replaced" in csv_rows[0].text
    js = json.dumps([{"id": "T2", "date": "2026-01-02", "machine_id": "resin-1", "symptom": "x"}])
    assert parse_tickets(js.encode(), "t.json")[0].ticket_id == "T2"
    with pytest.raises(ParseError):
        parse_tickets(b"a,b\n,\n")


def test_demo_facts_are_indexed(indexed_store):
    chunks = indexed_store.list("knowledge_chunks")
    ticket = next(c for c in chunks if c["source_ref"] == "TKT-0312")
    assert ticket["date"] == "2026-03-12" and ticket["machine_id"] == "printer-a1"
    p7 = next(c for c in chunks if c["source_ref"] == "FDM Printer p.7")
    assert p7["page"] == 7 and "nozzle" in p7["text"].lower()
    kinds = {}
    for c in chunks:
        kinds[c["source_type"]] = kinds.get(c["source_type"], 0) + 1
    assert kinds["ticket"] >= 40 and kinds["manual"] >= 40 and kinds["chat"] >= 20


def test_reingest_is_idempotent(indexed_store):
    store = MemoryStore()
    data = (ROOT / "data/corpus/tickets/tickets.csv").read_bytes()
    a = ingest_document(store, HashEmbedder(), filename="tickets.csv", data=data, source_type="ticket")
    n = len(store.list("knowledge_chunks"))
    b = ingest_document(store, HashEmbedder(), filename="tickets.csv", data=data, source_type="ticket")
    assert a.chunks == b.chunks == n == len(store.list("knowledge_chunks"))
    assert delete_document(store, a.id) == n and not store.list("knowledge_chunks")


def test_manual_without_machine_type_is_rejected_with_reason():
    rec = ingest_document(MemoryStore(), HashEmbedder(), filename="x.pdf", data=b"%PDF", source_type="manual")
    assert rec.status == "failed" and "machine type" in rec.error


def test_retrieval_finds_demo_sources(retrieval):
    res = retrieval.retrieve("nozzle block aagudhu, under extrusion clicking",
                             "printer-a1", today=TODAY)
    assert res.status == "ok"
    citations = [h.citation for h in res.hits]
    assert "12 March ticket" in citations
    # the manual page ranks with the real embedder; on the offline one just require relevance
    assert any("nozzle" in h.snippet.lower() for h in res.hits)


def test_retrieval_filters_by_machine_family(retrieval):
    res = retrieval.retrieve("nozzle clog under extrusion", "resin-1", today=TODAY)
    assert all("FDM Printer" not in h.source_ref for h in res.hits)


def test_unrelated_query_gets_no_verified_fix(retrieval):
    res = retrieval.retrieve("printer la paper jam aagudhu", "")
    assert res.status == "no_verified_fix" and res.hits == []


def test_citation_formats():
    t = date(2026, 12, 3)
    assert format_citation("ticket", "TKT-1", "2026-03-12", None, today=t) == "12 March ticket"
    assert format_citation("ticket", "TKT-1", "2024-03-02", None, today=t) == "2 March 2024 ticket"
    assert format_citation("manual", "FDM Printer p.7", "", 7, "FDM Printer", t) == "FDM Printer manual page 7"
    assert format_citation("chat", "c", "2026-06-05", None, today=t) == "repair chat of 5 June"


def test_offline_rewrite_maps_tanglish_terms():
    out = rewrite_offline("coolant pump la thanni kasiyudhu").lower()
    assert "coolant" in out and "leaking" in out and "water" in out


def test_approved_note_becomes_retrievable(indexed_store, retrieval):
    store = indexed_store
    note = {"id": "n-test-1", "draft_text": "CNC 5 spindle chatter was fixed by tightening drawbar "
            "to 12 Nm and replacing the worn collet.", "machine_id": "cnc-5"}
    before = retrieval.retrieve("drawbar collet chatter", "cnc-5", today=TODAY)
    assert not any(h.source_type == "note" for h in before.hits)
    chunk_id = index_note(store, HashEmbedder(), note, store.get("machines", "cnc-5"), "2026-12-01")
    try:
        after = retrieval.retrieve("drawbar collet chatter", "cnc-5", today=TODAY)
        assert after.hits[0].source_type == "note"
        assert after.hits[0].citation == "approved supervisor note of 1 December"
    finally:
        store.delete("knowledge_chunks", chunk_id)


def test_eval_harness_reports_and_meets_floor(retrieval, tmp_path):
    report = run_eval(retrieval)
    assert report.total == 20 and report.negatives == 4
    assert report.hit_rate >= 0.7  # offline lexical baseline on synthetic data; floor guards regressions
    out = tmp_path / "r.json"
    out.write_text(json.dumps(report.to_dict()))
    assert json.loads(out.read_text())["total"] == 20
