"""Exact selected Acholi MMS explicit single-digit values,not letter names.

Peace Corps Acholi Language Manual June2009,PDF61 counting table explicitly
attests0/jero and1..9 below. PDF62 corroborates the numerical register;the
song's abungwen is NOT added as a normalization/alternate for table9/abongwen.
https://www.livelingua.com/peace-corps/acholi/Acholi%20Language%20Manual%20June%202009.pdf
Written value identity only,no native-pronunciation or general-number claim.
"""
IDENTITY='vits-mms-ach-willwade'
REVISION='26d5401d364a1d4b76355b4f3dea3edfc9810e15'
DIGITS=('jero','acel','aryo','adek','angwen','abic','abicel','abiro','aboro','abongwen')

def selected(metadata,language,declared_language=None):
    def ach(value):return isinstance(value,str) and value.casefold()=='ach'
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and ach(language)
        and (declared_language is None or ach(declared_language)))

def repair(packet,text,language,metadata,declared_language=None):
    """Only an exact unexpanded singleton from explicit CharacterMode.

    Ordinary Number/Word/Line/First-authored text never calls this hook.
    Existing bound native label/silence packets are ordinary canonical text,
    and observed changed labels/empty strings cannot match this exact packet.
    Stock unobservable same-text/restoring rules remain indistinguishable;
    under Jim's verified-character policy use the attested digit VALUE here.
    No dictionary pass,original-parent inference,series/padding or alias rule.
    """
    if (type(text) is not str or len(text)!=1 or text not in '0123456789'
            or not selected(metadata,language,declared_language)
            or packet!=[(text,text,'unexpanded_digit')]):
        return packet
    return [(text,DIGITS[ord(text)-48],'bundled_model_explicit_digit_value')]
