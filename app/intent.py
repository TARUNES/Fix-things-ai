"""Tanglish intent extractor.

Pragmatic keyword/rule-based parser over code-mixed Tamil + English text.
It pulls out: machine id (type + number), symptom keywords, danger terms, and
a priority hint. It does NOT do real language understanding.

LIMITS (documented honestly for the demo):
  * Rule/keyword based, not a trained NLU model. New phrasings or spellings
    ("spindle" vs "spindil", "coolant" vs "kulant") may be missed.
  * Romanised Tamil has no fixed spelling, so we match a curated synonym list.
  * Machine id may be digits or spoken number words (e.g. "CNC 3",
    "C N C three", "cnc munu"). Other names still need the clarify flow.
PRODUCTION would swap this for a fine-tuned multilingual intent model and an
ASR that emits word-level confidence instead of a single transcript score.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .languages import EXTRA_PRIORITY, EXTRA_SYMPTOMS, detect_hazards, normalise_machine_numbers

MACHINE_TYPES = ["CNC", "PUMP", "LOOM"]

# Romanised-Tamil / English synonym buckets -> canonical symptom keyword.
@lru_cache(maxsize=512)
def _word_re(word: str) -> re.Pattern:
    # Short words must be whole words (plus a plain English ending), so "off"
    # does not fire inside "office" or "jam" inside "konjam". Longer stems may
    # prefix a word, so "vibrat" still matches "vibrating".
    w = re.escape(word)
    if len(word) <= 4:
        return re.compile(rf"(?<!\w){w}(?:s|es|ed|ing|y|er|ped|ping)?(?!\w)")
    return re.compile(rf"(?<!\w){w}")


def _word_hit(word: str, text: str) -> bool:
    return bool(_word_re(word).search(text))


SYMPTOM_SYNONYMS = {
    # Matching is by substring, so stems cover inflections ("vibrat" -> vibrating).
    "vibration": ["vibrat", "nadukkam", "adikkudhu", "shake", "shaking"],
    "sound": ["sound", "noise", "noisy", "noicy", "noicey", "osai", "satham", "loud"],
    "leak": ["leak", "ozhukudhu", "ozhuku", "kasivu", "drip", "varudhu"],
    "coolant": ["coolant", "kulant", "coolent"],
    "overheat": ["overheat", "hot", "sudu", "soodu", "heating", "heat"],
    "jam": ["jam", "stuck", "block", "adaippu"],
    "belt": ["belt", "slip", "slipping"],
    "spindle": ["spindle", "spindil"],
    "fuse": ["fuse", "dead", "off", "trip"],
    "thread": ["thread", "nool", "break"],
}

# Live speech is often transcribed in the operator's own script, so the same
# buckets in Tamil, Devanagari, Telugu, Kannada and Malayalam letters.
NATIVE_SYMPTOMS = {
    "vibration": ["வைப்ரேஷன்", "வைப்ரேட்", "அதிர்வு", "நடுக்கம்", "कंपन", "वाइब्रेशन",
                  "వైబ్రేషన్", "కంపనం", "ವೈಬ್ರೇಷನ್", "ಕಂಪನ", "വൈബ്രേഷൻ", "കമ്പനം"],
    "sound": ["சத்தம்", "சத்தமா", "ஓசை", "நாய்ஸ்", "நாய்ஸி", "आवाज", "आवाज़", "शोर", "नॉइज़",
              "శబ్దం", "సౌండ్", "ಶಬ್ದ", "ಸೌಂಡ್", "ശബ്ദം", "സൗണ്ട്"],
    "leak": ["லீக்", "கசிவு", "ஒழுகு", "लीक", "रिसाव", "टपक", "లీక్", "ಲೀಕ್", "ಸೋರಿಕೆ",
             "ലീക്ക്", "ചോർച്ച"],
    "coolant": ["கூலன்ட்", "கூலண்ட்", "கூலன்", "कूलेंट", "कूलैंट", "కూలెంట్", "ಕೂಲಂಟ್", "കൂളന്റ്"],
    "overheat": ["ஹீட்", "சூடு", "சூடா", "வெப்பம்", "ஓவர்ஹீட்", "गरम", "गर्म", "हीट", "ओवरहीट",
                 "వేడి", "హీట్", "ಬಿಸಿ", "ಹೀಟ್", "ചൂട്", "ഹീറ്റ്"],
    "jam": ["ஜாம்", "மாட்டிக்", "அடைப்பு", "जाम", "अटक", "జామ్", "ಜಾಮ್", "ജാം"],
    "belt": ["பெல்ட்", "बेल्ट", "బెల్ట్", "ಬೆಲ್ಟ್", "ബെൽറ്റ്"],
    "spindle": ["ஸ்பிண்டில்", "ஸ்பின்டில்", "ஸ்பிண்டல்", "स्पिंडल", "స్పిండిల్", "ಸ್ಪಿಂಡಲ್", "സ്പിൻഡിൽ"],
    "fuse": ["ஃபியூஸ்", "பியூஸ்", "फ्यूज", "फ्यूज़", "ఫ్యూజ్", "ಫ್ಯೂಸ್", "ഫ്യൂസ്"],
    "thread": ["நூல்", "த்ரெட்", "धागा", "దారం", "ದಾರ", "നൂൽ"],
}

# Retrieval words for each bucket: added to the search text so a report in any
# script or spelling still meets the English words in tickets and manuals.
SEARCH_WORDS = {
    "vibration": "vibration", "sound": "noise sound", "leak": "leak", "coolant": "coolant",
    "overheat": "overheating heat", "jam": "jam", "belt": "belt slipping",
    "spindle": "spindle", "fuse": "fuse blown", "thread": "thread break",
}

# Danger terms -> immediate human escalation. Mix of English + Tamil.
DANGER_TERMS = [
    "spark", "sparks", "theepori", "thee pori", "poritharu", "smoke", "pukai",
    "pugai", "புகை", "தீப்பொறி", "நெருப்பு", "fire", "flame", "neruppu",
    "burning", "burning smell", "erigiradhu", "karug", "shock", "current adikudhu",
    "current adikkudhu", "electric shock", "மின்சாரம் தாக்", "hot oil",
    "sudu oil", "sudana oil", "hot-oil", "blast",
]

PRIORITY_HINTS = {
    "high": ["urgent", "high", "seekiram", "romba", "immediately", "udane"],
    "medium": ["medium", "normal priority"],
    "low": ["low", "later", "appuram"],
}

# Speech-to-text often writes machine numbers as words.  Keep this local and
# deterministic so a machine id never depends on a network NLU service.
NUMBER_WORDS = {
    "onnu": "1", "ondru": "1", "one": "1",
    "rendu": "2", "irandu": "2", "two": "2",
    "moonu": "3", "munu": "3", "three": "3", "thri": "3",
    "naalu": "4", "nalu": "4", "four": "4",
    "anju": "5", "ainthu": "5", "five": "5",
    "aaru": "6", "six": "6",
    "yezhu": "7", "ezhu": "7", "seven": "7",
    "ettu": "8", "eight": "8",
    "onbadhu": "9", "ombodhu": "9", "nine": "9",
    "pathu": "10", "ten": "10",
}


def normalise_spoken(text: str) -> str:
    """Normalise common ASR spellings: 'C N C three' / 'cnc munu' -> 'cnc 3'."""
    low = f" {text.lower()} "
    low = re.sub(r"\bc\s*n\s*c\b", " cnc ", low)
    low = re.sub(r"सीएनसी|சிஎன்சி|సిఎన్‌సి|ಸಿಎನ್‌ಸಿ|സിഎൻസി", " cnc ", low)
    # Multilingual number words, only directly after a machine type.
    low = normalise_machine_numbers(low)
    low = re.sub(
        r"\b(?:c|see|si)\s*(?:n|en|and)\s*(?:c|see|si)\b", " cnc ", low
    )
    low = re.sub(r"\bpump\b|\bpamp\b", " pump ", low)
    low = re.sub(r"\bloom\b|\blum\b", " loom ", low)
    for word, digit in NUMBER_WORDS.items():
        low = re.sub(rf"\b{re.escape(word)}\b", f" {digit} ", low)
    return low


@dataclass
class Intent:
    raw: str
    confidence: float
    machine_type: str | None = None
    machine_number: int | None = None
    machine_id: str | None = None
    symptoms: list[str] = field(default_factory=list)
    danger: list[str] = field(default_factory=list)
    priority: str | None = None

    @property
    def has_clear_machine(self) -> bool:
        return self.machine_id is not None


def extract(text: str, confidence: float = 1.0) -> Intent:
    low = normalise_spoken(text)
    intent = Intent(raw=text, confidence=confidence)

    # Machine type + number, e.g. "cnc 3", "C N C three", "pump2".
    for mtype in MACHINE_TYPES:
        m = re.search(rf"{mtype.lower()}\s*[-#]?\s*(\d+)", low)
        if m:
            intent.machine_type = mtype
            intent.machine_number = int(m.group(1))
            intent.machine_id = f"{mtype}-{intent.machine_number}"
            break
        if mtype.lower() in low:  # type mentioned but no number
            intent.machine_type = mtype

    for canon, words in SYMPTOM_SYNONYMS.items():
        extra = EXTRA_SYMPTOMS.get(canon, [])
        native = NATIVE_SYMPTOMS.get(canon, [])
        # Native-script words: plain substring (Indic vowel signs break \w boundaries).
        if any(_word_hit(w, low) for w in (*words, *extra)) or any(w in text for w in native):
            intent.symptoms.append(canon)

    # Rule-based danger terms plus the six-language hazard detector. Both can
    # only add hazards; nothing downstream may remove one.
    danger = [d for d in DANGER_TERMS if d in low]
    for label in detect_hazards(text):
        if label not in danger:
            danger.append(label)
    intent.danger = danger

    # Whole words only: "slow" must not mean "low priority".
    for level, words in PRIORITY_HINTS.items():
        extra = EXTRA_PRIORITY.get(level, [])
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in (*words, *extra)):
            intent.priority = level
            break

    return intent
