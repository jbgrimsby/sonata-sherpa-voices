"""Finite received Maltese spelling descriptions, not prose normalization.

Council's digital-writing guide calls these five vowels 'bl-aċċent'; DMS
200:2009 4.9/4.10 identifies the exact grave-vowel set. These descriptive
labels are not a claim about conventional individual letter names.
"""
IDENTITY = 'vits-coqui-mt-cv'
REVISION = 'ba279994006ecbd3aaa7988c3b100c6f17e3c426'
NAMES = dict(zip('àèìòù', ('a bl-aċċent', 'e bl-aċċent', 'i bl-aċċent',
                          'o bl-aċċent', 'u bl-aċċent')))


def selected(metadata, language):
    return (isinstance(metadata, dict)
            and metadata.get('catalog_id') == IDENTITY
            and metadata.get('model_revision') == REVISION
            and metadata.get('engine') == 'vits'
            and metadata.get('model') == 'model.onnx'
            and metadata.get('tokens') == 'tokens.txt'
            and metadata.get('sample_rate') == 22050
            and language in ('mt', 'mt_MT', 'mt-MT'))


def repair(packet, text, language, metadata):
    if not selected(metadata, language):
        return packet
    # Exact received scalar only: no joining indexes, recovering parent
    # digraphs, decomposing graphemes, or inventing a standalone mark name.
    return [(raw, NAMES[raw], 'bundled_maltese_coqui_explicit_accent_description')
            if words is None and raw in NAMES else (raw, words, kind)
            for raw, words, kind in packet]
