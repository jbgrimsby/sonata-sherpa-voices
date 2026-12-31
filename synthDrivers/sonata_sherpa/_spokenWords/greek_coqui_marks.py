"""Verified Greek mark names for received explicit spelling components.

Jim's December17 correction includes components within words. This is not a
standalone-origin inference or an ordinary-text normalization rule. Existing
complete names,observable substitutions and deliberate silence remain first.
"""
IDENTITY = 'vits-coqui-el-cv'
REVISION = '207946a45838cf506ba5aff5bf52a2464e10186a'
NAMES = {'\u0301': 'τόνος', '\u0308': 'διαλυτικά'}


def selected(metadata, language):
    return (isinstance(metadata, dict)
            and metadata.get('catalog_id') == IDENTITY
            and metadata.get('model_revision') == REVISION
            and metadata.get('engine') == 'phoonnx'
            and metadata.get('alphabet') == 'ipa'
            and metadata.get('phoneme_type') == 'espeak'
            and metadata.get('sample_rate') == 22050
            and language in ('el', 'el_GR', 'el-GR'))


def repair(packet, text, language, metadata):
    if not selected(metadata, language):
        return packet
    return [(raw, NAMES[raw], 'bundled_greek_model_explicit_mark_name')
            if words is None and raw in NAMES else (raw, words, kind)
            for raw, words, kind in packet]
