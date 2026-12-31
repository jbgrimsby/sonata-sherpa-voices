"""Finite approved African review identifiers, not conventional letter names.

Tigrinya: native 'letter' plus decimal Unicode identifier, digit by digit.
Dinka: documented generic standalone eight; narrator dialect is not asserted.
See validation-records/africa-release-scopes-20261223.json.gz for scope/evidence.
"""
import unicodedata

REVISION = 'africa-f3b81a61-hybrid-20261107-v1'
TIGRINYA = {
    'ኧ': 'ፊደል ኣርባዕተ ሸውዓተ ሸውዓተ ሓሙሽተ',  # decimal 4775
    'ፇ': 'ፊደል ኣርባዕተ ትሽዓተ ሰለስተ ሓሙሽተ',  # decimal 4935
}
DINKA_EIGHT = 'bɛ̈t'
# Unicode NamesList U+0190 and U+1ECD. English references, not native readings.
_ENGLISH_REVIEW_NAMES = {
    ('nzi', 'Ɛ'): ('nzi', 'Latin capital letter open E'),
    ('yo', 'ọ'): ('yor', 'Latin small letter O with dot below'),
}


def selected(metadata, code):
    return (isinstance(metadata, dict)
        and metadata.get('engine') == 'pocket_native'
        and metadata.get('catalog_id') == 'africa-tts-big-fast-6l'
        and metadata.get('model_revision') == REVISION
        and metadata.get('pocket_family') == 'africa'
        and metadata.get('pocket_bundle') == 'africa-tts-' + code
        and metadata.get('africa_language') == code)


def standalone_eight(text, metadata):
    if not selected(metadata, 'din') or not isinstance(text, str):
        return None
    raw = text.strip()
    if len(raw) == 1 and raw.isdecimal() and unicodedata.decimal(raw) == 8:
        return DINKA_EIGHT
    return None


def english_review_name(text, language, metadata):
    """Name only the exact admitted glyph on its matching African model."""
    entry = _ENGLISH_REVIEW_NAMES.get((language, text))
    if entry is not None:
        model_language, name = entry
        if selected(metadata, model_language):
            return name
    return None


def repair(packet, text, language, metadata, *, digits=True):
    # Called only from the explicit character-packet owner. Preserve existing
    # names and attached grapheme clusters; never infer an original parent.
    if language in ('ti', 'tir') and selected(metadata, 'tir'):
        return [(raw, TIGRINYA[raw], 'bundled_unicode_decimal_identifier')
                if words is None and raw in TIGRINYA else (raw, words, kind)
                for raw, words, kind in packet]
    if digits and language == 'din' and standalone_eight(text, metadata):
        return [(raw, DINKA_EIGHT, 'bundled_dinka_standalone_eight')
                if raw == text and words == raw else (raw, words, kind)
                for raw, words, kind in packet]
    return packet
