"""Two sourced spacing accent names on exact Lithuanian Coqui spelling.

These are U02CB/U02CA,not combining U0300/U0301 or prose stress rewrites.
Jim's broad explicit-spelling scope includes received components in words.
"""
IDENTITY = 'vits-coqui-lt-cv'
REVISION = '9479978f2889ca29fdada1b309a007f322ae63d6'
NAMES = {'\u02cb': 'kairinis kirčio ženklas', '\u02ca': 'dešininis kirčio ženklas'}


def selected(metadata, language):
    return (isinstance(metadata, dict)
            and metadata.get('catalog_id') == IDENTITY
            and metadata.get('model_revision') == REVISION
            and metadata.get('engine') == 'vits'
            and metadata.get('model') == 'model.onnx'
            and metadata.get('tokens') == 'tokens.txt'
            and metadata.get('sample_rate') == 22050
            and language in ('lt', 'lt_LT', 'lt-LT'))


def repair(packet, text, language, metadata):
    if not selected(metadata, language):
        return packet
    return [(raw, NAMES[raw], 'bundled_lithuanian_model_explicit_spacing_name')
            if words is None and raw in NAMES else (raw, words, kind)
            for raw, words, kind in packet]
