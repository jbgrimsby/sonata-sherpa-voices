"""Exact Dutch character-input model's explicit letter-name repair.

TaalTaal's authored Dutch alphabet table supplies aa/ee/ie/oo/uu/kuu:
https://www.taaltaal.nl/kennis/nederlands/het-alfabet
Only the six measured near-silent isolated names are changed, not prose or
the shared Dutch alphabet. Observable custom labels/silence stay upstream.
Stock NVDA cannot expose a same-text dictionary match here; Jim explicitly
accepts that limitation for verified names in character navigation.
"""

REVISION = '847030d2ded69665bd43bd7e49c552e5e726d24a'
# The full stop is only a terminal model context cue: bare "uu" still gave
# near-silent PCM, whereas the identical name with sentence punctuation did not.
NAMES = {'a': 'aa', 'e': 'ee', 'i': 'ie', 'o': 'oo', 'u': 'uu.', 'q': 'kuu'}


def repair(packet, text, language, metadata, declared_language=None):
    def dutch(value):
        return str(value or '').replace('-', '_').lower() in ('nl', 'nl_nl')
    if (not isinstance(metadata, dict)
            or metadata.get('catalog_id') != 'vits-coqui-nl-css10'
            or metadata.get('engine') != 'vits'
            or metadata.get('model_revision') != REVISION
            or not dutch(language)
            or declared_language is not None and not dutch(declared_language)
            or len(text) != 1 or text.lower() not in NAMES or len(packet) != 1):
        return packet
    raw, words, kind = packet[0]
    # Require the known original packet, not an authored replacement/cluster.
    old_name = 'ku' if text.lower() == 'q' else text.lower()
    if raw != text or words != old_name or kind != 'sourced_name':
        return packet
    return [(raw, NAMES[text.lower()], 'bundled_model_character_name')]
