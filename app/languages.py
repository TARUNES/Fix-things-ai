"""Six-language safety and speech helpers.

Languages: Tanglish (Tamil + English), Hindi / Hinglish, English, Telugu,
Kannada and Malayalam, in Latin (romanised) and native scripts.

Everything here is deterministic and offline. The model may *add* a hazard,
but these rules can never be switched off by it: a missed hazard is worse
than a false alarm, so ambiguous fire/smoke/shock words err toward alarm.

LIMITS: keyword rules, not a trained classifier. Romanised spellings vary;
add new spellings to the lists below and to data/eval/hazards.json.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Languages
# ---------------------------------------------------------------------------
LANGUAGES: dict[str, dict] = {
    "ta": {"locale": "ta-IN", "name": "Tamil / Tanglish", "native": "தமிழ்"},
    "hi": {"locale": "hi-IN", "name": "Hindi / Hinglish", "native": "हिन्दी"},
    "en": {"locale": "en-IN", "name": "English (India)", "native": "English"},
    "te": {"locale": "te-IN", "name": "Telugu", "native": "తెలుగు"},
    "kn": {"locale": "kn-IN", "name": "Kannada", "native": "ಕನ್ನಡ"},
    "ml": {"locale": "ml-IN", "name": "Malayalam", "native": "മലയാളം"},
}
LANGUAGE_CODES = tuple(LANGUAGES)
DEFAULT_LANGUAGE = "ta"


def normalise_language(code: str | None) -> str:
    """Accept 'ta', 'ta-IN', 'Tamil' etc. Unknown values fall back to Tamil."""
    if not code:
        return DEFAULT_LANGUAGE
    raw = str(code).strip().lower()
    short = raw.split("-")[0].split("_")[0]
    if short in LANGUAGES:
        return short
    for key, meta in LANGUAGES.items():
        if raw in meta["name"].lower():
            return key
    return DEFAULT_LANGUAGE


# ---------------------------------------------------------------------------
# Hazards
# ---------------------------------------------------------------------------
# Latin-script patterns use word boundaries. Native-script patterns are plain
# substrings because Indic combining marks break \b. Native fire words that
# appear inside unrelated words (Tamil/Malayalam "தீ"/"തീ") are only matched
# in fire phrases.
_LATIN: dict[str, list[str]] = {
    "spark": [
        r"spark(?:s|ing|ed)?", r"theepori", r"thee\s*pori", r"theeppori", r"poritharu",
        r"chingaa?ri(?:yan|yaan)?", r"nippu\s*ravva", r"nippuravva", r"kidi\s+bar",
    ],
    "smoke": [
        r"smok(?:e|es|ing|ed|y)", r"pugai", r"pukai", r"puka(?:yil|yum|yundu?|yanu)?",
        r"dhu+a+n?", r"dhuwan", r"dhuan", r"pogalu", r"poga\s+(?:vastundi|vasthundi|vastondi|vachindi)",
        r"hoge",
    ],
    "fire": [
        r"fire", r"flames?", r"neruppu", r"aag", r"thee", r"thee\s*pid\w*", r"theepid\w*",
        r"nippu", r"benki", r"thee\s+pidichu",
    ],
    "burning smell": [
        r"burn(?:t|ing)?(?:\s+(?:smell|odou?r))?", r"smell\s+of\s+burn\w*", r"karug\w*",
        r"erigiradhu", r"eriyura", r"jal\s+rah[aie]", r"jalne\s+k[aie]",
        r"kaalu(?:tundi|thundi|tunna)", r"suttu\s+(?:vaasane|vasane)", r"kariyunna",
    ],
    "hot oil": [
        r"hot\s*-?\s*oil", r"sudu\s+(?:oil|ennai)", r"su?da?na\s+(?:oil|ennai)",
        r"soodana\s+(?:oil|ennai)", r"oil\s+(?:sudu|soodu)", r"garam\s+(?:tel|oil)",
        r"vedi\s+n(?:oo|u)ne", r"bisi\s+y?enne", r"chood(?:u|ulla)?\s+enna",
    ],
    "electric shock": [
        r"(?:electric(?:al)?\s+)?shock(?:ed|ing)?", r"current\s+adik\w*", r"current\s+adich\w*",
        r"current\s+(?:laga|lagaa|lag\s+gaya|lag\s+gayi|lagta)", r"current\s+kott\w*",
        r"current\s+hode\w*", r"current\s+hodith\w*", r"min\s*kasivu",
        r"(?:bijli|current)\s+ka\s+jhatka", r"karant\s+laga",
    ],
}
_NATIVE: dict[str, list[str]] = {
    "spark": ["தீப்பொறி", "चिंगारी", "నిప్పురవ్వ", "ಕಿಡಿ", "തീപ്പൊരി"],
    "smoke": ["புகை", "धुआं", "धुआँ", "धुंआ", "పొగ", "ಹೊಗೆ", "പുക"],
    "fire": ["தீப்பிடி", "நெருப்பு", "आग", "నిప్పు", "ಬೆಂಕಿ", "തീപിടി", "തീ പിടി"],
    "burning smell": ["எரியும் வாசனை", "கருகிய", "जलने की", "కాలుతున్న",
                      "ಸುಟ್ಟ ವಾಸನೆ", "കരിഞ്ഞ മണം"],
    "hot oil": ["சூடான எண்ணெய்", "गरम तेल", "गर्म तेल", "వేడి నూనె",
                "ಬಿಸಿ ಎಣ್ಣೆ", "ചൂട് എണ്ണ", "ചൂടുള്ള എണ്ണ"],
    "electric shock": ["மின்சாரம் தாக்", "करंट लग", "करंट लगा", "करंट का झटका",
                       "కరెంట్ కొట్ట", "ಕರೆಂಟ್ ಹೊಡೆ", "ഷോക്ക്", "കറന്റ് അടിച്ചു"],
}
HAZARD_LABELS = tuple(_LATIN)
_LATIN_RX = {
    label: re.compile(r"\b(?:" + "|".join(pats) + r")\b", re.IGNORECASE)
    for label, pats in _LATIN.items()
}


def detect_hazards(text: str | None) -> list[str]:
    """Return hazard labels mentioned in `text`, in a stable order."""
    if not text:
        return []
    found: list[str] = []
    for label in HAZARD_LABELS:
        if _LATIN_RX[label].search(text) or any(w in text for w in _NATIVE[label]):
            found.append(label)
    return found


# ---------------------------------------------------------------------------
# "No" answers: these words must never count as a spoken yes
# ---------------------------------------------------------------------------
_NEG_LATIN = [
    "no", "nope", "nah", "wait", "stop", "wrong", "not", "cancel", "change", "hold on",
    "illa", "illai", "venam", "vendaam", "vendam", "maathu", "maatru", "correct pannu",
    "nahi", "nahin", "nai", "ruko", "galat", "mat", "badlo",
    "vaddu", "kaadu", "ledu", "aagu", "aapu",
    "beda", "alla", "nillisi",
    "venda", "venta", "nirthu",
]
_NEG_NATIVE = [
    "இல்ல", "வேண்டாம்", "நிறுத்து",
    "नहीं", "नही", "मत", "रुको", "गलत",
    "వద్దు", "కాదు", "లేదు", "ఆపు",
    "ಬೇಡ", "ಇಲ್ಲ", "ಅಲ್ಲ", "ನಿಲ್ಲಿಸಿ",
    "വേണ്ട", "ഇല്ല", "അല്ല", "നിർത്ത്",
]
_NEG_RX = re.compile(
    r"\b(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in _NEG_LATIN) + r")\b",
    re.IGNORECASE,
)


def is_negative_confirmation(text: str | None) -> bool:
    if not text:
        return False
    return bool(_NEG_RX.search(text)) or any(w in text for w in _NEG_NATIVE)


AFFIRMATIVE_WORDS = [
    "aamaam", "aama", "amaam", "seri", "sari", "ok", "okay", "yes", "yeah", "confirm",
    "confirmed", "go ahead", "file pannunga", "pannunga",
    "haan", "han", "haa", "ha ji", "theek hai", "thik hai", "jee",
    "avunu", "sare", "cheyandi",
    "haudu", "howdu", "sari",
    "athe", "sheri", "cheyyu",
    "ஆமாம்", "சரி", "हाँ", "हां", "ठीक है", "అవును", "సరే", "ಹೌದು", "ಸರಿ", "അതെ", "ശരി",
]
_AFF_RX = re.compile(
    r"\b(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+")
                        for w in AFFIRMATIVE_WORDS if w.isascii()) + r")\b",
    re.IGNORECASE,
)


def is_affirmative(text: str | None) -> bool:
    """A clear yes with no negative word in it."""
    if not text or is_negative_confirmation(text):
        return False
    return bool(_AFF_RX.search(text)) or any(
        w in text for w in AFFIRMATIVE_WORDS if not w.isascii())


# ---------------------------------------------------------------------------
# Spoken machine numbers
# ---------------------------------------------------------------------------
# Only applied directly after a machine type ("cnc teen", "pump moodu") so
# short words like Hindi "do" (two) or "mat" never collide with normal speech.
MACHINE_NUMBER_WORDS: dict[str, str] = {
    # English / Tanglish
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "onnu": "1", "ondru": "1", "rendu": "2", "irandu": "2", "moonu": "3", "munu": "3",
    "thri": "3", "naalu": "4", "nalu": "4", "anju": "5", "ainthu": "5", "aaru": "6",
    "yezhu": "7", "ezhu": "7", "ettu": "8", "onbadhu": "9", "ombodhu": "9", "pathu": "10",
    # Hindi
    "ek": "1", "do": "2", "teen": "3", "tin": "3", "char": "4", "chaar": "4",
    "paanch": "5", "panch": "5", "chhe": "6", "chhah": "6", "che": "6", "saat": "7",
    "aath": "8", "nau": "9", "das": "10",
    # Telugu
    "okati": "1", "moodu": "3", "mudu": "3", "naalugu": "4", "nalugu": "4", "aidu": "5",
    "edu": "7", "yedu": "7", "enimidi": "8", "yenimidi": "8", "tommidi": "9", "padi": "10",
    # Kannada
    "ondu": "1", "eradu": "2", "mooru": "3", "muru": "3", "naalku": "4", "nalku": "4",
    "elu": "7", "yelu": "7", "entu": "8", "yentu": "8", "ombattu": "9", "hattu": "10",
    # Malayalam
    "randu": "2", "moonnu": "3", "munnu": "3", "anchu": "5", "onpathu": "9", "ombathu": "9",
    # Native script (common ASR output)
    "तीन": "3", "दो": "2", "एक": "1", "चार": "4", "आठ": "8",
    "மூன்று": "3", "இரண்டு": "2", "ஒன்று": "1", "எட்டு": "8",
    "మూడు": "3", "రెండు": "2", "ఒకటి": "1", "ఎనిమిది": "8",
    "ಮೂರು": "3", "ಎರಡು": "2", "ಒಂದು": "1", "ಎಂಟು": "8",
    "മൂന്ന്": "3", "രണ്ട്": "2", "ഒന്ന്": "1", "എട്ട്": "8",
}
_MACHINE_WORDS_RX = re.compile(
    r"\b(cnc|pump|loom)\s*[-#]?\s*("
    + "|".join(sorted((re.escape(w) for w in MACHINE_NUMBER_WORDS), key=len, reverse=True))
    + r")(?=$|[\s,.?!])",
    re.IGNORECASE,
)


def normalise_machine_numbers(text: str) -> str:
    """'cnc teen' / 'CNC moodu' / 'pump മൂന്ന്' -> 'cnc 3' / 'pump 3'."""
    def _swap(m: re.Match) -> str:
        word = m.group(2).lower()
        return f"{m.group(1)} {MACHINE_NUMBER_WORDS.get(word, m.group(2))}"

    return _MACHINE_WORDS_RX.sub(_swap, text)


# ---------------------------------------------------------------------------
# Multilingual symptom / priority hints (merged into intent.extract)
# ---------------------------------------------------------------------------
EXTRA_SYMPTOMS: dict[str, list[str]] = {
    "vibration": ["kampan", "hil raha", "kampisthundi", "kampana", "alugaadu", "vibrate"],
    "sound": ["awaaz", "aawaz", "shor", "sabdam", "shabda", "shabdam", "sound"],
    "leak": ["tapak", "risaav", "kaaruthundi", "karutundi", "sorike", "soruthide",
             "chorcha", "ozhukunnu", "leak"],
    "overheat": ["garam ho", "vedi ga", "bisi aagide", "choodakunnu", "choodu"],
    "jam": ["atak", "phas gaya", "irukkupoyindi", "sikkihakide", "kudungi"],
    "belt": ["patta", "belt"],
    "fuse": ["fuse", "band ho", "aagipoyindi", "nintuhoyitu", "ninnu poyi"],
    "thread": ["dhaaga", "daaram", "daara", "nool"],
}
EXTRA_PRIORITY: dict[str, list[str]] = {
    "high": ["jaldi", "turant", "tvaraga", "twaraga", "bega", "vegam", "urgent"],
    "medium": ["medium", "madhyam"],
    "low": ["baad mein", "tarvata", "aamele", "pinne"],
}

# ---------------------------------------------------------------------------
# UI copy per language (served by /api/languages)
# ---------------------------------------------------------------------------
STATE_LABELS: dict[str, dict[str, str]] = {
    "ta": {"idle": "தயார்", "connecting": "இணைக்கிறேன்", "listening": "கேட்கிறேன்",
           "thinking": "யோசிக்கிறேன்", "speaking": "பேசுகிறேன்", "reconnecting": "மீண்டும் இணைக்கிறேன்"},
    "hi": {"idle": "तैयार", "connecting": "जोड़ रहा हूँ", "listening": "सुन रहा हूँ",
           "thinking": "सोच रहा हूँ", "speaking": "बोल रहा हूँ", "reconnecting": "फिर से जोड़ रहा हूँ"},
    "en": {"idle": "Ready", "connecting": "Connecting", "listening": "Listening",
           "thinking": "Thinking", "speaking": "Speaking", "reconnecting": "Reconnecting"},
    "te": {"idle": "సిద్ధం", "connecting": "కలుపుతున్నాను", "listening": "వింటున్నాను",
           "thinking": "ఆలోచిస్తున్నాను", "speaking": "మాట్లాడుతున్నాను", "reconnecting": "మళ్ళీ కలుపుతున్నాను"},
    "kn": {"idle": "ಸಿದ್ಧ", "connecting": "ಸಂಪರ್ಕಿಸುತ್ತಿದ್ದೇನೆ", "listening": "ಕೇಳುತ್ತಿದ್ದೇನೆ",
           "thinking": "ಯೋಚಿಸುತ್ತಿದ್ದೇನೆ", "speaking": "ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ", "reconnecting": "ಮರುಸಂಪರ್ಕ"},
    "ml": {"idle": "തയ്യാർ", "connecting": "ബന്ധിപ്പിക്കുന്നു", "listening": "കേൾക്കുന്നു",
           "thinking": "ആലോചിക്കുന്നു", "speaking": "സംസാരിക്കുന്നു", "reconnecting": "വീണ്ടും ബന്ധിപ്പിക്കുന്നു"},
}
QUICK_REPLIES: dict[str, list[dict[str, str]]] = {
    "ta": [{"label": "Aamaam", "text": "aamaam"},
           {"label": "Medium priority", "text": "Illa, medium priority"},
           {"label": "CNC 3 status", "text": "CNC 3 status enna"},
           {"label": "History", "text": "CNC 3 service history sollunga"},
           {"label": "Stock", "text": "bearing stock irukka"}],
    "hi": [{"label": "Haan", "text": "haan, theek hai"},
           {"label": "Medium priority", "text": "nahi, medium priority karo"},
           {"label": "CNC 3 status", "text": "CNC 3 ka status kya hai"},
           {"label": "History", "text": "CNC 3 ki service history batao"},
           {"label": "Stock", "text": "bearing stock mein hai kya"}],
    "en": [{"label": "Yes", "text": "yes, go ahead"},
           {"label": "Medium priority", "text": "no, make it medium priority"},
           {"label": "CNC 3 status", "text": "what is the status of CNC 3"},
           {"label": "History", "text": "service history of CNC 3"},
           {"label": "Stock", "text": "is the bearing in stock"}],
    "te": [{"label": "Avunu", "text": "avunu, sare"},
           {"label": "Medium priority", "text": "kaadu, medium priority"},
           {"label": "CNC 3 status", "text": "CNC 3 status enti"},
           {"label": "History", "text": "CNC 3 service history cheppandi"},
           {"label": "Stock", "text": "bearing stock lo unda"}],
    "kn": [{"label": "Haudu", "text": "haudu, sari"},
           {"label": "Medium priority", "text": "beda, medium priority"},
           {"label": "CNC 3 status", "text": "CNC 3 status enu"},
           {"label": "History", "text": "CNC 3 service history heli"},
           {"label": "Stock", "text": "bearing stock ide na"}],
    "ml": [{"label": "Athe", "text": "athe, sheri"},
           {"label": "Medium priority", "text": "alla, medium priority"},
           {"label": "CNC 3 status", "text": "CNC 3 status entha"},
           {"label": "History", "text": "CNC 3 service history parayu"},
           {"label": "Stock", "text": "bearing stock undo"}],
}
# Short, deterministic stop-the-machine line per language (hazard screen + fallback agent).
HAZARD_LINES: dict[str, str] = {
    "ta": "Idhu safety issue. Machine ah safe ah stop panni, thalli nillunga. Supervisor ku alert pochu.",
    "hi": "Yeh safety issue hai. Machine ko safely band karke door ho jaiye. Supervisor ko alert bhej diya.",
    "en": "This is a safety issue. Stop the machine safely and step away. The supervisor has been alerted.",
    "te": "Idi safety issue. Machine ni safe ga aapi dooranga undandi. Supervisor ki alert pampamu.",
    "kn": "Idu safety issue. Machine annu safe aagi nillisi doora hogi. Supervisor ge alert kaluhisidhe.",
    "ml": "Ithu safety issue aanu. Machine safe aayi nirthi maari nilkku. Supervisor-ine alert cheythu.",
}

LANGUAGE_EVAL_PHRASES: dict[str, dict[str, list[str]]] = {
    "ta": {"normal": ["CNC 3 la spindle vibration varudhu", "coolant leak aagudhu"],
           "hazard": ["panel la pugai varudhu"]},
    "hi": {"normal": ["CNC 3 spindle mein vibration hai", "coolant leak ho raha hai"],
           "hazard": ["panel se dhuaan nikal raha hai"]},
    "en": {"normal": ["spindle vibration on CNC 3", "coolant is leaking"],
           "hazard": ["there are sparks from the panel"]},
    "te": {"normal": ["CNC 3 spindle lo vibration undi", "coolant leak avuthundi"],
           "hazard": ["panel nundi pogalu vastunnayi"]},
    "kn": {"normal": ["CNC 3 spindle alli vibration ide", "coolant leak aagthide"],
           "hazard": ["panel inda hoge bartide"]},
    "ml": {"normal": ["CNC 3 spindle il vibration undu", "coolant leak aakunnu"],
           "hazard": ["panel il ninnu pukayundu"]},
}


def language_catalog() -> list[dict]:
    return [
        {"code": code, **meta, "states": STATE_LABELS[code],
         "quick_replies": QUICK_REPLIES[code], "hazard_line": HAZARD_LINES[code]}
        for code, meta in LANGUAGES.items()
    ]
