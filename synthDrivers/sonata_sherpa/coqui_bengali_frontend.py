"""Exact original Bengali raw-grapheme contract;Sonata owns prepared numbers."""
import hashlib
from pathlib import Path
import re

IDENTITY='phoonnx-coqui-bn-custom-male'
REVISION='b1ab27e6893a2ebaa05c03c8d549e82af346e35c'
MODEL_SHA='7ad37b8d80a1498b70ee9592129e04c427827d00216bbc64c26d1599e15a4aa2'
CONFIG_SHA='114084295bbec4c553b68caa27d14e36405fbd56e3b505700b17bea8b997d1a0'


class PreparedGraphemes:
    """Original cleaner=None:no new names,number rewrite or punctuation loss."""
    normalizer=None
    def __init__(self,mapping):
        from scriptconv.phonemizers.enums import Alphabet
        self.alphabet=Alphabet.UNICODE;self.mapping=frozenset(mapping)
    def phonemize_string(self,text,lang):
        if lang!='bn':raise ValueError('Exact Bengali model received another language')
        missing=set(text)-self.mapping
        if missing:raise ValueError('Bengali model cannot represent prepared input:'+repr(sorted(missing)))
        return text
    def phonemize_lazy(self,text,lang):
        # Documents use line/tab boundaries;validate every resulting source
        # segment before sound. No joining/reconstruction or mark stripping.
        pieces=[piece for piece in re.split(r'[\r\n\t]+',text)if piece and not piece.isspace()]
        values=[self.phonemize_string(piece,lang)for piece in pieces]
        yield from (list(value)for value in values)
    def phonemize(self,text,lang):return list(self.phonemize_lazy(text,lang))


def configure(voice,profile,root):
    if profile.get('catalog_id')!=IDENTITY or profile.get('model_revision')!=REVISION:
        raise ValueError('Unqualified Bengali model revision')
    if profile.get('language')!='bn'or profile.get('phoneme_type')!='graphemes'or profile.get('alphabet')!='unicode':
        raise ValueError('Bengali original frontend declaration mismatch')
    for field,sha in (('model',MODEL_SHA),('model_config',CONFIG_SHA)):
        with (Path(root)/profile[field]).open('rb')as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=sha:raise ValueError('Bengali exact asset identity mismatch')
    mapping=voice.config.tokenizer.vocabulary.char2idx
    if (voice.config.num_symbols!=87 or voice.config.num_speakers!=1
            or mapping.get('\u200c')!=75 or mapping.get('\u200d')!=76 or '৭'in mapping or '৯'in mapping):
        raise ValueError('Bengali original token contract mismatch')
    voice.phonemizer=PreparedGraphemes(mapping)
    voice.config.noise_scale=.667;voice.config.noise_w_scale=1.0
    from functools import partial
    from coqui_work_bounds import text_chunks
    return partial(text_chunks,limit=64)
