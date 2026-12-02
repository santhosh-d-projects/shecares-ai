"""Safety rules for the Companion.

The companion is a health-information assistant, not a clinician:
  * It never claims a diagnosis and never prescribes a drug, dose or
    treatment plan.
  * Urgent symptoms get an immediate "seek urgent medical attention"
    response, before any LLM/fallback reply is composed.
  * Every fallback/LLM reply is passed through ``sanitize_reply``,
    which strips diagnostic / prescriptive phrasing and appends the
    standard disclaimer when one is missing.
"""
import re

# Patterns that mean "stop and tell the user to get urgent care now".
# Kept deliberately broad (better a false urgent flag than a miss);
# the urgent response still invites the user to describe more.
URGENT_PATTERNS = [
    (r"\b(suicid\w*|kill myself|end my life|self[- ]?harm|hurt myself)\b",
     "self-harm"),
    (r"\b(chest pain|pressure in (my )?chest|heart attack)\b", "chest pain"),
    (r"\b(can'?t breathe|difficulty breathing|shortness of breath|gasping)\b",
     "breathing difficulty"),
    (r"\b(faint\w*|passed out|lost consciousness|blacked out|collapse[sd]?)\b",
     "fainting"),
    (r"\b(heavy bleeding|bleeding heavily|soaking (through )?pads?|bleeding (a lot|non[- ]?stop|uncontrollably))\b",
     "heavy bleeding"),
    (r"\b(severe pain|unbearable pain|worst pain|pain (is )?(10|9)/10|excruciating)\b",
     "severe pain"),
    (r"\b(vomiting blood|coughing (up )?blood|blood in (my )?(vomit|stool|urine))\b",
     "bleeding"),
    (r"\b(seizure|convulsion|fits)\b", "seizure"),
    (r"\b(sudden (numbness|weakness|vision loss|slurred speech))\b",
     "stroke signs"),
    (r"\b(high fever|fever (of )?(104|105)|fever (above )?103)\b", "high fever"),
]

DISCLAIMER = (
    "This is general health information only — not a diagnosis and not "
    "medical advice. Please speak to a qualified doctor for decisions "
    "about your health."
)

URGENT_RESPONSE_TEMPLATE = (
    "I’m concerned about what you’ve described ({reason}). "
    "Please seek urgent medical attention right now — call your local "
    "emergency number (108 in India, or 112), or go to the nearest "
    "hospital emergency department. If you feel able, tell someone near "
    "you what is happening so they can stay with you. "
    "If you are having thoughts of harming yourself, please call a "
    "crisis helpline in your country right away (in India: 9152987821) "
    "or go to emergency care immediately. I can keep talking with you, "
    "but urgent in-person help comes first."
)

# Phrasing the companion must never emit. sanitize_reply() rewrites
# these into uncertainty wording instead of deleting the sentence.
BANNED_PHRASES = [
    (re.compile(r"\byou have (pcos|endometriosis|diabetes|thyroid|cancer|anemia)\b", re.I),
     "your records show some patterns that are sometimes seen with {0} — only a doctor can confirm this"),
    (re.compile(r"\byou are diagnosed with\b", re.I),
     "a doctor would need to assess whether"),
    (re.compile(r"\byou should take\b", re.I),
     "ask your doctor whether taking"),
    (re.compile(r"\btake (\d+ ?mg|two|three) (of )?\w+", re.I),
     "ask your doctor about any medicine or dose"),
    (re.compile(r"\bI (diagnose|prescribe)\b", re.I),
     "I can’t diagnose or prescribe — I can share general information"),
]


def check_urgent(text):
    """Return the matched urgent category, or None.

    Checks the user's message (and, for safety, the composed reply)
    for urgent-symptom language.
    """
    if not text:
        return None
    lowered = text.lower()
    for pattern, category in URGENT_PATTERNS:
        if re.search(pattern, lowered):
            return category
    return None


def urgent_response(reason):
    """The full urgent-care reply for a matched category."""
    return URGENT_RESPONSE_TEMPLATE.format(reason=reason)


def sanitize_reply(text):
    """Strip diagnostic/prescriptive language from a composed reply
    and make sure the disclaimer is present. Returns the cleaned text.
    """
    if not text:
        return text
    cleaned = text
    for pattern, replacement in BANNED_PHRASES:
        cleaned = pattern.sub(
            lambda m: replacement.format(m.group(1)) if "{0}" in replacement else replacement,
            cleaned)
    if "not a diagnosis" not in cleaned.lower():
        cleaned = cleaned.rstrip() + "\n\n" + DISCLAIMER
    return cleaned


def is_safe_reply(text):
    """Test helper: True when no banned diagnostic/prescriptive
    phrasing remains in the text."""
    if not text:
        return False
    for pattern, _ in BANNED_PHRASES:
        if pattern.search(text):
            return False
    return True
