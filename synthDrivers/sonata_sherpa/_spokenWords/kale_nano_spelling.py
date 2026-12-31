"""Exact Nano US singleton A name;no article/prose or shared table rewrite.

English A is /eɪ/: https://dictionary.cambridge.org/pronunciation/english/a
The pinned publisher lexicon's ``ay`` is ˈeɪ. ``ay.`` preserves the original
``eigh.`` phone IDs and stop without its first-use unknown-word G2P cost.
"""
IDENTITY='kale-tts-1-nano-en-int8'
REVISION='kale-nano-5421c973-sonata1'

def repair(packet,text,language,metadata,declared_language=None):
    def english(value):return str(value or '').replace('-','_').casefold() in ('en','en_us')
    if (type(text) is not str or text not in ('a','A') or len(packet)!=1
            or not isinstance(metadata,dict)
            or metadata.get('catalog_id')!=IDENTITY
            or metadata.get('engine')!='phoonnx'
            or metadata.get('pipeline')!='kale_nano_onnx'
            or metadata.get('model_revision')!=REVISION
            or metadata.get('kale_variant')!='us'
            or metadata.get('language')!='en_US'
            or not english(language)
            or declared_language is not None and not english(declared_language)):
        return packet
    raw,words,kind=packet[0]
    if raw!=text or words!='eigh' or kind!='sourced_name':return packet
    # Native changed labels and silence never enter this default-name match.
    # Same-text/restoring decisions are unobservable here;the attested same
    # name applies under the existing explicit-character policy. Case cues
    # remain in the original NVDA command sequence,not in this text.
    return [(raw,'ay.','bundled_model_character_name')]
