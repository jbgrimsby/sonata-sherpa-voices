"""Verified Faroese eth name on exact selected MMS explicit spelling only.

The original First/source qualification (faroese-character-consumer-20261202)
establishes ð/Ð -> edd,not Icelandic eð. Its original-request helper evidence
is separate from stock review. This repairs only the observed unresolved
whole received singleton on the qualified e0f0e278 model. No prose/other
letters/region aliases or original-parent inference.
"""
IDENTITY='vits-mms-fao-willwade'
REVISION='e0f0e278ec7270b7c9b7f621cdde82d6b46528ce'

def selected(metadata,language,declared_language=None):
    def fo(value):return isinstance(value,str) and value.replace('-','_').casefold() in ('fo','fo_latn')
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and fo(metadata.get('language'))
        and fo(language) and (declared_language is None or fo(declared_language)))

def repair(packet,text,language,metadata,declared_language=None):
    # Only final native packet;observable labels/blanks remain unchanged.
    # Same-text/restoring rules are not observable on stock review and receive
    # the verified name under Jim's character-only policy. No dictionary pass.
    if (type(text) is not str or text not in ('ð','Ð')
            or not selected(metadata,language,declared_language)
            or packet!=[(text,None,'unresolved')]):return packet
    return [(text,'edd','bundled_model_explicit_character_name')]
