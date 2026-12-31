# coding: utf-8

# Copyright (c) 2026 Jim and Jack
# This file is covered by the GNU General Public License.

"""Pure helpers for choosing an installed voice for an NVDA language command."""


def _language_parts(language):
    value = str(language or "").strip().replace("-", "_").casefold()
    if not value:
        return "", ""
    return value, value.split("_", 1)[0]


def voice_language_score(voice, requested_language):
    """Rank how closely a voice matches a requested NVDA language.

    Prefer a voice whose primary language is an exact match, followed by an
    exact entry in its supported-language metadata. Language-only matches are
    accepted when NVDA requests a dialect for which no exact model is installed.
    """
    requested, requested_root = _language_parts(requested_language)
    if not requested:
        return 0

    primary, primary_root = _language_parts(getattr(voice, "language", ""))
    supported = tuple(
        _language_parts(language)
        for language in getattr(voice, "supported_languages", ())
    )
    if primary == requested:
        return 4
    if any(full == requested for full, _root in supported):
        return 3
    if primary_root and primary_root == requested_root:
        return 2
    if any(root and root == requested_root for _full, root in supported):
        return 1
    return 0


def select_voice_for_language(voices, base_voice, requested_language):
    """Choose a matching installed voice without changing the selected voice.

    A matching variant in the selected model family wins over a model from a
    different family. Within each pool, the closest language match wins.
    """
    if not requested_language:
        return base_voice
    # English accent is owned by the selected Kale speaker, not a separate
    # language/Variant. A regional English span must not replace that speaker.
    if base_voice.family_key=='kale-english' and _language_parts(requested_language)[1]=='en':
        return base_voice

    same_family = [
        voice
        for voice in voices
        if voice.family_key == base_voice.family_key and voice is not base_voice
    ]
    # Put the manually selected variant first. Several variants in one family
    # often advertise the same language and therefore receive the same score.
    # Iterating the discovery list directly made its first entry override the
    # user's Variant selection on every NVDA LangChangeCommand.
    same_family.insert(0, base_voice)
    other_voices = [voice for voice in voices if voice not in same_family]
    # New multi-language Kitten size profiles opt in. Keep the selected size
    # across languages rather than silently picking alphabetically-first Mini.
    # Existing families without this declaration retain their exact ordering.
    group=getattr(base_voice,'metadata',{}).get('language_switch_group')
    same_model=[voice for voice in other_voices if group and
                getattr(voice,'metadata',{}).get('language_switch_group')==group]
    for candidates in (same_family, same_model, other_voices):
        best_voice = None
        best_score = 0
        for voice in candidates:
            score = voice_language_score(voice, requested_language)
            if score > best_score:
                best_voice = voice
                best_score = score
        if best_voice is not None:
            return best_voice
    return None


def select_default_voice_for_family(voices, saved_variant, interface_language):
    """Honor a valid saved Variant, otherwise follow NVDA's interface language."""
    voices = list(voices)
    if not voices:
        return None
    saved = next(
        (voice for voice in voices if voice.variant_key == saved_variant),
        None,
    )
    if saved is not None:
        return saved
    return select_voice_for_language(voices, voices[0], interface_language) or voices[0]
