"""Sourced acute name for unresolved explicit spelling on exact Irish Coqui.

Jim's spelling scope includes received components, not ordinary text rewriting.
Keep complete existing labels/native readings and every unknown neighbour.
"""
IDENTITY = 'vits-coqui-ga-cv'
REVISION = '63fbec4e045cdb13098d6f8be0b078d0f907a8b4'
NAMES = {'\u0301': 'síneadh fada'}


def selected(metadata, language):
    return (isinstance(metadata, dict)
            and metadata.get('catalog_id') == IDENTITY
            and metadata.get('model_revision') == REVISION
            and metadata.get('engine') == 'vits'
            and metadata.get('model') == 'model.onnx'
            and metadata.get('tokens') == 'tokens.txt'
            and metadata.get('sample_rate') == 22050
            and language in ('ga', 'ga_IE', 'ga-IE'))


def repair(packet, text, language, metadata):
    if not selected(metadata, language):
        return packet
    result = []
    for raw, words, kind in packet:
        if words is None and isinstance(raw, str) and '\u0301' in raw:
            for ch in raw:
                result.append((ch, NAMES[ch], 'bundled_irish_coqui_explicit_acute_name')
                              if ch in NAMES else (ch, None, 'unresolved'))
        else:
            result.append((raw, words, kind))
    return result
