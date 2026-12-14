"""Emotion detection and stage-direction cleanup for expressive voice & character reactions."""

from __future__ import annotations

import re

VALID_EMOTIONS = ("neutral", "laughing", "happy", "love", "surprised", "sad", "angry")

_LAUGH_STAGE_RE = re.compile(
    r"(?:\*|\(|\[)\s*(?:laughs?|laughing|giggles?|giggling|chuckles?|chuckling|snickers?|lol)\s*(?:\*|\)|\])",
    re.IGNORECASE,
)
_GENERIC_STAGE_RE = re.compile(
    r"(?:\*|\(|\[)\s*(?:smiles?|smiling|smirks?|winks?|winking|blushes?|blushing|sighs?|sighing|"
    r"nods?|nodding|waves?|waving|gasps?|gasping|thinking|pouts?|pouting|cries?|crying|"
    r"shrugs?|grins?|grinning|hugs?|hugging|cheers?|cheering|happy|excited|sad|angry)\s*(?:\*|\)|\])",
    re.IGNORECASE,
)
_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\uFE0F]+",
    flags=re.UNICODE,
)

_EMOTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "laughing",
        re.compile(
            r"(?:laugh|giggle|chuckle|snicker|\bhaha+\b|\bhehe+\b|\blol\b|\blmao\b|😂|🤣|😆)",
            re.IGNORECASE,
        ),
    ),
    (
        "love",
        re.compile(
            r"(?:\bblush|\bi love you|\bluv u|\badore you|\bsweetheart|\bmiss you\b|\bmy heart\b|❤️|💕|💗|💖|🥰|😘|😍)",
            re.IGNORECASE,
        ),
    ),
    (
        "surprised",
        re.compile(
            r"(?:\bgasp|\bwhoa+\b|\bwow+\b|\bno way\b|\bohg\b|\bomg\b|\breally\?!|😲|😮|🤯)",
            re.IGNORECASE,
        ),
    ),
    (
        "sad",
        re.compile(
            r"(?:\bsigh|\bi'?m sorry\b|\bso sorry\b|\bfeel bad\b|\baww no\b|\bsad\b|😢|😭|😔|💔)",
            re.IGNORECASE,
        ),
    ),
    (
        "angry",
        re.compile(
            r"(?:\bpout|\bgrr+\b|\bugh+\b|\bannoying\b|\bhmph\b|😤|😠|😡|💢)",
            re.IGNORECASE,
        ),
    ),
    (
        "happy",
        re.compile(
            r"(?:\bsmile|\bgrin|\byay+\b|\bawesome\b|\bamazing\b|\bglad\b|\bhappy\b|😄|😊|😁|✨|🎉)",
            re.IGNORECASE,
        ),
    ),
]


def detect_emotion(text: str) -> str:
    """Detect the dominant expressive emotion from a companion reply."""
    raw = text or ""
    for emotion, pattern in _EMOTION_PATTERNS:
        if pattern.search(raw):
            return emotion
    return "neutral"


def prepare_speech_text(text: str) -> tuple[str, str]:
    """Return (emotion, clean_spoken_text) without reading stage directions literally."""
    emotion = detect_emotion(text)
    s = text or ""

    # Replace *laughs* / (laughing) / [giggles] cleanly instead of reading "laughing" aloud
    if _LAUGH_STAGE_RE.search(s):
        has_spoken_laugh = bool(re.search(r"\b(?:haha+|hehe+|hahaha+)\b", s, re.IGNORECASE))
        s = _LAUGH_STAGE_RE.sub("" if has_spoken_laugh else " Haha! ", s)

    # Remove markdown links, stage directions (*smiles*, [thinking], (sighs)), formatting, and emojis
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = _GENERIC_STAGE_RE.sub(" ", s)
    s = re.sub(r"[`*_~#]+", "", s)
    s = _EMOJI_RE.sub(" ", s)
    s = re.sub(r"^\s*[-•]\s+", "", s, flags=re.MULTILINE)
    s = re.sub(r"\s+([,!.?])", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return emotion, s
