"""Shared text cleanup at Sonata's model boundary."""

import unicodedata


# These Unicode markers carry no spoken text of their own. Model frontends
# may not consistently ignore them, so a literal marker can corrupt a
# generated utterance. Keep this set explicit rather than removing every
# default-ignorable or format character: ZWJ/ZWNJ and similar characters can
# be meaningful to the surrounding script.
_NON_SPOKEN_MARKERS = frozenset(
    {
        "\u00ad",  # SOFT HYPHEN
        "\u061c",  # ARABIC LETTER MARK
        "\u200e",  # LEFT-TO-RIGHT MARK
        "\u200f",  # RIGHT-TO-LEFT MARK
        "\u202a",  # LEFT-TO-RIGHT EMBEDDING
        "\u202b",  # RIGHT-TO-LEFT EMBEDDING
        "\u202c",  # POP DIRECTIONAL FORMATTING
        "\u202d",  # LEFT-TO-RIGHT OVERRIDE
        "\u202e",  # RIGHT-TO-LEFT OVERRIDE
        "\u2066",  # LEFT-TO-RIGHT ISOLATE
        "\u2067",  # RIGHT-TO-LEFT ISOLATE
        "\u2068",  # FIRST STRONG ISOLATE
        "\u2069",  # POP DIRECTIONAL ISOLATE
        "\u2060",  # WORD JOINER
        "\u206a",  # INHIBIT SYMMETRIC SWAPPING (deprecated)
        "\u206b",  # ACTIVATE SYMMETRIC SWAPPING (deprecated)
        "\u206c",  # INHIBIT ARABIC FORM SHAPING (deprecated)
        "\u206d",  # ACTIVATE ARABIC FORM SHAPING (deprecated)
        "\u206e",  # NATIONAL DIGIT SHAPES (deprecated)
        "\u206f",  # NOMINAL DIGIT SHAPES (deprecated)
        "\ufeff",  # BYTE ORDER MARK / ZERO WIDTH NO-BREAK SPACE
        "\ufffc",  # OBJECT REPLACEMENT CHARACTER
    }
)

# These markers have no sound, but deleting them could join adjacent words.
_NON_SPOKEN_BOUNDARIES = frozenset(
    {
        "\u200b",  # ZERO WIDTH SPACE
        "\u2028",  # LINE SEPARATOR
        "\u2029",  # PARAGRAPH SEPARATOR
    }
)


def sanitize_text(text):
    """Remove curated non-spoken markers from a model-boundary text copy."""

    cleaned = []
    for character in str(text):
        if character in _NON_SPOKEN_MARKERS:
            continue
        if character in _NON_SPOKEN_BOUNDARIES:
            cleaned.append(" ")
            continue
        if unicodedata.category(character) == "Cc":
            # NVDA normally normalizes whitespace before the driver. Preserve
            # a boundary if a literal whitespace control still reaches us;
            # all other C0/C1 controls are protocol plumbing, not speech.
            if character.isspace():
                cleaned.append(" ")
            continue
        cleaned.append(character)
    return "".join(cleaned)


_BIDI_OPENERS = frozenset({"\u202a", "\u202b", "\u202d", "\u202e", "\u2066", "\u2067", "\u2068"})
_BIDI_CLOSERS = frozenset({"\u202c", "\u2069"})
_RTL_LANGUAGE_PREFIXES = frozenset({"ar", "dv", "fa", "he", "ps", "sd", "ur", "yi"})


def _strong_text_direction(text):
    directions = {
        unicodedata.bidirectional(character)
        for character in text
        if unicodedata.bidirectional(character) in {"L", "R", "AL"}
    }
    if directions & {"R", "AL"}:
        return "rtl"
    if "L" in directions:
        return "ltr"
    return None


def _language_direction(language):
    if not language:
        return None
    prefix = str(language).replace("-", "_").split("_", 1)[0].casefold()
    return "rtl" if prefix in _RTL_LANGUAGE_PREFIXES else "ltr"


def repair_bidi_language_switching(speech_sequence, lang_change_type):
    """Repair NVDA-induced bidi language runs before Sonata voice routing.

    NVDA may interpret an override such as RLO as evidence that otherwise Latin
    text is Arabic and insert a LangChangeCommand around it. Suppress only that
    demonstrably false direction/script mismatch. Genuine Arabic or other RTL
    text retains its language command and therefore its normal voice routing.
    """

    result = []
    bidi_depth = 0
    current_language = object()
    pending_language = None

    def append_language(command):
        nonlocal current_language
        language = getattr(command, "lang", None)
        if language == current_language:
            return
        result.append(command)
        current_language = language

    for item in speech_sequence:
        if type(item) is lang_change_type:
            if bidi_depth:
                pending_language = item
            else:
                append_language(item)
            continue

        if type(item) is str:
            if pending_language is not None:
                requested_direction = _language_direction(pending_language.lang)
                content_direction = _strong_text_direction(item)
                if content_direction is None or content_direction == requested_direction:
                    append_language(pending_language)
                pending_language = None

            if item:
                if result and type(result[-1]) is str:
                    result[-1] += item
                else:
                    result.append(item)
            for character in item:
                if character in _BIDI_OPENERS:
                    bidi_depth += 1
                elif character in _BIDI_CLOSERS and bidi_depth:
                    bidi_depth -= 1
            continue

        if pending_language is not None:
            append_language(pending_language)
            pending_language = None
        result.append(item)

    if pending_language is not None:
        append_language(pending_language)
    return result
