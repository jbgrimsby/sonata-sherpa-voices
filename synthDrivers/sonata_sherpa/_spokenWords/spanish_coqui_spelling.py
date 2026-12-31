"""Exact Spanish CSS10 explicit i/I name;never ordinary Spanish rewriting.

RAE/ASALE attest the alternative name ``i latina``:
https://www.rae.es/dpd/i ; https://dle.rae.es/i
The selected export's raw i name is measured near-silent. This finite repair
uses words the same model can deliver,not phoneme directives or another voice.
"""

IDENTITY = 'vits-coqui-es-css10'
REVISION = '2e424ef1e144e14852cd8e4c42ce237f225e709d'
NAME = 'i latina'


def repair(packet, text, language, metadata, declared_language=None):
    """Only one received explicit glyph with its existing sourced i name.

    Changed labels,silence and expanded names are not reconstructed. An
    unchanged/restoring native dictionary match cannot be observed here;Jim's
    explicit-character policy accepts the verified name in that exact case.
    Capital indication remains in NVDA's original command envelope.
    """
    def spanish(value):
        return str(value or '').replace('-', '_').casefold() in ('es', 'es_es')
    if (type(text) is not str or text not in ('i', 'I')
            or not isinstance(metadata, dict)
            or metadata.get('catalog_id') != IDENTITY
            or metadata.get('engine') != 'vits'
            or metadata.get('model_revision') != REVISION
            or not spanish(language)
            or declared_language is not None and not spanish(declared_language)
            or len(packet) != 1):
        return packet
    raw, words, kind = packet[0]
    if raw != text or words != 'i' or kind != 'sourced_name':
        return packet
    return [(raw, NAME, 'bundled_model_character_name')]
