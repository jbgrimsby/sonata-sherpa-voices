"""Request-local installed neural fallback ordering, never a saved selection."""
from copy import copy

from .language_switching import voice_language_score


def identity(voice):
    return str(getattr(voice, "key", "")) or str(id(voice))


def candidates(voices, source, language):
    """Finite installed inventory only;one attempt per identity,correct language.

    Never use a foreign-language model merely because it is neural. No model
    loads,filesystem scans,word preparation or preference writes in this plan.
    """
    seen = {identity(source), *getattr(source, "_sonata_fallback_excluded", ())}
    remaining = []
    for voice in voices:
        key = identity(voice)
        if key in seen or getattr(voice, "properties", {}).get("engine") == "espeak":
            continue
        seen.add(key)
        if voice_language_score(voice, language) > 0:
            remaining.append(voice)
    family = getattr(source, "family_key", None)
    group = getattr(source, "metadata", {}).get("language_switch_group")

    def rank(pair):
        index, voice = pair
        affinity = (
            0 if family and getattr(voice, "family_key", None) == family else
            1 if group and getattr(voice, "metadata", {}).get("language_switch_group") == group else 2
        )
        return affinity, -voice_language_score(voice, language), index

    return tuple(voice for _, voice in sorted(enumerate(remaining), key=rank))


def bind(voice, source):
    """Own runtime/speaker state and retry history without touching discovery."""
    result = copy(voice)
    result._sonata_fallback_excluded = tuple(dict.fromkeys((
        *getattr(source, "_sonata_fallback_excluded", ()), identity(source),
    )))
    return result


def recovery_candidates(voices, source, language, interface_language=None, text=None):
    """Requested-language voices first, then a compatible UI-language voice.

    The second pool is only for already-prepared ordinary ASCII speech. It is
    not language detection and does not rename/reformat any text. Spelling and
    protected dictionary fragments opt out at the caller. Non-ASCII/unknown
    input retains the existing requested-language/eSpeak route.
    """
    requested = candidates(voices, source, language)
    if (not interface_language or type(text) is not str or not 0 < len(text) <= 16384
            or not any("a" <= ch.lower() <= "z" for ch in text)
            or any(not (" " <= ch <= "~" or ch in "\t\r\n") for ch in text)):
        return requested
    from .script_routing import supports_latin
    seen = {identity(voice) for voice in requested}
    return requested + tuple(
        voice for voice in candidates(voices, source, interface_language)
        if identity(voice) not in seen and supports_latin(voice)
    )
