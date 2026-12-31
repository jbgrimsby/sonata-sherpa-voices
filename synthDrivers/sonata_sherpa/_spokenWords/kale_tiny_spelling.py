"""Exact Tiny English A name;not an article/prose/Nano rewrite.

Both pinned Tiny accent lexicons attest ay=ˈeɪ;actual embedded frontend gives
the same IDs and stop as the slow default eigh. English A name /eɪ/ remains
the existing source-backed letter-name contract,not an arbitrary directive.
"""
IDENTITY='kale-tts-1-tiny-en-int8'
REVISION='kale-tiny-ceb60829-sonata1'


def repair(packet,text,language,metadata,declared_language=None):
    if (type(text)is not str or text not in ('a','A') or len(packet)!=1
            or not isinstance(metadata,dict) or metadata.get('catalog_id')!=IDENTITY
            or metadata.get('model_revision')!=REVISION or metadata.get('engine')!='phoonnx'
            or metadata.get('pipeline')!='kale_tiny_onnx'):
        return packet
    variant=metadata.get('kale_variant');locale={'us':'en_US','gb':'en_GB'}.get(variant)
    if not locale or metadata.get('language')!=locale:return packet
    accepted={'en',locale.casefold()}
    def match(value):return str(value or '').replace('-','_').casefold() in accepted
    if not match(language) or declared_language is not None and not match(declared_language):return packet
    raw,words,kind=packet[0]
    if raw!=text or words!='eigh' or kind!='sourced_name':return packet
    return [(raw,'ay.','bundled_model_character_name')]
