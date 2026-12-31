"""Admission for the two qualified exact Apptor3571b07 German G2P consumers.

Apptor Austrian and Erdapfel use byte-identical G2P/map/text modules. Their
hash-verified Apptor G2P alphabet includes ASCII hyphen. Preserve an
in-word hyphen for that learned frontend, not as a guessed spoken minus or
silently removed punctuation. NVDA already owns requested punctuation names.
No numeric normalization, dictionary processing or text mutation occurs here.
"""
import unicodedata


def uses_owned_playback(metadata, language):
    """Only the qualified Austrian two-speaker graph needs this Stop fence."""
    return (isinstance(metadata, dict)
        and metadata.get('catalog_id') == 'apptor-tiny-tts-at'
        and metadata.get('model_revision') == 'apptor-at-3571b07-sonata1'
        and metadata.get('engine') == 'phoonnx'
        and metadata.get('pipeline') == 'apptor_at_onnx'
        and metadata.get('model') == 'model.onnx'
        and metadata.get('sample_rate') == 24000
        and metadata.get('language') == 'de_AT'
        and metadata.get('speakers') == {'0': 'F2', '1': 'M2'}
        and language in ('de', 'de_AT', 'de-AT', 'de_DE', 'de-DE'))


def requires_owned_words(text):
    if any(c.isdecimal() or c in '+−%‰=<>' for c in text):
        return True
    def latin_letter(c):
        return c.isalpha() and 'LATIN' in unicodedata.name(c, '')
    return any(
        c == '-' and not (
            0 < i < len(text)-1
            and latin_letter(text[i-1]) and latin_letter(text[i+1])
        )
        for i, c in enumerate(text)
    )
