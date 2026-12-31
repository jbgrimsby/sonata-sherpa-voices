"""Exact Peruvian Achuar singleton values,not alphabet names or grammar.

MINEDU first-grade Achuar bilingual textbook,PDF177/printed175,explicit
Nekapmarmau Achuarjai table supplies1-9. Exact selected Wade artifact skips
raw digit codepoints in its native character frontend despite producing PCM.
Keep printed Kichik case and the two-word jimia iruk. No imported zero.
"""
IDENTITY='private-vits-mms-acu-willwade'
REVISION='f859396c77d37cbfcfaa163a42459ecd2618882f'
VALUES=dict(zip('123456789',('Kichik','jimiar','kampatam','yachintiuk','trus','iruk','jimia iruk','mena','ipiak')))

def selected(metadata,language,declared_language=None):
    def acu(value):return isinstance(value,str) and value.casefold()=='acu'
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and acu(language)
        and (declared_language is None or acu(declared_language)))

def repair(packet,text,language,metadata,declared_language=None):
    # Visible labels/silence are already canonical and never this packet.
    # Stock same-text/restoring dictionary intent is unobservable;Jim's
    # explicit-review policy permits the verified value here,not a re-run.
    if (type(text) is not str or text not in VALUES
            or not selected(metadata,language,declared_language)
            or packet!=[(text,text,'unexpanded_digit')]):
        return packet
    return [(text,VALUES[text],'bundled_model_explicit_digit_value')]
