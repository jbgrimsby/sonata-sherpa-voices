"""Scoped eSpeak IPA for Junco and Paradee's non-English presets.

Uses Sonata's shared leases, not a second global eSpeak lifetime. Punctuation
preservation follows phonemizer's contract. The finite Kokoro symbol aliases
follow hexgrad/misaki espeak.py d67010ea49951087bd93e86a24f48f877edb2425.
English Paradee continues to use the existing native Misaki frontend.
"""
import re
import unicodedata
from espeak_runtime import EspeakClient

_PUNCTUATION = re.compile(r'([;:,.!?¡¿—…"«»“”()]+)')
_KOKORO_ALIASES = sorted({'a^ɪ':'I','a^ʊ':'W','d^z':'ʣ','d^ʒ':'ʤ','e^ɪ':'A',
                         'o^ʊ':'O','ə^ʊ':'Q','s^s':'S','t^s':'ʦ','t^ʃ':'ʧ','ɔ^ɪ':'Y'}.items())


class IPAFrontend:
    def __init__(self, dll_path, data_parent, language, *, kokoro=False):
        if dll_path is None or data_parent is None:
            raise RuntimeError('The paired eSpeak runtime is unavailable')
        self.client = EspeakClient(dll_path, data_parent, 'fr' if language=='fr-fr' else language)
        self.kokoro = bool(kokoro)
        self.mode = 2 | (0x80 | (ord('^') << 8) if kokoro else 0)

    def __call__(self, text):
        text = unicodedata.normalize('NFC', str(text))
        if len(text)>8192:
            raise ValueError('Phonemizer input budget exceeded')
        parts=[]
        for piece in _PUNCTUATION.split(text):
            if not piece.strip():
                if piece:parts.append(' ')
            elif not any(ch.isalnum() for ch in piece):
                parts.append(piece)
            else:
                phones=' '.join(p.strip() for p in self.client.phonemes(piece,self.mode))
                phones=re.sub(r'\([^)]*\)','',phones)
                parts.append((' ' if piece[0].isspace() else '')+phones+(' ' if piece[-1].isspace() else ''))
        result=''.join(parts).strip()
        if self.kokoro:
            for old,new in _KOKORO_ALIASES:result=result.replace(old,new)
            result=result.replace('^','').replace('-','')
        return result

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client=None
