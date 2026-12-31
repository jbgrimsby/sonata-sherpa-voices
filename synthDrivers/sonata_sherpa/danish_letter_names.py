"""Finite names for the qualified Danish Coqui singleton spelling path.

Never parse authored text as directives. These internal constants are qualified
against the installed native engine;they are not a general phoneme API.
"""

IDENTITY = "vits-coqui-da-cv"
REVISION = "c8d05eb4394660d40d7955fa2cee9d025950aa6e"
PROFILE = "da-c8d05eb4-phonetic-v1"
LETTERS = "aeiouyæøå"
_PLANS = {
    # Same installed engine's /æ/ vowel,NOT its English alphabet name A.
    # Stock NVDA also separates a phoneme command from a following XML tag.
    "a": ('<voice xml:lang="en-us">[[\'a]] </voice>', 0x111, "ˈæ"),
    "e": ("[['e:]]", 0x101, "ˈeː"),
    "i": ("[['i:]]", 0x101, "ˈiː"),
    "o": ("[['o]]", 0x101, "ˈo"),
    "u": ("[['u]]", 0x101, "ˈu"),
    "y": ("[['y]]", 0x101, "ˈy"),
    "æ": ("[['?E]]", 0x101, "ˈε"),
    "ø": ("[['Y]]", 0x101, "ˈø"),
    "å": ("[['0]]", 0x101, "ˈɔ"),
}


def name_plan(text, language, profile):
    """Return a literal internal plan only for the exact accepted enum/glyph."""
    if (profile != PROFILE or type(text) is not str
            or text not in tuple(LETTERS + LETTERS.upper())
            or str(language).replace("-", "_").casefold() not in ("da", "da_dk")):
        raise ValueError("Unsupported Danish singleton name request")
    return _PLANS[text.lower()]


def spelling_segments(text, voice, segments, character_mode, factory):
    """Voice-only routing after native dictionaries;never restore an original.

    An observable changed label/silence remains as received. Same-text custom
    matches are not distinguishable here;Jim explicitly accepts the verified
    name on this exact character path. No new dictionary pass or global hook.
    """
    metadata = getattr(voice, "metadata", {})
    if (character_mode is not True or type(text) is not str
            or text not in tuple(LETTERS + LETTERS.upper())
            or not isinstance(metadata, dict)
            or str(getattr(voice, "language", "")).replace("-", "_").casefold() not in ("da", "da_dk")
            or metadata.get("catalog_id") != IDENTITY or metadata.get("engine") != "vits"
            or metadata.get("model_revision") != REVISION
            or len(segments) != 1 or len(segments[0]) != 2
            or segments[0][0] is not voice or segments[0][1] != text):
        return segments
    return [(factory("da", voice), text)]
