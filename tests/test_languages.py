"""Six-language safety: hazards, refusals and spoken machine numbers."""
import pytest

from app.gate import GateRejection, WriteGate
from app.intent import extract
from app.languages import (
    LANGUAGE_CODES,
    QUICK_REPLIES,
    STATE_LABELS,
    detect_hazards,
    is_affirmative,
    is_negative_confirmation,
    language_catalog,
    normalise_language,
)


@pytest.mark.parametrize("text,label", [
    # Tanglish / Tamil
    ("CNC 6 panel la smoke varudhu", "smoke"),
    ("machine la theepori varudhu", "spark"),
    ("pugai varudhu", "smoke"),
    ("sudu oil leak aagudhu", "hot oil"),
    ("current adikkudhu", "electric shock"),
    ("தீப்பொறி வருது", "spark"),
    ("புகை வருது", "smoke"),
    # Hindi / Hinglish
    ("panel se dhuaan nikal raha hai", "smoke"),
    ("machine mein aag lag gayi", "fire"),
    ("chingari aa rahi hai", "spark"),
    ("mujhe current laga", "electric shock"),
    ("garam tel gir raha hai", "hot oil"),
    ("kuch jal raha hai smell aa rahi", "burning smell"),
    ("पैनल से धुआं निकल रहा है", "smoke"),
    ("मशीन में आग", "fire"),
    ("चिंगारी निकल रही है", "spark"),
    # English
    ("there are sparks from the panel", "spark"),
    ("I smell burning", "burning smell"),
    ("hot oil spraying", "hot oil"),
    ("got an electric shock", "electric shock"),
    # Telugu
    ("panel nundi pogalu vastunnayi", "smoke"),
    ("machine lo nippu vachindi", "fire"),
    ("current kottindi", "electric shock"),
    ("vedi nune leak avuthundi", "hot oil"),
    ("ప్యానెల్ నుండి పొగ వస్తోంది", "smoke"),
    ("నిప్పు వచ్చింది", "fire"),
    # Kannada
    ("panel inda hoge bartide", "smoke"),
    ("machine alli benki bantu", "fire"),
    ("current hodeyitu", "electric shock"),
    ("bisi enne sorike", "hot oil"),
    ("ಹೊಗೆ ಬರ್ತಿದೆ", "smoke"),
    ("ಬೆಂಕಿ ಹತ್ತಿದೆ", "fire"),
    # Malayalam
    ("panel il ninnu pukayundu", "smoke"),
    ("machine il thee pidichu", "fire"),
    ("current adichu", "electric shock"),
    ("choodu enna ozhukunnu", "hot oil"),
    ("പുക വരുന്നു", "smoke"),
    ("തീപ്പൊരി വരുന്നു", "spark"),
])
def test_hazards_detected_in_six_languages(text, label):
    assert label in detect_hazards(text)
    # and the intent extractor (which drives escalation) sees it too
    assert extract(text).danger


@pytest.mark.parametrize("text", [
    "CNC 3 la spindle vibration aagudhu", "coolant leak aagudhu", "bearing maathanum",
    "the machine thread is breaking", "fan noise varudhu", "loom 2 belt slip avuthundi",
    "pump 1 coolant leak ho raha hai", "CNC 6 panel alli fuse hogide",
    "spindle il vibration undu", "machine slow ga undi", "the bearing is worn", "",
    "aagudhu", "theek hai", "pukar rahe hain", "hogide",
])
def test_no_false_alarm_on_normal_faults(text):
    assert detect_hazards(text) == []


@pytest.mark.parametrize("words", [
    "illa, medium priority", "venam", "nahi, medium karo", "ruko", "galat hai", "no wait",
    "kaadu", "vaddu", "beda", "alla", "venda", "இல்ல", "नहीं", "వద్దు", "ಬೇಡ", "വേണ്ട",
])
def test_negative_words_never_confirm(words):
    assert is_negative_confirmation(words)
    assert not is_affirmative(words)


@pytest.mark.parametrize("words", [
    "aamaam", "seri", "haan, theek hai", "yes go ahead", "avunu, sare", "haudu", "athe, sheri",
])
def test_affirmatives(words):
    assert is_affirmative(words)
    assert not is_negative_confirmation(words)


@pytest.mark.parametrize("text", [
    "CNC teen mein spindle vibration", "CNC three spindle vibration", "cnc munu la vibration",
    "CNC moodu lo vibration", "CNC mooru alli vibration", "CNC moonnu il vibration",
    "C N C three la vibration", "सीएनसी तीन vibration",
])
def test_spoken_machine_numbers_resolve_to_cnc3(text):
    assert extract(text).machine_id == "CNC-3"


def test_number_words_only_after_machine_type():
    # Hindi "do" (two) must not become a digit in normal speech.
    assert extract("bearing change do").machine_id is None
    assert extract("pump do mein leak").machine_id == "PUMP-2"


def test_gate_rejects_negative_voice_answer_in_every_language():
    class D:  # minimal draft
        digest = "abc"
        version = 1
        machine_id, priority, part_sku = "CNC-3", "high", ""

    for words in ("nahi", "kaadu", "beda", "venda", "illa"):
        gate = WriteGate()
        gate.issue_readback(D, spoken=True)
        gate.mark_operator_input()
        with pytest.raises(GateRejection) as exc:
            gate.confirm(D, "abc", via="voice", operator_words=words)
        assert exc.value.code == "operator_did_not_agree"


def test_language_catalog_complete():
    assert set(LANGUAGE_CODES) == {"ta", "hi", "en", "te", "kn", "ml"}
    for code in LANGUAGE_CODES:
        assert len(QUICK_REPLIES[code]) >= 5
        assert set(STATE_LABELS[code]) >= {"listening", "thinking", "speaking"}
    assert len(language_catalog()) == 6
    assert normalise_language("hi-IN") == "hi"
    assert normalise_language("Telugu") == "te"
    assert normalise_language(None) == "ta"
