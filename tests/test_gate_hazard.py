import pytest

from app.voice.hazard import detect_hazards
from app.voice.state import CallState, Draft, GateRejection


def draft(**kw) -> Draft:
    base = dict(machine_id="cnc-3", machine_name="CNC 3", priority="medium",
                assignee_id="murugan", assignee_name="Murugan", description="vibration",
                part_id="brg-7010", part_name="Bearing 7010", qty=1, part_in_stock=True)
    return Draft(**{**base, **kw})


def ready(state: CallState, d: Draft | None = None) -> Draft:
    """Draft -> read-back spoken -> operator replied."""
    d = state.new_draft(d or draft())
    state.on_model_turn_complete()
    state.on_user_input()
    return d


@pytest.mark.parametrize("text,expected", [
    ("spark varudhu, smoke varudhu", {"spark", "smoke"}),
    ("machine la theepori varudhu", {"spark"}),
    ("pugai varudhu", {"smoke"}),
    ("hot oil leak aagudhu", {"hot oil"}),
    ("I can smell burning", {"burning smell"}),
    ("electric shock adichudhu", {"electric shock"}),
    ("current adikkudhu", {"electric shock"}),
    ("தீப்பொறி வருது", {"spark"}),
    ("புகை வருது", {"smoke"}),
    ("fire fire", {"fire"}),
])
def test_hazards_detected(text, expected):
    assert expected <= set(detect_hazards(text))


@pytest.mark.parametrize("text", [
    "CNC 3 la spindle vibration aagudhu", "coolant leak aagudhu", "bearing maathanum", "",
])
def test_no_false_alarm_on_normal_faults(text):
    assert detect_hazards(text) == []


def test_write_rejected_until_confirmed():
    s = CallState("s1")
    with pytest.raises(GateRejection) as e:
        s.require_confirmed("create_work_order", machine_id="cnc-3")
    assert e.value.code == "read_back_required"
    d = s.new_draft(draft())
    with pytest.raises(GateRejection):
        s.require_confirmed("create_work_order", machine_id="cnc-3")
    assert d.digest


def test_cannot_confirm_before_readback_spoken_or_without_operator_reply():
    s = CallState("s1")
    d = s.new_draft(draft())
    with pytest.raises(GateRejection) as e:
        s.confirm(d.digest, "voice", "aamaam")
    assert e.value.code == "readback_not_spoken"
    s.on_model_turn_complete()
    with pytest.raises(GateRejection) as e:
        s.confirm(d.digest, "voice", "aamaam")
    assert e.value.code == "no_operator_reply"
    s.on_user_input()
    s.confirm(d.digest, "voice", "aamaam")
    assert s.confirmed


def test_negative_or_empty_operator_words_do_not_confirm():
    s = CallState("s1")
    d = ready(s)
    for words, code in [("", "no_operator_words"), ("illa medium priority", "operator_did_not_agree"),
                        ("no wait", "operator_did_not_agree")]:
        with pytest.raises(GateRejection) as e:
            s.confirm(d.digest, "voice", words)
        assert e.value.code == code
    assert not s.confirmed


def test_correction_resets_confirmation_and_requires_new_readback():
    s = CallState("s1")
    d1 = ready(s)
    s.confirm(d1.digest, "voice", "aamaam")
    s.require_confirmed("create_work_order", machine_id="cnc-3")
    d2 = s.new_draft(draft(priority="high"))  # operator corrected the priority
    assert not s.confirmed and d2.version == d1.version + 1 and d2.digest != d1.digest
    with pytest.raises(GateRejection):
        s.require_confirmed("create_work_order", machine_id="cnc-3")
    with pytest.raises(GateRejection) as e:  # stale confirmation for the old draft
        s.confirm(d1.digest, "voice", "aamaam")
    assert e.value.code == "stale_confirmation"


def test_mismatched_arguments_rejected_after_confirmation():
    s = CallState("s1")
    s.confirm((d := ready(s)).digest, "voice", "yes")
    with pytest.raises(GateRejection) as e:
        s.require_confirmed("create_work_order", priority="critical")
    assert e.value.code == "draft_mismatch"
    with pytest.raises(GateRejection):
        s.require_confirmed("create_work_order", machine_id="cnc-8")
    assert s.require_confirmed("create_work_order", machine_id=d.machine_id,
                               priority="medium", assignee_id="murugan") is d


def test_button_confirmation_needs_no_words_and_is_audited():
    s = CallState("s1")
    d = s.new_draft(draft())
    s.on_model_turn_complete()
    s.confirm(d.digest, "button")
    assert s.confirmed and s.confirmation_log[-1]["via"] == "button"


def test_wo_id_must_match_the_created_order():
    s = CallState("s1")
    s.confirm(ready(s).digest, "voice", "yes")
    s.wo_id = "WO-1000"
    with pytest.raises(GateRejection):
        s.require_confirmed("reserve_spare", wo_id="WO-9999")
    s.require_confirmed("reserve_spare", wo_id="WO-1000", part_id="brg-7010", qty=1)
