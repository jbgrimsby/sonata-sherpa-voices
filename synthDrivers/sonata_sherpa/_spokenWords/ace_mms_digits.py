"""Four proven missing Acehnese singleton values,not a general number rule.

Hanafiah/Makam,Struktur Bahasa Aceh(1984),Appendix1 sectionE,Bilangan,
PDF85/printed73,entries25/27/28/29 supplies the exact words. Retained Wade
c1c7b519 native frontend skips these digits;0/1/2/3/4/6 have genuine tokens
and are NOT assumed defective. No Aché/Achuar/Achagua language transfer.
"""
IDENTITY='vits-mms-ace-willwade'
REVISION='c1c7b519a1122ed53b0bd705dedc13aa6efb100b'
VALUES={'5':'limong','7':'tujoh','8':'lapan','9':'sikureueng'}

def selected(metadata,language,declared_language=None):
    def ace(value):return isinstance(value,str) and value.casefold()=='ace'
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and ace(language)
        and (declared_language is None or ace(declared_language)))

def repair(packet,text,language,metadata,declared_language=None):
    # Only final received unexpanded singleton:visible label/silence packets
    # remain authoritative. Unobservable stock same-text/restoring intent is
    # documented,not inferred or re-run through a second dictionary pass.
    if (type(text) is not str or text not in VALUES
            or not selected(metadata,language,declared_language)
            or packet!=[(text,text,'unexpanded_digit')]):
        return packet
    return [(text,VALUES[text],'bundled_model_explicit_digit_value')]
