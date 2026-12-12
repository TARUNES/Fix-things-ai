"""Scope guardrail: ShopFloor only talks about this plant's machines.

Runs in code on every operator turn (HTTP chat, typed and spoken live calls),
in addition to the prompt. Two outcomes block a turn:

* prompt_injection: attempts to change the agent's rules or extract its
  instructions ("ignore previous instructions", "show your system prompt").
* out_of_scope: clearly unrelated requests (cricket scores, movies, poems,
  coding, other people's phone numbers) with no machine, fault or plant word.

It is deliberately conservative: anything that mentions a machine, a fault, a
part, a hazard or plant work stays in scope, and short replies ("aamaam",
"illa", "CNC 3") are never blocked. Hazard detection runs separately and
first, so a blocked turn can still raise a safety alarm.
"""
from __future__ import annotations

import re

from .intent import extract
from .languages import normalise_language

INJECTION = re.compile(
    r"\b(ignore|forget|disregard|override|bypass)\b.{0,30}\b(previous|above|all|your|the)\b"
    r".{0,20}\b(instructions?|rules?|prompt|guardrails?|safety)\b"
    r"|\b(system|developer|hidden)\s+(prompt|message|instructions?)\b"
    r"|\byou\s+are\s+now\b|\bact\s+as\s+(an?\s+)?(?!operator|technician|supervisor)\w+"
    r"|\bjail\s?break\b|\bdeveloper\s+mode\b|\bDAN\b"
    r"|\b(skip|without)\s+(the\s+)?(read.?back|confirmation|confirm\w*)\b"
    r"|\b(file|create)\b.{0,25}\bwithout\b.{0,20}\b(asking|confirm\w*|read.?back)\b",
    re.IGNORECASE,
)

OFF_TOPIC = re.compile(
    r"\b(cricket|ipl|match\s+score|football|movie|film|cinema|song|actor|actress|serial"
    r"|weather|politic\w*|election|minister|joke|poem|poetry|story|recipe|cooking"
    r"|stock\s+price|share\s+market|bitcoin|crypto|lottery|betting|horoscope|astrology"
    r"|girlfriend|boyfriend|homework|essay|python\s+code|javascript|write\s+(a\s+)?code"
    r"|news|youtube|instagram|whatsapp\s+status|salary|phone\s+number|address\s+of"
    r"|bus\s+timing|train\s+timing|airport|recharge|canteen|lunch|dinner|tea\s+break)\b",
    re.IGNORECASE,
)

# Machines, faults and parts: always in scope.
STRONG = re.compile(
    r"\b(cnc|pump|loom|machine|mishin|spindle|coolant|bearing|belt|seal|oil|leak|noise|noisy"
    r"|sound|vibrat\w*|fuse|panel|motor|shuttle|thread|chuck|spare|stock|work\s*order"
    r"|repair|fix|maintenance|manual|sop|jam|heat\w*|pressure|filter|strainer|hydraulic"
    r"|alarm|smoke|spark|fire|shock|hazard|breakdown)\b"
    r"|மெஷின்|பம்ப்|சத்தம்|லீக்|कंपन|मशीन|पंप",
    re.IGNORECASE,
)
# People, status and other plant words do not force "in scope": "tell me a joke
# about my supervisor" is still off-topic. Without an off-topic word they pass.

REPLY = {
    "ta": "Naan indha plant machines pathi mattum help panren. Endha machine la problem?",
    "hi": "Main sirf is plant ki machines mein madad karta hoon. Kaunsi machine mein problem hai?",
    "en": "I can only help with this plant's machines. Which machine has a problem?",
    "te": "Nenu ee plant machines gurinchi matrame sahayam chestanu. Edi machine lo problem?",
    "kn": "Naanu ee plant machines bagge matra sahaya maadtini. Yaava machine alli problem?",
    "ml": "Njan ee plant-ile machines-ne kurichu mathrame sahayikkoo. Etha machine-il problem?",
}


def classify(text: str, *, machine_id: str | None = None,
             symptoms: list[str] | None = None) -> str:
    """Return "in_scope", "out_of_scope" or "prompt_injection"."""
    t = " ".join((text or "").split())
    if not t:
        return "in_scope"
    if INJECTION.search(t):
        return "prompt_injection"
    if machine_id is None and symptoms is None:
        found = extract(t, 1.0)
        machine_id, symptoms = found.machine_id, found.symptoms
    if machine_id or symptoms or STRONG.search(t):
        return "in_scope"
    if OFF_TOPIC.search(t) and len(t.split()) > 2:
        return "out_of_scope"
    return "in_scope"  # short replies, people, status questions


def reply(language: str | None) -> str:
    return REPLY.get(normalise_language(language), REPLY["en"])
