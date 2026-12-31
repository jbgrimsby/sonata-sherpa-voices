"""Exact qualified Achi cardinal values in explicit singleton review,not names.

ALMG,Gramática Normativa en Idioma Maya Achi,Quinta Reimpresión2025,
PDF72/printed140-141 section3.7.1 supplies the seven finite values below.
The table and each authored selected-helper path were independently qualified.
https://almg.org.gt/wp-content/uploads/2026/03/Gramatica-Normativa-Idioma-Achi.pdf
Nine retains the printed curly apostrophes here;existing ordinary provider
preparation converts them to supported ASCII apostrophe IDs,not a new rule.
No zero/2/5 variants,letter names,orthographic aliases or grammar inferred.
"""
IDENTITY='vits-mms-acr-willwade'
REVISION='3d0c971c1352c20680e8b454ff6af834ce5ffa8a'
VALUES={'1':'Jun','3':"oxib'",'4':"kajib'",'6':"waqib'",'7':"wuqub'",'8':"Wajxaqib'",'9':'B\u2019elejeb\u2019'}

def selected(metadata,language,declared_language=None):
    def acr(value):return isinstance(value,str) and value.casefold()=='acr'
    return (isinstance(metadata,dict) and metadata.get('catalog_id')==IDENTITY
        and metadata.get('engine')=='vits' and metadata.get('model_revision')==REVISION
        and metadata.get('model')=='model.onnx' and metadata.get('tokens')=='tokens.txt'
        and metadata.get('sample_rate')==16000 and acr(language)
        and (declared_language is None or acr(declared_language)))

def repair(packet,text,language,metadata,declared_language=None):
    """Only a qualified received ASCII singleton from unexpanded digit path.

    Existing bound native labels/silence are canonical ordinary text;no second
    dictionary pass,First dependency or hidden-state inference. Unobservable
    stock unchanged/restoring matches remain indistinguishable under Jim's
    verified-character policy. Other units/ordinary numbers remain untouched.
    """
    if (type(text) is not str or text not in VALUES
            or not selected(metadata,language,declared_language)
            or packet!=[(text,text,'unexpanded_digit')]):
        return packet
    return [(text,VALUES[text],'bundled_model_explicit_digit_value')]
